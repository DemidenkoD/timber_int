"""Mexico SMN/CONAGUA official warning adapter (Atom feed -> CAP documents)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .base import WarningAdapterBase, dedupe_records
from .cap import (
    CapParseError,
    FeedEntry,
    parse_aware_datetime,
    parse_cap_alert,
    parse_feed_entries,
)
from .http import AllowedURL, is_url_allowed
from .types import (
    AlertStatus,
    Mode,
    WarningBatch,
    WarningError,
    WarningRecord,
)

PROVIDER_ID = "smn_mx"
FEED_URL = "https://smn.conagua.gob.mx/tools/PHP/feedsmn/cap.php"
ATTRIBUTION = "SMN/CONAGUA — Servicio Meteorológico Nacional (Mexico), CC BY 4.0"
DEFAULT_LANGUAGE = "es-MX"
DEFAULT_MAX_CAP_DOCUMENTS = 20


def _fallback_record(
    entry: FeedEntry,
    *,
    fetched_at: datetime,
    mode: Mode,
) -> WarningRecord:
    source_record_id = entry.identifier or entry.link
    if not source_record_id:
        raise ValueError("SMN feed entry has neither an identifier nor a link")
    valid_from = entry.updated or fetched_at
    valid_to = parse_aware_datetime(entry.fields.get("expires"))
    if valid_to is not None and valid_to <= valid_from:
        valid_to = None
    combined = " ".join(
        filter(None, (entry.fields.get("msgtype"), entry.fields.get("status")))
    ).casefold()
    if "cancel" in combined or "withdraw" in combined:
        status = AlertStatus.CANCELLED
    elif "update" in combined:
        status = AlertStatus.UPDATED
    elif valid_to is not None and valid_to <= fetched_at:
        status = AlertStatus.EXPIRED
    else:
        status = AlertStatus.ACTIVE
    return WarningRecord(
        provider=PROVIDER_ID,
        source_record_id=source_record_id,
        alert_type=entry.fields.get("event") or "Weather advisory",
        severity=entry.fields.get("severity"),
        urgency=entry.fields.get("urgency"),
        certainty=entry.fields.get("certainty"),
        headline=entry.title,
        description=entry.summary,
        area_geojson=None,
        valid_from=valid_from,
        valid_to=valid_to,
        status=status,
        cap_url=entry.link,
        language=entry.language or DEFAULT_LANGUAGE,
        fetched_at=fetched_at,
        mode=mode,
        area_description=entry.fields.get("areadesc"),
        references=entry.fields.get("references"),
        provider_attribution=ATTRIBUTION,
    )


class SmnMexicoWarningProvider(WarningAdapterBase):
    """Adapter for the SMN Atom feed and its linked CAP documents."""

    PROVIDER_ID = PROVIDER_ID
    REGIONS = ("LAT-GULF",)
    ATTRIBUTION = ATTRIBUTION
    DEFAULT_LANGUAGE = DEFAULT_LANGUAGE
    ALLOWED_URLS = (
        AllowedURL(
            "smn.conagua.gob.mx",
            ("/tools/PHP/feedsmn/cap.php", "/tools/PHP/feedsmn/FILES"),
        ),
    )

    def __init__(
        self,
        *,
        feed_url: str = FEED_URL,
        max_cap_documents: int = DEFAULT_MAX_CAP_DOCUMENTS,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        if (
            isinstance(max_cap_documents, bool)
            or not isinstance(max_cap_documents, int)
            or max_cap_documents < 0
        ):
            raise ValueError("max_cap_documents must be an integer >= 0")
        self._feed_url = feed_url
        self._max_cap_documents = max_cap_documents
        self._include_raw = include_raw

    async def fetch(
        self,
        region_code: str,
        mode: Mode = Mode.LIVE,
    ) -> WarningBatch:
        self._validate_region(region_code)
        fetched_at = self._now()
        feed_result = await self._get(self._feed_url, accept="application/atom+xml")
        if feed_result.not_modified:
            return self._not_modified_batch(
                fetched_at=fetched_at,
                mode=mode,
                requests_made=feed_result.attempts,
            )
        if not feed_result.ok:
            return self._failure_batch(feed_result, fetched_at=fetched_at, mode=mode)
        try:
            feed = parse_feed_entries(feed_result.text)
        except CapParseError as exc:
            return self._failure_batch(
                feed_result,
                fetched_at=fetched_at,
                mode=mode,
                code=exc.code,
                message=exc.message,
            )

        records: list[WarningRecord] = []
        errors: list[WarningError] = list(feed.errors)
        requests_made = feed_result.attempts
        cap_documents = 0

        for entry in feed.entries:
            cap_records: tuple[WarningRecord, ...] = ()
            cap_attempted = False
            if (
                entry.link
                and cap_documents < self._max_cap_documents
                and is_url_allowed(entry.link, self.ALLOWED_URLS)
            ):
                cap_attempted = True
                cap_documents += 1
                cap_result = await self._get(
                    entry.link,
                    accept="application/cap+xml",
                    conditional=False,
                )
                requests_made += cap_result.attempts
                if cap_result.ok and not cap_result.not_modified:
                    try:
                        parsed = parse_cap_alert(
                            cap_result.text,
                            provider=PROVIDER_ID,
                            fetched_at=fetched_at,
                            mode=mode,
                            source_url=entry.link,
                            language=DEFAULT_LANGUAGE,
                            include_raw=self._include_raw,
                            provider_attribution=ATTRIBUTION,
                        )
                    except CapParseError as exc:
                        errors.append(
                            WarningError(
                                code=exc.code,
                                message=exc.message,
                                source_record_id=entry.identifier or entry.link,
                            )
                        )
                    else:
                        cap_records = parsed.records
                        errors.extend(parsed.errors)
                else:
                    error_code = (
                        cap_result.error.code if cap_result.error is not None else "cap_unavailable"
                    )
                    errors.append(
                        WarningError(
                            code=error_code,
                            message=(
                                "SMN CAP document could not be fetched; "
                                "feed entry retained without geometry"
                            ),
                            source_record_id=entry.identifier or entry.link,
                            retryable=bool(cap_result.error and cap_result.error.retryable),
                            attempts=cap_result.attempts,
                        )
                    )

            if cap_records:
                records.extend(cap_records)
                continue

            try:
                fallback = _fallback_record(entry, fetched_at=fetched_at, mode=mode)
            except ValueError as exc:
                errors.append(
                    WarningError(
                        code="missing_identifier",
                        message=str(exc),
                        source_record_id=entry.identifier,
                    )
                )
                continue
            records.append(fallback)
            if not cap_attempted:
                errors.append(
                    WarningError(
                        code="cap_detail_unavailable",
                        message=(
                            "SMN feed entry has no CAP detail; geometry/expiry may be missing"
                        ),
                        source_record_id=fallback.source_record_id,
                    )
                )

        deduped = dedupe_records(records)
        health = self._health(deduped, errors)
        return self._new_batch(
            records=deduped,
            errors=errors,
            health=health,
            fetched_at=fetched_at,
            mode=mode,
            requests_made=requests_made,
        )


__all__ = [
    "ATTRIBUTION",
    "DEFAULT_LANGUAGE",
    "DEFAULT_MAX_CAP_DOCUMENTS",
    "FEED_URL",
    "PROVIDER_ID",
    "SmnMexicoWarningProvider",
]
