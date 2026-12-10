"""Hardened CAP 1.1/1.2, Atom and RSS parser (standard library only).

The parser is intentionally tolerant: a malformed item is reported as a
:class:`~.types.WarningError` and the remaining items still produce records.
Document-level XML is hardened by rejecting ``DOCTYPE``/``ENTITY`` declarations,
capping the payload size, capping nesting depth and limiting the item count
before ``xml.etree.ElementTree`` parses it (Python 3.12 does not expand external
entities; the extra checks also close entity-expansion and large-token gaps).

No provider-specific field names or URLs live here.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, tzinfo
from email.utils import parsedate_to_datetime
from typing import Any
from xml.etree import ElementTree as ET

from .types import (
    AlertStatus,
    Mode,
    WarningCategory,
    WarningError,
    WarningRecord,
    coerce_mode,
)

CAP_NAMESPACES = (
    "urn:oasis:names:tc:emergency:cap:1.1",
    "urn:oasis:names:tc:emergency:cap:1.2",
)
ATOM_NAMESPACE = "http://www.w3.org/2005/Atom"
XML_NAMESPACE = "http://www.w3.org/XML/1998/namespace"

DEFAULT_MAX_XML_BYTES = 2_000_000
DEFAULT_MAX_ITEMS = 500
DEFAULT_MAX_DEPTH = 64
CIRCLE_POINTS = 32
EARTH_RADIUS_KM = 6371.0088

_REJECTED_XML_MARKERS = (b"<!DOCTYPE", b"<!ENTITY")
_KNOWN_FIELDS = {
    "event",
    "severity",
    "urgency",
    "certainty",
    "headline",
    "description",
    "areadesc",
    "onset",
    "effective",
    "expires",
    "msgtype",
    "status",
    "references",
    "language",
    "instruction",
    "web",
    "identifier",
    "category",
    "sender",
    "sent",
}
_CANCEL_WORDS = (
    "cancel",
    "withdraw",
    # WMO/CMA English mirror wording: "lifts/removes the ... warning signal".
    "lift the",
    "lifts the",
    "lifted the",
    "lift its",
    "lifting the",
    "remove the",
    "removes the",
    "removed the",
)
_UPDATE_WORDS = ("update", "correction")


class CapParseError(ValueError):
    """A document-level parse or hardening failure."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class _RecordError(Exception):
    """Internal per-item failure; never escapes the parser."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class FeedEntry:
    """One Atom ``entry`` or RSS ``item`` before normalization."""

    index: int
    identifier: str | None
    title: str | None
    summary: str | None
    updated: datetime | None
    link: str | None
    language: str | None
    fields: Mapping[str, str] = field(default_factory=dict)
    polygons: tuple[str, ...] = ()
    circles: tuple[str, ...] = ()


@dataclass(frozen=True)
class FeedParseResult:
    """Entries plus per-entry/document errors from an Atom or RSS payload."""

    entries: tuple[FeedEntry, ...]
    errors: tuple[WarningError, ...]
    language: str | None = None


@dataclass(frozen=True)
class CapParseResult:
    """Records plus per-item/document errors from any supported payload."""

    records: tuple[WarningRecord, ...]
    errors: tuple[WarningError, ...]


def _localname(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _text_of(element: ET.Element) -> str:
    return "".join(element.itertext()).strip()


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in element if _localname(child.tag) == name]


def _first_child(element: ET.Element, name: str) -> ET.Element | None:
    for child in element:
        if _localname(child.tag) == name:
            return child
    return None


def _first_text(element: ET.Element, *names: str) -> str | None:
    lowered = {name.lower() for name in names}
    for child in element:
        if _localname(child.tag).lower() in lowered:
            text = _text_of(child)
            if text:
                return text
    return None


def _xml_lang(element: ET.Element) -> str | None:
    return element.attrib.get(f"{{{XML_NAMESPACE}}}lang") or None


def _check_depth(root: ET.Element, max_depth: int) -> None:
    stack: list[tuple[ET.Element, int]] = [(root, 1)]
    while stack:
        element, depth = stack.pop()
        if depth > max_depth:
            raise CapParseError("xml_too_deep", "XML nesting exceeds the depth cap")
        stack.extend((child, depth + 1) for child in element)


def _read_xml(text: str, *, max_bytes: int, max_depth: int) -> ET.Element:
    if not isinstance(text, str):
        raise TypeError("XML payload must be a string")
    data = text.encode("utf-8")
    if len(data) > max_bytes:
        raise CapParseError(
            "response_too_large",
            f"XML payload is {len(data)} bytes, above the {max_bytes} byte cap",
        )
    upper = data.upper()
    for marker in _REJECTED_XML_MARKERS:
        if marker in upper:
            raise CapParseError(
                "unsafe_xml",
                "DOCTYPE/ENTITY declarations are not allowed in provider XML",
            )
    if b"\x00" in data:
        raise CapParseError("invalid_xml", "XML payload contains a NUL byte")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise CapParseError("invalid_xml", f"XML parse failed: {exc}") from exc
    _check_depth(root, max_depth)
    return root


def parse_aware_datetime(
    value: str | None,
    *,
    assume_tz: tzinfo = UTC,
) -> datetime | None:
    """Parse ISO-8601 or RFC 2822 text into aware UTC; invalid input is ``None``.

    Naive provider timestamps are interpreted in ``assume_tz`` (UTC unless the
    adapter knows the national timezone). Never returns a naive datetime.
    """

    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError("datetime value must be a string or None")
    text = value.strip()
    if not text:
        return None
    normalised = f"{text[:-1]}+00:00" if text.upper().endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalised)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=assume_tz)
    return parsed.astimezone(UTC)


def parse_cap_polygon(value: str | None) -> dict[str, Any] | None:
    """Convert CAP ``lat,lon lat,lon ...`` text into a GeoJSON Polygon.

    Returns ``None`` for empty text; raises :class:`CapParseError` for malformed
    coordinates so the caller can report and skip the geometry only.
    """

    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    ring: list[list[float]] = []
    for token in re.split(r"\s+", text):
        parts = token.split(",")
        if len(parts) != 2:
            raise CapParseError("invalid_polygon", f"invalid CAP coordinate {token!r}")
        try:
            lat = float(parts[0])
            lon = float(parts[1])
        except ValueError as exc:
            raise CapParseError("invalid_polygon", f"non-numeric CAP coordinate {token!r}") from exc
        if not math.isfinite(lat) or not math.isfinite(lon):
            raise CapParseError("invalid_polygon", "CAP coordinate is not finite")
        if not -90.0 <= lat <= 90.0 or not -180.0 <= lon <= 180.0:
            raise CapParseError("invalid_polygon", "CAP coordinate is out of range")
        ring.append([lon, lat])
    if len(ring) < 3:
        raise CapParseError("invalid_polygon", "CAP polygon needs at least 3 points")
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    if len(ring) < 4:
        raise CapParseError("invalid_polygon", "CAP polygon ring is not closed")
    return {"type": "Polygon", "coordinates": [ring]}


def parse_cap_circle(
    value: str | None,
    *,
    points: int = CIRCLE_POINTS,
) -> dict[str, Any] | None:
    """Best-effort CAP ``lat,lon radius_km`` circle as a GeoJSON Polygon.

    CAP circles are geodesic; the polygon is a 32-point approximation suitable
    for a regional map. Adapters may still choose to return ``None``.
    """

    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    parts = text.split()
    if len(parts) != 2:
        raise CapParseError("invalid_circle", "CAP circle must be 'lat,lon radius'")
    lat_text, lon_text = parts[0].split(",") if "," in parts[0] else ("", "")
    try:
        lat = float(lat_text)
        lon = float(lon_text)
        radius_km = float(parts[1])
    except ValueError as exc:
        raise CapParseError("invalid_circle", "CAP circle is not numeric") from exc
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise CapParseError("invalid_circle", "CAP circle centre is out of range")
    if not math.isfinite(radius_km) or radius_km <= 0.0:
        raise CapParseError("invalid_circle", "CAP circle radius must be positive")
    if radius_km > 20_000.0:
        raise CapParseError("invalid_circle", "CAP circle radius is implausible")

    angular = radius_km / EARTH_RADIUS_KM
    lat1 = math.radians(lat)
    lon1 = math.radians(lon)
    ring: list[list[float]] = []
    for step in range(max(8, points)):
        bearing = 2.0 * math.pi * step / max(8, points)
        lat2 = math.asin(
            math.sin(lat1) * math.cos(angular)
            + math.cos(lat1) * math.sin(angular) * math.cos(bearing)
        )
        lon2 = lon1 + math.atan2(
            math.sin(bearing) * math.sin(angular) * math.cos(lat1),
            math.cos(angular) - math.sin(lat1) * math.sin(lat2),
        )
        ring.append(
            [
                round(math.degrees(lon2), 6),
                round(math.degrees(lat2), 6),
            ]
        )
    ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}


def _geometry_from_parts(
    polygons: Iterable[str],
    circles: Iterable[str],
) -> tuple[dict[str, Any] | None, list[WarningError]]:
    errors: list[WarningError] = []
    geometries: list[dict[str, Any]] = []
    for value in polygons:
        if not value.strip():
            continue
        try:
            geometry = parse_cap_polygon(value)
        except CapParseError as exc:
            errors.append(WarningError(code=exc.code, message=exc.message))
            continue
        if geometry is not None:
            geometries.append(geometry)
    for value in circles:
        if not value.strip():
            continue
        try:
            geometry = parse_cap_circle(value)
        except CapParseError as exc:
            errors.append(WarningError(code=exc.code, message=exc.message))
            continue
        if geometry is not None:
            geometries.append(geometry)
    if not geometries:
        return None, errors
    if len(geometries) == 1:
        return geometries[0], errors
    return {
        "type": "MultiPolygon",
        "coordinates": [
            geometry["coordinates"][0]
            for geometry in geometries
            if geometry.get("type") == "Polygon"
        ],
    }, errors


def _status_from_texts(
    msg_type: str | None,
    status_text: str | None,
    *,
    valid_to: datetime | None,
    fetched_at: datetime,
    extra_text: str | None = None,
) -> AlertStatus:
    combined = f"{msg_type or ''} {status_text or ''} {extra_text or ''}".strip().lower()
    if any(word in combined for word in _CANCEL_WORDS):
        return AlertStatus.CANCELLED
    if any(word in combined for word in _UPDATE_WORDS):
        return AlertStatus.UPDATED
    if valid_to is not None and valid_to <= fetched_at:
        return AlertStatus.EXPIRED
    return AlertStatus.ACTIVE


def _validity_and_status(
    fields: dict[str, str],
    *,
    default_valid_from: datetime,
    title: str | None,
    msg_type: str | None,
    status_text: str | None,
    fetched_at: datetime,
    source_record_id: str | None,
) -> tuple[datetime, datetime | None, AlertStatus, WarningError | None]:
    """Resolve validity and status for one CAP/RSS item.

    A provider cancellation is often published *after* its effective instant,
    so ``expires`` can precede the feed publication time used as the fallback
    ``valid_from``.  The title/status wording still marks the item
    ``CANCELLED``; the inconsistent expiry keeps the explicit
    ``invalid_expires`` error and an ``UNKNOWN`` expiry, so no false active
    window is invented (C-09, ADR-0011 §7).
    """

    valid_from = (
        parse_aware_datetime(fields.get("onset"))
        or parse_aware_datetime(fields.get("effective"))
        or default_valid_from
    )
    valid_to = parse_aware_datetime(fields.get("expires"))
    status = _status_from_texts(
        msg_type,
        status_text,
        valid_to=valid_to,
        fetched_at=fetched_at,
        extra_text=title,
    )

    error: WarningError | None = None
    if valid_to is not None and valid_to <= valid_from:
        # A provider cancellation is commonly published after its effective
        # instant, so the feed's expiry can precede the fallback onset.  The
        # cancellation status is preserved by ``_status_from_texts`` (title
        # wording included); the inconsistent expiry is still reported and the
        # expiry itself stays UNKNOWN rather than being invented (C-09).
        error = WarningError(
            code="invalid_expires",
            message="expiry is not after valid_from; expiry treated as UNKNOWN",
            source_record_id=source_record_id,
        )
        valid_to = None
        status = _status_from_texts(
            msg_type,
            status_text,
            valid_to=None,
            fetched_at=fetched_at,
            extra_text=title,
        )
    return valid_from, valid_to, status, error


def _field_map(element: ET.Element) -> dict[str, str]:
    fields: dict[str, str] = {}
    for child in element:
        name = _localname(child.tag).lower()
        if name in _KNOWN_FIELDS and name not in fields:
            text = _text_of(child)
            if text:
                fields[name] = text
    return fields


def _entry_link(entry: ET.Element) -> str | None:
    links = _children(entry, "link")
    if links:
        preferred: list[ET.Element] = []
        fallback: list[ET.Element] = []
        for link in links:
            rel = (link.attrib.get("rel") or "").lower()
            link_type = (link.attrib.get("type") or "").lower()
            if rel in ("", "alternate") and ("cap" in link_type or "xml" in link_type):
                preferred.append(link)
            fallback.append(link)
        chosen = (preferred or fallback)[0]
        return chosen.attrib.get("href") or _text_of(chosen) or None
    return None


def _parse_feed_entry(
    entry: ET.Element,
    index: int,
    feed_language: str | None,
) -> FeedEntry:
    fields = _field_map(entry)
    polygons: list[str] = []
    circles: list[str] = []
    for descendant in entry.iter():
        name = _localname(descendant.tag).lower()
        if descendant is entry:
            continue
        if name == "polygon":
            text = _text_of(descendant)
            if text:
                polygons.append(text)
        elif name == "circle":
            text = _text_of(descendant)
            if text:
                circles.append(text)
        elif name == "areadesc" and "areadesc" not in fields:
            text = _text_of(descendant)
            if text:
                fields["areadesc"] = text
    identifier = _first_text(entry, "id", "guid") or fields.get("identifier")
    title = _first_text(entry, "title") or fields.get("headline")
    summary = _first_text(entry, "summary", "content") or fields.get("description")
    updated = parse_aware_datetime(
        _first_text(entry, "updated", "published", "pubdate") or fields.get("sent")
    )
    language = fields.get("language") or _xml_lang(entry) or feed_language
    return FeedEntry(
        index=index,
        identifier=identifier or None,
        title=title or None,
        summary=summary or None,
        updated=updated,
        link=_entry_link(entry),
        language=language or None,
        fields=fields,
        polygons=tuple(polygons),
        circles=tuple(circles),
    )


def _feed_entries_from_root(
    root: ET.Element,
    *,
    max_items: int,
) -> FeedParseResult:
    root_name = _localname(root.tag)
    if root_name == "feed":
        language = _first_text(root, "language") or _xml_lang(root)
        entry_elements = _children(root, "entry")
    elif root_name == "rss":
        channel = _first_child(root, "channel")
        container = channel if channel is not None else root
        language = _first_text(container, "language") or _xml_lang(container)
        entry_elements = _children(container, "item")
    else:
        raise CapParseError(
            "unsupported_root",
            f"expected CAP alert, Atom feed or RSS payload, got {root_name!r}",
        )

    errors: list[WarningError] = []
    if len(entry_elements) > max_items:
        errors.append(
            WarningError(
                code="item_limit",
                message=f"feed contains {len(entry_elements)} items; capped at {max_items}",
            )
        )
        entry_elements = entry_elements[:max_items]

    entries: list[FeedEntry] = []
    for index, element in enumerate(entry_elements):
        try:
            entries.append(_parse_feed_entry(element, index, language or None))
        except (AttributeError, TypeError, ValueError) as exc:
            errors.append(
                WarningError(
                    code="invalid_item",
                    message=f"feed item {index} could not be read: {exc}",
                )
            )
    return FeedParseResult(
        entries=tuple(entries),
        errors=tuple(errors),
        language=language or None,
    )


def _record_from_entry(
    entry: FeedEntry,
    *,
    provider: str,
    fetched_at: datetime,
    mode: Mode,
    default_language: str | None,
    source_url: str | None,
    ingestion_run_id: str | None,
    include_raw: bool,
    is_overlay: bool,
    provider_attribution: str | None,
) -> tuple[WarningRecord, list[WarningError]]:
    errors: list[WarningError] = []
    source_record_id = entry.identifier or entry.link
    if not source_record_id:
        raise _RecordError(
            "missing_identifier",
            f"feed item {entry.index} has neither an identifier nor a link",
        )

    valid_from, valid_to, status, validity_error = _validity_and_status(
        entry.fields,
        default_valid_from=entry.updated or fetched_at,
        title=entry.title,
        msg_type=entry.fields.get("msgtype"),
        status_text=entry.fields.get("status"),
        fetched_at=fetched_at,
        source_record_id=source_record_id,
    )
    if validity_error is not None:
        errors.append(validity_error)

    area_geojson, geometry_errors = _geometry_from_parts(entry.polygons, entry.circles)
    errors.extend(geometry_errors)
    record = WarningRecord(
        provider=provider,
        source_record_id=source_record_id,
        alert_type=entry.fields.get("event"),
        severity=entry.fields.get("severity"),
        urgency=entry.fields.get("urgency"),
        certainty=entry.fields.get("certainty"),
        headline=entry.title,
        description=entry.summary,
        area_geojson=area_geojson,
        valid_from=valid_from,
        valid_to=valid_to,
        status=status,
        cap_url=entry.link or source_url,
        language=entry.fields.get("language") or entry.language or default_language,
        fetched_at=fetched_at,
        mode=mode,
        ingestion_run_id=ingestion_run_id,
        area_description=entry.fields.get("areadesc"),
        references=entry.fields.get("references"),
        category=(
            WarningCategory.DISASTER_OVERLAY
            if is_overlay
            else WarningCategory.OFFICIAL_METEOROLOGICAL
        ),
        provider_attribution=provider_attribution,
        raw_json=(
            {
                "feed_index": entry.index,
                "identifier": entry.identifier,
                "link": entry.link,
                "updated": entry.updated.isoformat() if entry.updated else None,
                "fields": dict(entry.fields),
            }
            if include_raw
            else None
        ),
    )
    return record, errors


def _records_from_feed(
    feed: FeedParseResult,
    *,
    provider: str,
    fetched_at: datetime,
    mode: Mode,
    default_language: str | None,
    source_url: str | None,
    ingestion_run_id: str | None,
    include_raw: bool,
    is_overlay: bool,
    provider_attribution: str | None,
) -> CapParseResult:
    records: list[WarningRecord] = []
    errors: list[WarningError] = list(feed.errors)
    for entry in feed.entries:
        try:
            record, item_errors = _record_from_entry(
                entry,
                provider=provider,
                fetched_at=fetched_at,
                mode=mode,
                default_language=default_language,
                source_url=source_url,
                ingestion_run_id=ingestion_run_id,
                include_raw=include_raw,
                is_overlay=is_overlay,
                provider_attribution=provider_attribution,
            )
        except _RecordError as exc:
            errors.append(
                WarningError(
                    code=exc.code,
                    message=exc.message,
                    source_record_id=entry.identifier or entry.link,
                )
            )
            continue
        except (TypeError, ValueError) as exc:
            errors.append(
                WarningError(
                    code="invalid_item",
                    message=f"feed item {entry.index} rejected: {exc}",
                    source_record_id=entry.identifier or entry.link,
                )
            )
            continue
        records.append(record)
        errors.extend(item_errors)
    return CapParseResult(records=tuple(records), errors=tuple(errors))


def _record_from_info(
    info: ET.Element,
    *,
    identifier: str,
    record_id: str,
    sent: datetime | None,
    msg_type: str | None,
    status_text: str | None,
    provider: str,
    fetched_at: datetime,
    mode: Mode,
    source_url: str | None,
    language: str | None,
    references: str | None,
    ingestion_run_id: str | None,
    include_raw: bool,
    provider_attribution: str | None,
) -> tuple[WarningRecord, list[WarningError]]:
    errors: list[WarningError] = []
    fields = _field_map(info)
    valid_from, valid_to, status, validity_error = _validity_and_status(
        fields,
        default_valid_from=sent or fetched_at,
        title=fields.get("headline"),
        msg_type=msg_type,
        status_text=status_text,
        fetched_at=fetched_at,
        source_record_id=record_id,
    )
    if validity_error is not None:
        errors.append(validity_error)

    polygons: list[str] = []
    circles: list[str] = []
    area_description: str | None = None
    for descendant in info.iter():
        name = _localname(descendant.tag).lower()
        if name == "areadesc" and area_description is None:
            area_description = _text_of(descendant) or None
        elif name == "polygon":
            text = _text_of(descendant)
            if text:
                polygons.append(text)
        elif name == "circle":
            text = _text_of(descendant)
            if text:
                circles.append(text)
    area_geojson, geometry_errors = _geometry_from_parts(polygons, circles)
    errors.extend(geometry_errors)

    record = WarningRecord(
        provider=provider,
        source_record_id=record_id,
        alert_type=fields.get("event"),
        severity=fields.get("severity"),
        urgency=fields.get("urgency"),
        certainty=fields.get("certainty"),
        headline=fields.get("headline") or fields.get("event"),
        description=fields.get("description"),
        area_geojson=area_geojson,
        valid_from=valid_from,
        valid_to=valid_to,
        status=status,
        cap_url=source_url,
        language=fields.get("language") or language,
        fetched_at=fetched_at,
        mode=mode,
        ingestion_run_id=ingestion_run_id,
        area_description=area_description,
        references=fields.get("references") or references,
        category=WarningCategory.OFFICIAL_METEOROLOGICAL,
        provider_attribution=provider_attribution,
        raw_json=(
            {
                "identifier": identifier,
                "sent": sent.isoformat() if sent else None,
                "msgType": msg_type,
                "status": status_text,
                "areaDesc": area_description,
            }
            if include_raw
            else None
        ),
    )
    return record, errors


def _records_from_cap_root(
    root: ET.Element,
    *,
    provider: str,
    fetched_at: datetime,
    mode: Mode,
    source_url: str | None,
    language: str | None,
    status: AlertStatus | str | None,
    ingestion_run_id: str | None,
    include_raw: bool,
    provider_attribution: str | None,
) -> CapParseResult:
    if _localname(root.tag) != "alert":
        raise CapParseError("not_cap_alert", "payload root is not a CAP alert")
    identifier = _first_text(root, "identifier") or ""
    sent = parse_aware_datetime(_first_text(root, "sent"))
    msg_type = _first_text(root, "msgType")
    status_text = _first_text(root, "status")
    root_references = _first_text(root, "references")
    infos = _children(root, "info")
    if not infos:
        if _first_text(root, "event", "headline"):
            infos = [root]
        else:
            return CapParseResult(
                records=(),
                errors=(
                    WarningError(
                        code="missing_info",
                        message="CAP alert has no info block",
                        source_record_id=identifier or None,
                    ),
                ),
            )

    if not identifier:
        return CapParseResult(
            records=(),
            errors=(
                WarningError(
                    code="missing_identifier",
                    message="CAP alert has no identifier",
                    source_record_id=None,
                ),
            ),
        )

    records: list[WarningRecord] = []
    errors: list[WarningError] = []
    for index, info in enumerate(infos):
        record_id = identifier if index == 0 else f"{identifier}#{index + 1}"
        try:
            record, item_errors = _record_from_info(
                info,
                identifier=identifier,
                record_id=record_id,
                sent=sent,
                msg_type=msg_type,
                status_text=status_text,
                provider=provider,
                fetched_at=fetched_at,
                mode=mode,
                source_url=source_url,
                language=language,
                references=root_references,
                ingestion_run_id=ingestion_run_id,
                include_raw=include_raw,
                provider_attribution=provider_attribution,
            )
        except (AttributeError, TypeError, ValueError) as exc:
            errors.append(
                WarningError(
                    code="invalid_info",
                    message=f"CAP info {index} rejected: {exc}",
                    source_record_id=record_id,
                )
            )
            continue
        if status is not None:
            record = replace(record, status=AlertStatus(status))
        records.append(record)
        errors.extend(item_errors)
    return CapParseResult(records=tuple(records), errors=tuple(errors))


def parse_feed_entries(
    text: str,
    *,
    max_bytes: int = DEFAULT_MAX_XML_BYTES,
    max_items: int = DEFAULT_MAX_ITEMS,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> FeedParseResult:
    """Parse Atom/RSS entries without normalizing them to warning records."""

    root = _read_xml(text, max_bytes=max_bytes, max_depth=max_depth)
    if _localname(root.tag) == "alert":
        raise CapParseError("not_a_feed", "payload is a CAP alert, not an Atom/RSS feed")
    return _feed_entries_from_root(root, max_items=max_items)


def parse_feed(
    text: str,
    *,
    provider: str,
    fetched_at: datetime,
    mode: Mode | str = Mode.LIVE,
    source_url: str | None = None,
    default_language: str | None = None,
    ingestion_run_id: str | None = None,
    include_raw: bool = False,
    is_overlay: bool = False,
    provider_attribution: str | None = None,
    max_bytes: int = DEFAULT_MAX_XML_BYTES,
    max_items: int = DEFAULT_MAX_ITEMS,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> CapParseResult:
    """Normalize an Atom/RSS feed (CAP ``cap:`` extensions supported)."""

    if fetched_at.tzinfo is None:
        raise ValueError("fetched_at must be timezone-aware UTC")
    root = _read_xml(text, max_bytes=max_bytes, max_depth=max_depth)
    if _localname(root.tag) == "alert":
        return _records_from_cap_root(
            root,
            provider=provider,
            fetched_at=fetched_at,
            mode=coerce_mode(mode),
            source_url=source_url,
            language=default_language,
            status=None,
            ingestion_run_id=ingestion_run_id,
            include_raw=include_raw,
            provider_attribution=provider_attribution,
        )
    feed = _feed_entries_from_root(root, max_items=max_items)
    return _records_from_feed(
        feed,
        provider=provider,
        fetched_at=fetched_at,
        mode=coerce_mode(mode),
        default_language=default_language,
        source_url=source_url,
        ingestion_run_id=ingestion_run_id,
        include_raw=include_raw,
        is_overlay=is_overlay,
        provider_attribution=provider_attribution,
    )


def parse_cap_alert(
    text: str,
    *,
    provider: str,
    fetched_at: datetime,
    mode: Mode | str = Mode.LIVE,
    source_url: str | None = None,
    language: str | None = None,
    status: AlertStatus | str | None = None,
    ingestion_run_id: str | None = None,
    include_raw: bool = False,
    provider_attribution: str | None = None,
    max_bytes: int = DEFAULT_MAX_XML_BYTES,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> CapParseResult:
    """Normalize one CAP 1.1/1.2 alert document."""

    if fetched_at.tzinfo is None:
        raise ValueError("fetched_at must be timezone-aware UTC")
    root = _read_xml(text, max_bytes=max_bytes, max_depth=max_depth)
    return _records_from_cap_root(
        root,
        provider=provider,
        fetched_at=fetched_at,
        mode=coerce_mode(mode),
        source_url=source_url,
        language=language,
        status=status,
        ingestion_run_id=ingestion_run_id,
        include_raw=include_raw,
        provider_attribution=provider_attribution,
    )


__all__ = [
    "ATOM_NAMESPACE",
    "CAP_NAMESPACES",
    "DEFAULT_MAX_DEPTH",
    "DEFAULT_MAX_ITEMS",
    "DEFAULT_MAX_XML_BYTES",
    "CapParseError",
    "CapParseResult",
    "FeedEntry",
    "FeedParseResult",
    "parse_aware_datetime",
    "parse_cap_alert",
    "parse_cap_circle",
    "parse_cap_polygon",
    "parse_feed",
    "parse_feed_entries",
]
