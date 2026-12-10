"""India NDMA SACHET CAP index adapter (HTML/RSS index, zero key)."""

from __future__ import annotations

from datetime import datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

from .base import WarningAdapterBase
from .cap import CapParseError, parse_aware_datetime, parse_feed
from .http import AllowedURL
from .types import (
    AlertStatus,
    FeedHealth,
    Mode,
    WarningBatch,
    WarningError,
    WarningRecord,
)

PROVIDER_ID = "ndma_sachet"
DEFAULT_URL = "https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml"
ATTRIBUTION = "NDMA SACHET / India (disaster-wide; IMD CAP feed is stale)"
DEFAULT_LANGUAGE = "en-IN"
DEFAULT_MAX_ITEMS = 100


class _IndexEntry:
    __slots__ = ("href", "published", "title")

    def __init__(self, href: str) -> None:
        self.href = href
        self.title = ""
        self.published: str | None = None


class _NdmaIndexParser(HTMLParser):
    """Collect ``FetchXMLFile`` anchors and their adjacent ``comments`` date."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self._base_url = base_url
        self._entries: list[_IndexEntry] = []
        self._current: _IndexEntry | None = None
        self._capture: str | None = None
        self._buffer: list[str] = []

    @property
    def entries(self) -> tuple[_IndexEntry, ...]:
        return tuple(self._entries)

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        attributes = {key: value or "" for key, value in attrs}
        if tag == "a":
            href = attributes.get("href", "")
            if "FetchXMLFile" in href:
                self._flush()
                self._current = _IndexEntry(urljoin(self._base_url, href))
                self._capture = "title"
                self._buffer = []
        elif (
            tag == "span"
            and "comments" in attributes.get("class", "").split()
            and self._current is not None
        ):
            self._capture = "date"
            self._buffer = []

    def handle_data(self, data: str) -> None:
        if self._capture is not None:
            self._buffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._capture == "title":
            if self._current is not None:
                self._current.title = " ".join("".join(self._buffer).split())
            self._capture = None
            self._buffer = []
        elif tag == "span" and self._capture == "date":
            if self._current is not None:
                self._current.published = " ".join("".join(self._buffer).split())
            self._capture = None
            self._buffer = []
            self._flush()

    def close(self) -> None:
        super().close()
        self._flush()

    def _flush(self) -> None:
        if self._current is not None and self._current.title:
            self._entries.append(self._current)
        self._current = None


def _identifier_from_link(link: str) -> str | None:
    try:
        query = parse_qs(urlsplit(link).query)
    except ValueError:
        return None
    values = query.get("identifier")
    if not values:
        return None
    identifier = values[0].strip()
    return identifier or None


def _record_from_entry(
    *,
    identifier: str,
    headline: str,
    cap_url: str,
    published: datetime | None,
    fetched_at: datetime,
    mode: Mode,
) -> WarningRecord:
    return WarningRecord(
        provider=PROVIDER_ID,
        source_record_id=identifier,
        alert_type=None,
        severity=None,
        urgency=None,
        certainty=None,
        headline=headline,
        description=None,
        area_geojson=None,
        valid_from=published or fetched_at,
        valid_to=None,
        status=AlertStatus.ACTIVE,
        cap_url=cap_url,
        language=DEFAULT_LANGUAGE,
        fetched_at=fetched_at,
        mode=mode,
        provider_attribution=ATTRIBUTION,
    )


class NdmaSachetWarningProvider(WarningAdapterBase):
    """Adapter for the SACHET CAP index (HTML index or RSS variant)."""

    PROVIDER_ID = PROVIDER_ID
    REGIONS = ("IND-WGH",)
    ATTRIBUTION = ATTRIBUTION
    DEFAULT_LANGUAGE = DEFAULT_LANGUAGE
    ALLOWED_URLS = (AllowedURL("sachet.ndma.gov.in", ("/cap_public_website",)),)

    def __init__(
        self,
        *,
        url: str = DEFAULT_URL,
        max_items: int = DEFAULT_MAX_ITEMS,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        if isinstance(max_items, bool) or not isinstance(max_items, int) or max_items < 1:
            raise ValueError("max_items must be an integer >= 1")
        self._url = url
        self._max_items = max_items
        self._include_raw = include_raw

    async def fetch(
        self,
        region_code: str,
        mode: Mode = Mode.LIVE,
    ) -> WarningBatch:
        self._validate_region(region_code)
        fetched_at = self._now()
        result = await self._get(
            self._url,
            accept="application/rss+xml, application/xml, text/html",
        )
        if result.not_modified:
            return self._not_modified_batch(
                fetched_at=fetched_at,
                mode=mode,
                requests_made=result.attempts,
            )
        if not result.ok:
            return self._failure_batch(result, fetched_at=fetched_at, mode=mode)

        try:
            parsed = parse_feed(
                result.text,
                provider=PROVIDER_ID,
                fetched_at=fetched_at,
                mode=mode,
                source_url=self._url,
                default_language=DEFAULT_LANGUAGE,
                include_raw=self._include_raw,
                provider_attribution=ATTRIBUTION,
                max_items=self._max_items,
            )
        except CapParseError:
            return self._parse_html_index(result, fetched_at=fetched_at, mode=mode)

        records = list(parsed.records)
        errors = list(parsed.errors)
        health = self._health(records, errors)
        return self._new_batch(
            records=records,
            errors=errors,
            health=health,
            fetched_at=fetched_at,
            mode=mode,
            requests_made=result.attempts,
        )

    def _parse_html_index(
        self,
        result: Any,
        *,
        fetched_at: datetime,
        mode: Mode,
    ) -> WarningBatch:
        parser = _NdmaIndexParser(self._url)
        parser.feed(result.text)
        parser.close()
        entries = parser.entries[: self._max_items]
        records: list[WarningRecord] = []
        errors: list[WarningError] = []
        if not entries:
            return self._failure_batch(
                result,
                fetched_at=fetched_at,
                mode=mode,
                code="unrecognized_payload",
                message="NDMA SACHET index contained no CAP links",
            )
        for entry in entries:
            identifier = _identifier_from_link(entry.href)
            if identifier is None:
                errors.append(
                    WarningError(
                        code="missing_identifier",
                        message="NDMA SACHET index link has no identifier",
                        source_record_id=entry.href,
                    )
                )
                continue
            record = _record_from_entry(
                identifier=identifier,
                headline=entry.title,
                cap_url=entry.href,
                published=parse_aware_datetime(entry.published),
                fetched_at=fetched_at,
                mode=mode,
            )
            records.append(record)

        errors.append(
            WarningError(
                code="cap_detail_unavailable",
                message=(
                    "NDMA SACHET index lists CAP links only; severity/geometry "
                    "are UNKNOWN unless the CAP document is fetched"
                ),
            )
        )
        health: FeedHealth = self._health(records, errors)
        return self._new_batch(
            records=records,
            errors=errors,
            health=health,
            fetched_at=fetched_at,
            mode=mode,
            requests_made=result.attempts,
        )


__all__ = [
    "ATTRIBUTION",
    "DEFAULT_LANGUAGE",
    "DEFAULT_MAX_ITEMS",
    "DEFAULT_URL",
    "PROVIDER_ID",
    "NdmaSachetWarningProvider",
]
