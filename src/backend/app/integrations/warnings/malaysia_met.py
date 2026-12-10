"""Malaysia MET official warning adapter (``data.gov.my`` JSON, 4 req/min)."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any

from .base import WarningAdapterBase
from .cap import parse_aware_datetime
from .http import AllowedURL
from .ratelimit import SlidingWindowRateLimiter
from .types import (
    AlertStatus,
    FeedHealth,
    Mode,
    WarningBatch,
    WarningError,
    WarningRecord,
)

PROVIDER_ID = "malaysia_met"
DEFAULT_URL = "https://api.data.gov.my/weather/warning/"
ATTRIBUTION = "MET Malaysia (Malaysian Meteorological Department), data.gov.my, CC BY 4.0"
DEFAULT_LANGUAGE = "ms-MY"
MALAYSIA_TZ = timezone(timedelta(hours=8))
DEFAULT_RATE_LIMIT = 4
DEFAULT_RATE_PERIOD_SECONDS = 60.0

_NO_ADVISORY_MARKERS = ("no advisory", "tiada nasihat")


def make_source_id(
    *,
    issued: str | None,
    heading: str | None,
    valid_from: str | None,
    valid_to: str | None,
) -> str:
    """Deterministic stable ID; the Malaysia feed supplies no warning ID."""

    material = "|".join(part or "" for part in (issued, heading, valid_from, valid_to))
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:20]
    return f"my-{digest}"


def _is_no_advisory(item: dict[str, Any]) -> bool:
    pieces = [
        item.get("heading_en"),
        item.get("heading_bm"),
        item.get("text_en"),
        item.get("text_bm"),
    ]
    issue = item.get("warning_issue")
    if isinstance(issue, dict):
        pieces.extend((issue.get("title_en"), issue.get("title_bm")))
    combined = " ".join(str(piece) for piece in pieces if piece).casefold()
    if any(marker in combined for marker in _NO_ADVISORY_MARKERS):
        return True
    return (
        item.get("valid_from") is None
        and item.get("valid_to") is None
        and not any(piece for piece in pieces if piece)
    )


def _local_datetime(value: object) -> datetime | None:
    if value is None:
        return None
    return parse_aware_datetime(str(value), assume_tz=MALAYSIA_TZ)


def _map_item(
    item: dict[str, Any],
    *,
    fetched_at: datetime,
    mode: Mode,
    include_raw: bool,
) -> tuple[WarningRecord | None, list[WarningError]]:
    issue = item.get("warning_issue")
    issue_map = issue if isinstance(issue, dict) else {}
    heading_en = item.get("heading_en") or issue_map.get("title_en")
    heading_bm = item.get("heading_bm") or issue_map.get("title_bm")
    text_en = item.get("text_en")
    text_bm = item.get("text_bm")
    instruction_en = item.get("instruction_en")
    instruction_bm = item.get("instruction_bm")
    issued = issue_map.get("issued")
    valid_from_text = item.get("valid_from")
    valid_to_text = item.get("valid_to")

    valid_from = _local_datetime(valid_from_text) or _local_datetime(issued) or fetched_at
    valid_to = _local_datetime(valid_to_text)
    if valid_to is not None and valid_to <= valid_from:
        return None, [
            WarningError(
                code="invalid_validity",
                message="Malaysia warning end time is not after the start time",
            )
        ]

    headline = heading_bm or heading_en
    description_parts = [
        text_bm or text_en,
        instruction_bm or instruction_en,
    ]
    description = (
        " ".join(str(part).strip() for part in description_parts if part and str(part).strip())
        or None
    )
    if not headline and not description:
        return None, [
            WarningError(
                code="missing_content",
                message="Malaysia warning has no heading or text",
            )
        ]

    source_record_id = make_source_id(
        issued=str(issued) if issued is not None else None,
        heading=str(heading_en or heading_bm) if (heading_en or heading_bm) else None,
        valid_from=str(valid_from_text) if valid_from_text is not None else None,
        valid_to=str(valid_to_text) if valid_to_text is not None else None,
    )
    status = (
        AlertStatus.EXPIRED
        if valid_to is not None and valid_to <= fetched_at
        else AlertStatus.ACTIVE
    )
    record = WarningRecord(
        provider=PROVIDER_ID,
        source_record_id=source_record_id,
        alert_type=str(heading_en or heading_bm) if (heading_en or heading_bm) else None,
        severity=None,
        urgency=None,
        certainty=None,
        headline=str(headline) if headline else None,
        description=description,
        area_geojson=None,
        valid_from=valid_from,
        valid_to=valid_to,
        status=status,
        cap_url=DEFAULT_URL,
        language=DEFAULT_LANGUAGE,
        fetched_at=fetched_at,
        mode=mode,
        provider_attribution=ATTRIBUTION,
        raw_json=(
            {
                "issued": issued,
                "heading_en": heading_en,
                "heading_bm": heading_bm,
                "text_en": text_en,
                "valid_from": valid_from_text,
                "valid_to": valid_to_text,
            }
            if include_raw
            else None
        ),
    )
    return record, []


class MalaysiaMetWarningProvider(WarningAdapterBase):
    """Adapter for ``https://api.data.gov.my/weather/warning/``."""

    PROVIDER_ID = PROVIDER_ID
    REGIONS = ("SEA-ISL",)
    ATTRIBUTION = ATTRIBUTION
    DEFAULT_LANGUAGE = DEFAULT_LANGUAGE
    ALLOWED_URLS = (AllowedURL("api.data.gov.my", ("/weather/warning",)),)

    def __init__(
        self,
        *,
        url: str = DEFAULT_URL,
        rate_limiter: SlidingWindowRateLimiter | None = None,
        max_requests_per_minute: int = DEFAULT_RATE_LIMIT,
        rate_period_seconds: float = DEFAULT_RATE_PERIOD_SECONDS,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        if rate_limiter is None:
            rate_limiter = SlidingWindowRateLimiter(
                max_calls=max_requests_per_minute,
                period_seconds=rate_period_seconds,
                clock=self._clock,
                sleep=self._sleep,
            )
        self._url = url
        self._rate_limiter = rate_limiter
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
            accept="application/json",
            request_guard=self._rate_limiter.acquire,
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
            payload = json.loads(result.text)
        except (TypeError, ValueError):
            return self._failure_batch(
                result,
                fetched_at=fetched_at,
                mode=mode,
                code="invalid_json",
                message="Malaysia MET response was not valid JSON",
            )

        items: list[Any]
        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict) and isinstance(payload.get("data"), list):
            items = list(payload["data"])
        else:
            return self._failure_batch(
                result,
                fetched_at=fetched_at,
                mode=mode,
                code="invalid_payload",
                message="Malaysia MET response was not a warning array",
            )

        records: list[WarningRecord] = []
        errors: list[WarningError] = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                errors.append(
                    WarningError(
                        code="invalid_item",
                        message=f"Malaysia warning {index} is not an object",
                    )
                )
                continue
            if _is_no_advisory(item):
                continue
            record, item_errors = _map_item(
                item,
                fetched_at=fetched_at,
                mode=mode,
                include_raw=self._include_raw,
            )
            errors.extend(item_errors)
            if record is not None:
                records.append(record)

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
    "DEFAULT_RATE_LIMIT",
    "DEFAULT_RATE_PERIOD_SECONDS",
    "DEFAULT_URL",
    "MALAYSIA_TZ",
    "PROVIDER_ID",
    "MalaysiaMetWarningProvider",
    "make_source_id",
]
