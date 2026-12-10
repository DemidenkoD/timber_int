"""China CMA official warning adapter via the WMO SWIC CAP RSS mirror."""

from __future__ import annotations

from typing import Any

from .base import WarningAdapterBase
from .cap import CapParseError, parse_feed
from .http import AllowedURL
from .types import (
    FeedHealth,
    Mode,
    WarningBatch,
    WarningError,
    WarningRecord,
)

PROVIDER_ID = "cma_wmo"
DEFAULT_URL = "https://severeweather.wmo.int/v2/cap-alerts/cn-cma-xx/rss.xml"
ATTRIBUTION = "CMA — China Meteorological Administration via WMO SWIC (Chinese only)"
DEFAULT_LANGUAGE = "zh-CN"
DEFAULT_MAX_RECORDS = 100


def aggregate_records(
    records: list[WarningRecord],
    *,
    max_records: int = DEFAULT_MAX_RECORDS,
) -> tuple[tuple[WarningRecord, ...], WarningError | None]:
    """Aggregate county-level items by ``capurl``/``areadesc`` and cap output.

    The CMA feed can contain many county items and repeated entries. Duplicate
    ``(cap_url, area_description)`` pairs keep the latest ``valid_from``; the
    final map/list is capped to a manageable number of records.
    """

    if isinstance(max_records, bool) or not isinstance(max_records, int):
        raise TypeError("max_records must be an integer")
    if max_records < 1:
        raise ValueError("max_records must be >= 1")

    aggregated: dict[tuple[str, str], WarningRecord] = {}
    for record in records:
        key = (record.cap_url or "", record.area_description or "")
        current = aggregated.get(key)
        if current is None or record.valid_from > current.valid_from:
            aggregated[key] = record

    unique = sorted(
        aggregated.values(),
        key=lambda record: (record.valid_from, record.source_record_id),
        reverse=True,
    )
    error: WarningError | None = None
    if len(unique) > max_records:
        unique = unique[:max_records]
        error = WarningError(
            code="record_cap",
            message=(f"CMA feed produced more than {max_records} warnings; map rendering capped"),
        )
    return tuple(unique), error


class CmaWmoWarningProvider(WarningAdapterBase):
    """Adapter for the ``cn-cma-xx`` CAP RSS stream."""

    PROVIDER_ID = PROVIDER_ID
    REGIONS = ("CHN-YUN",)
    ATTRIBUTION = ATTRIBUTION
    DEFAULT_LANGUAGE = DEFAULT_LANGUAGE
    ALLOWED_URLS = (AllowedURL("severeweather.wmo.int", ("/v2/cap-alerts/cn-cma-xx/rss.xml",)),)

    def __init__(
        self,
        *,
        url: str = DEFAULT_URL,
        max_records: int = DEFAULT_MAX_RECORDS,
        max_items: int = 500,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        if isinstance(max_records, bool) or not isinstance(max_records, int) or max_records < 1:
            raise ValueError("max_records must be an integer >= 1")
        self._url = url
        self._max_records = max_records
        self._max_items = max_items
        self._include_raw = include_raw

    async def fetch(
        self,
        region_code: str,
        mode: Mode = Mode.LIVE,
    ) -> WarningBatch:
        self._validate_region(region_code)
        fetched_at = self._now()
        result = await self._get(self._url, accept="application/rss+xml")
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
        except CapParseError as exc:
            return self._failure_batch(
                result,
                fetched_at=fetched_at,
                mode=mode,
                code=exc.code,
                message=exc.message,
            )

        errors = list(parsed.errors)
        records, cap_error = aggregate_records(list(parsed.records), max_records=self._max_records)
        if cap_error is not None:
            errors.append(cap_error)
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
    "DEFAULT_MAX_RECORDS",
    "DEFAULT_URL",
    "PROVIDER_ID",
    "CmaWmoWarningProvider",
    "aggregate_records",
]
