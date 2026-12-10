"""Normalized warning types shared by all warning adapters.

Domain and persistence code consume these types only; provider XML/JSON never
leaves the adapter boundary (``specs/07`` §1, §8). Every record carries mandatory
provenance (C-08): provider, source record ID, fetched-at, valid-from/to, mode
and ingestion run. Missing geometry stays ``None`` (``PARTIAL``); missing expiry
stays ``None`` and is displayed as ``UNKNOWN`` (C-09).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable


class Mode(StrEnum):
    """Live/replay namespace carried by every external record (C-04)."""

    LIVE = "LIVE"
    REPLAY = "REPLAY"


def coerce_mode(value: Mode | str) -> Mode:
    """Return a :class:`Mode`, rejecting unknown values (C-04)."""

    if isinstance(value, Mode):
        return value
    try:
        return Mode(value)
    except ValueError as exc:
        raise ValueError(f"unknown mode: {value!r}") from exc


class AlertStatus(StrEnum):
    """Normalized warning status (``specs/03`` §2.3)."""

    ACTIVE = "ACTIVE"
    UPDATED = "UPDATED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class FeedHealth(StrEnum):
    """Feed health states from ``specs/07`` §5.4 and §10.

    ``STALE`` is normally computed by the ingestion layer from the age of the
    last-good snapshot (T1-08b); adapters may return it for a known stale feed
    such as the retired IMD CAP endpoint.
    """

    OK = "OK"
    STALE = "STALE"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class WarningCategory(StrEnum):
    """Fact type carried alongside the warning (BR-01).

    GDACS is a disaster overlay and must never be rendered or counted as a
    national meteorological warning.
    """

    OFFICIAL_METEOROLOGICAL = "OFFICIAL_METEOROLOGICAL"
    DISASTER_OVERLAY = "DISASTER_OVERLAY"


def _is_utc(value: object) -> bool:
    return (
        isinstance(value, datetime)
        and value.tzinfo is not None
        and value.utcoffset() == timedelta(0)
    )


@dataclass(frozen=True)
class WarningError:
    """Structured, provider-format-free error for a failed record or request."""

    code: str
    message: str
    source_record_id: str | None = None
    retryable: bool = False
    attempts: int = 1


@dataclass(frozen=True)
class WarningRecord:
    """One normalized official/overlay warning.

    ``valid_to is None`` means the provider did not supply an expiry; it is
    ``UNKNOWN`` and must not be interpreted as active forever (``specs/07``
    §5.3). ``area_geojson is None`` means geometry is unavailable; the record is
    retained and the batch is ``PARTIAL``.
    """

    provider: str
    source_record_id: str
    alert_type: str | None
    severity: str | None
    urgency: str | None
    certainty: str | None
    headline: str | None
    description: str | None
    area_geojson: dict[str, Any] | None
    valid_from: datetime
    valid_to: datetime | None
    status: AlertStatus
    cap_url: str | None
    language: str | None
    fetched_at: datetime
    mode: Mode = Mode.LIVE
    ingestion_run_id: str | None = None
    area_description: str | None = None
    references: str | None = None
    category: WarningCategory = WarningCategory.OFFICIAL_METEOROLOGICAL
    provider_attribution: str | None = None
    raw_json: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.provider, str) or not self.provider.strip():
            raise ValueError("WarningRecord.provider must be a non-empty string")
        if not isinstance(self.source_record_id, str) or not self.source_record_id.strip():
            raise ValueError("WarningRecord.source_record_id must be non-empty")
        for name in ("valid_from", "fetched_at"):
            if not _is_utc(getattr(self, name)):
                raise ValueError(f"WarningRecord.{name} must be timezone-aware UTC")
        if self.valid_to is not None:
            if not _is_utc(self.valid_to):
                raise ValueError("WarningRecord.valid_to must be timezone-aware UTC")
            if self.valid_to <= self.valid_from:
                raise ValueError("WarningRecord.valid_to must be after valid_from")
        if self.area_geojson is not None and not isinstance(self.area_geojson, dict):
            raise TypeError("WarningRecord.area_geojson must be a dict or None")
        object.__setattr__(self, "status", _coerce_status(self.status))
        object.__setattr__(self, "mode", coerce_mode(self.mode))
        object.__setattr__(self, "category", _coerce_category(self.category))

    @property
    def dedup_key(self) -> str:
        """Stable business key: updates reuse ``provider + source_record_id``."""

        return f"{self.provider}:{self.source_record_id}"

    @property
    def has_geometry(self) -> bool:
        return self.area_geojson is not None

    @property
    def expiry_known(self) -> bool:
        return self.valid_to is not None

    @property
    def is_overlay(self) -> bool:
        return self.category is WarningCategory.DISASTER_OVERLAY

    @property
    def official(self) -> bool:
        return self.category is WarningCategory.OFFICIAL_METEOROLOGICAL

    def is_expired(self, now: datetime | None = None) -> bool:
        """True when the provider expiry has passed the reference instant."""

        if self.valid_to is None:
            return False
        reference = self.fetched_at if now is None else now
        if not _is_utc(reference):
            raise ValueError("reference instant must be timezone-aware UTC")
        return self.valid_to <= reference


@dataclass(frozen=True)
class WarningBatch:
    """Result of one warning adapter fetch (``specs/07`` §8).

    ``health`` is explicit because an empty but successful national feed means
    "the feed reports no current warnings" (``OK``), while a region without a
    reliable feed is ``UNKNOWN``. Adapters never return an empty ``OK`` batch for
    a failed or unrecognised payload.
    """

    records: tuple[WarningRecord, ...]
    partial: bool
    errors: tuple[WarningError, ...]
    fetched_at: datetime
    source: str
    health: FeedHealth
    mode: Mode = Mode.LIVE
    requests_made: int = 0
    not_modified: bool = False
    attribution: str | None = None

    def __post_init__(self) -> None:
        if not _is_utc(self.fetched_at):
            raise ValueError("WarningBatch.fetched_at must be timezone-aware UTC")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("WarningBatch.source must be a non-empty string")
        if not isinstance(self.records, tuple):
            raise TypeError("WarningBatch.records must be a tuple")
        if not isinstance(self.errors, tuple):
            raise TypeError("WarningBatch.errors must be a tuple")
        object.__setattr__(self, "health", _coerce_health(self.health))
        object.__setattr__(self, "mode", coerce_mode(self.mode))

    @property
    def record_count(self) -> int:
        return len(self.records)

    @property
    def has_unknown_expiry(self) -> bool:
        return any(not record.expiry_known for record in self.records)

    @property
    def has_missing_geometry(self) -> bool:
        return any(not record.has_geometry for record in self.records)


@runtime_checkable
class WarningProvider(Protocol):
    """Adapter contract from ``specs/07`` §8 (extended with provenance/mode)."""

    PROVIDER_ID: str

    async def fetch(
        self,
        region_code: str,
        mode: Mode = Mode.LIVE,
    ) -> WarningBatch:
        """Fetch and normalize warnings relevant to ``region_code``."""
        ...


def _coerce_status(value: AlertStatus | str) -> AlertStatus:
    if isinstance(value, AlertStatus):
        return value
    try:
        return AlertStatus(value)
    except ValueError as exc:
        raise ValueError(f"unknown warning status: {value!r}") from exc


def _coerce_category(value: WarningCategory | str) -> WarningCategory:
    if isinstance(value, WarningCategory):
        return value
    try:
        return WarningCategory(value)
    except ValueError as exc:
        raise ValueError(f"unknown warning category: {value!r}") from exc


def _coerce_health(value: FeedHealth | str) -> FeedHealth:
    if isinstance(value, FeedHealth):
        return value
    try:
        return FeedHealth(value)
    except ValueError as exc:
        raise ValueError(f"unknown feed health: {value!r}") from exc


def utc_now() -> datetime:
    """Default injectable clock value; tests and adapters override it."""

    return datetime.now(UTC)


__all__ = [
    "AlertStatus",
    "FeedHealth",
    "Mode",
    "WarningBatch",
    "WarningCategory",
    "WarningError",
    "WarningProvider",
    "WarningRecord",
    "coerce_mode",
    "utc_now",
]
