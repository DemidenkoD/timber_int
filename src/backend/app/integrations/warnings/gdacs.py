"""GDACS global disaster overlay adapter (GeoJSON, not an official met warning)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from .base import WarningAdapterBase
from .cap import parse_aware_datetime
from .http import AllowedURL
from .types import (
    AlertStatus,
    FeedHealth,
    Mode,
    WarningBatch,
    WarningCategory,
    WarningError,
    WarningRecord,
)

PROVIDER_ID = "gdacs"
DEFAULT_URL = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
ATTRIBUTION = (
    "GDACS — Global Disaster Alert and Coordination System. "
    "Disaster overlay only; not an official meteorological warning."
)
DEFAULT_LANGUAGE = "en"
DEFAULT_PAGE_SIZE = 100
DEFAULT_MAX_PAGES = 10
DEFAULT_EVENTLIST = "EQ,TC,FL,VO,DR,WF"

EVENT_TYPES = {
    "DR": "Drought",
    "EQ": "Earthquake",
    "FL": "Flood",
    "TC": "Tropical cyclone",
    "VO": "Volcano",
    "WF": "Wildfire",
}
ALERT_SEVERITY = {
    "green": "Minor",
    "orange": "Severe",
    "red": "Extreme",
}
GLOBAL_REGIONS = ("SAM-AMZ", "LAT-GULF", "IND-WGH", "CHN-YUN", "SEA-ISL")


def _bbox_polygon(bbox: object) -> dict[str, Any] | None:
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return None
    try:
        min_lon, min_lat, max_lon, max_lat = (float(value) for value in bbox)
    except (TypeError, ValueError):
        return None
    if not (-180.0 <= min_lon <= 180.0 and -180.0 <= max_lon <= 180.0):
        return None
    if not (-90.0 <= min_lat <= 90.0 and -90.0 <= max_lat <= 90.0):
        return None
    if min_lon == max_lon or min_lat == max_lat:
        return None
    ring = [
        [min_lon, min_lat],
        [max_lon, min_lat],
        [max_lon, max_lat],
        [min_lon, max_lat],
        [min_lon, min_lat],
    ]
    return {"type": "Polygon", "coordinates": [ring]}


def _feature_geometry(feature: dict[str, Any]) -> dict[str, Any] | None:
    """Return the provider geometry, or a bbox polygon only when none is usable.

    GDACS primarily reports a ``Point`` location (ADR-0018): a point is stored
    as-is and is never promoted to its bbox rectangle. The bbox fallback is for
    records that supply no ``Polygon``/``MultiPolygon``/``Point`` geometry at
    all (a provider-supplied envelope, not an invented area).
    """

    geometry = feature.get("geometry")
    if isinstance(geometry, dict):
        geometry_type = geometry.get("type")
        if geometry_type in {"Polygon", "MultiPolygon", "Point"} and geometry.get("coordinates"):
            return geometry
    return _bbox_polygon(feature.get("bbox"))


def _report_url(properties: dict[str, Any]) -> str | None:
    url = properties.get("url")
    if isinstance(url, dict):
        for key in ("report", "details", "geometry"):
            value = url.get(key)
            if isinstance(value, str) and value:
                return value
    if isinstance(url, str) and url:
        return url
    return None


def _map_feature(
    feature: dict[str, Any],
    *,
    fetched_at: datetime,
    mode: Mode,
    include_raw: bool,
) -> tuple[WarningRecord | None, list[WarningError]]:
    properties = feature.get("properties")
    if not isinstance(properties, dict):
        return None, [
            WarningError(
                code="invalid_feature",
                message="GDACS feature has no properties object",
            )
        ]
    event_type = str(properties.get("eventtype") or "").strip().upper()
    event_id = properties.get("eventid")
    episode_id = properties.get("episodeid")
    if event_id is None:
        return None, [
            WarningError(
                code="missing_identifier",
                message="GDACS feature has no eventid",
            )
        ]
    source_record_id = (
        f"{event_type or 'EV'}-{event_id}-{episode_id}"
        if episode_id is not None
        else f"{event_type or 'EV'}-{event_id}"
    )

    valid_from = (
        parse_aware_datetime(
            str(properties.get("fromdate")) if properties.get("fromdate") else None
        )
        or fetched_at
    )
    valid_to = parse_aware_datetime(
        str(properties.get("todate")) if properties.get("todate") else None
    )
    errors: list[WarningError] = []
    if valid_to is not None and valid_to <= valid_from:
        errors.append(
            WarningError(
                code="invalid_validity",
                message="GDACS todate is not after fromdate",
                source_record_id=source_record_id,
            )
        )
        valid_to = None

    alert_level = str(properties.get("alertlevel") or "").strip().casefold()
    headline = (
        properties.get("name")
        or properties.get("eventname")
        or f"{EVENT_TYPES.get(event_type, event_type or 'Disaster')} alert"
    )
    description = properties.get("htmldescription") or properties.get("description")
    status = (
        AlertStatus.EXPIRED
        if valid_to is not None and valid_to <= fetched_at
        else AlertStatus.ACTIVE
    )
    record = WarningRecord(
        provider=PROVIDER_ID,
        source_record_id=source_record_id,
        alert_type=EVENT_TYPES.get(event_type, event_type or None),
        severity=ALERT_SEVERITY.get(alert_level),
        urgency=None,
        certainty=None,
        headline=str(headline) if headline else None,
        description=str(description) if description else None,
        area_geojson=_feature_geometry(feature),
        valid_from=valid_from,
        valid_to=valid_to,
        status=status,
        cap_url=_report_url(properties),
        language=DEFAULT_LANGUAGE,
        fetched_at=fetched_at,
        mode=mode,
        area_description=(str(properties.get("country")) if properties.get("country") else None),
        category=WarningCategory.DISASTER_OVERLAY,
        provider_attribution=ATTRIBUTION,
        raw_json=(
            {
                "eventtype": event_type,
                "eventid": event_id,
                "episodeid": episode_id,
                "alertlevel": properties.get("alertlevel"),
                "fromdate": properties.get("fromdate"),
                "todate": properties.get("todate"),
                "country": properties.get("country"),
                "iso3": properties.get("iso3"),
                "iscurrent": properties.get("iscurrent"),
            }
            if include_raw
            else None
        ),
    )
    return record, errors


class GdacsWarningProvider(WarningAdapterBase):
    """Adapter for the GDACS event search GeoJSON API (paged, ≤100 per page)."""

    PROVIDER_ID = PROVIDER_ID
    REGIONS = GLOBAL_REGIONS
    ATTRIBUTION = ATTRIBUTION
    IS_OVERLAY = True
    DEFAULT_LANGUAGE = DEFAULT_LANGUAGE
    ALLOWED_URLS = (
        AllowedURL(
            "www.gdacs.org",
            ("/gdacsapi/api/events/geteventlist/SEARCH",),
        ),
    )

    def __init__(
        self,
        *,
        url: str = DEFAULT_URL,
        eventlist: str = DEFAULT_EVENTLIST,
        page_size: int = DEFAULT_PAGE_SIZE,
        max_pages: int = DEFAULT_MAX_PAGES,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        if (
            isinstance(page_size, bool)
            or not isinstance(page_size, int)
            or not 1 <= page_size <= 100
        ):
            raise ValueError("page_size must be an integer between 1 and 100")
        if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
            raise ValueError("max_pages must be an integer >= 1")
        if not isinstance(eventlist, str) or not eventlist.strip():
            raise ValueError("eventlist must be a non-empty string")
        self._url = url
        self._eventlist = eventlist.strip()
        self._page_size = page_size
        self._max_pages = max_pages
        self._include_raw = include_raw

    async def fetch(
        self,
        region_code: str,
        mode: Mode = Mode.LIVE,
    ) -> WarningBatch:
        self._validate_region(region_code)
        fetched_at = self._now()
        records: list[WarningRecord] = []
        errors: list[WarningError] = []
        seen: set[str] = set()
        requests_made = 0

        for page in range(1, self._max_pages + 1):
            params = {
                "eventlist": self._eventlist,
                "pagesize": self._page_size,
                "page": page,
            }
            result = await self._get(
                self._url,
                params=params,
                accept="application/json",
                conditional=False,
            )
            requests_made += result.attempts
            if not result.ok:
                if page == 1:
                    return self._failure_batch(result, fetched_at=fetched_at, mode=mode)
                errors.append(
                    WarningError(
                        code=result.error.code if result.error else "request_failed",
                        message="GDACS pagination stopped after a failed page",
                        retryable=bool(result.error and result.error.retryable),
                        attempts=result.attempts,
                    )
                )
                break

            try:
                payload = json.loads(result.text)
            except (TypeError, ValueError):
                if page == 1:
                    return self._failure_batch(
                        result,
                        fetched_at=fetched_at,
                        mode=mode,
                        code="invalid_json",
                        message="GDACS response was not valid JSON",
                    )
                errors.append(
                    WarningError(
                        code="invalid_json",
                        message="GDACS pagination stopped after invalid JSON",
                    )
                )
                break

            features = payload.get("features") if isinstance(payload, dict) else None
            if not isinstance(features, list):
                if page == 1:
                    return self._failure_batch(
                        result,
                        fetched_at=fetched_at,
                        mode=mode,
                        code="invalid_payload",
                        message="GDACS response has no features array",
                    )
                errors.append(
                    WarningError(
                        code="invalid_payload",
                        message="GDACS pagination stopped after an invalid page",
                    )
                )
                break

            new_records = 0
            for index, feature in enumerate(features):
                if not isinstance(feature, dict):
                    errors.append(
                        WarningError(
                            code="invalid_feature",
                            message=f"GDACS feature {index} is not an object",
                        )
                    )
                    continue
                record, item_errors = _map_feature(
                    feature,
                    fetched_at=fetched_at,
                    mode=mode,
                    include_raw=self._include_raw,
                )
                errors.extend(item_errors)
                if record is None or record.dedup_key in seen:
                    continue
                seen.add(record.dedup_key)
                records.append(record)
                new_records += 1

            if len(features) < self._page_size or new_records == 0:
                break
            if page == self._max_pages:
                errors.append(
                    WarningError(
                        code="page_limit",
                        message=f"GDACS pagination stopped at the {self._max_pages} page cap",
                    )
                )

        health: FeedHealth = self._health(records, errors)
        return self._new_batch(
            records=records,
            errors=errors,
            health=health,
            fetched_at=fetched_at,
            mode=mode,
            requests_made=requests_made,
        )


__all__ = [
    "ALERT_SEVERITY",
    "ATTRIBUTION",
    "DEFAULT_EVENTLIST",
    "DEFAULT_LANGUAGE",
    "DEFAULT_MAX_PAGES",
    "DEFAULT_PAGE_SIZE",
    "DEFAULT_URL",
    "EVENT_TYPES",
    "GLOBAL_REGIONS",
    "PROVIDER_ID",
    "GdacsWarningProvider",
]
