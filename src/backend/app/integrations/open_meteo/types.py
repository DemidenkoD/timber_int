"""Normalized forecast types shared across weather adapters.

Domain and persistence code consume these types only; provider JSON never
leaves the adapter boundary (``specs/07`` §1). Every record carries mandatory
provenance (C-08): provider, fetched-at, valid-from/to, ingestion run and mode.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol, runtime_checkable

PROVIDER_NAME = "open-meteo"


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


class SourceHealth(StrEnum):
    """Feed health states from ``specs/07`` §10.

    The adapter returns ``OK``/``PARTIAL``/``FAILED``/``UNKNOWN`` directly.
    ``STALE`` is computed by the ingestion layer because it needs the expected
    cadence and the age of the last-good snapshot (T1-06b).
    """

    OK = "OK"
    STALE = "STALE"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


def _is_utc(value: object) -> bool:
    return (
        isinstance(value, datetime)
        and value.tzinfo is not None
        and value.utcoffset() == timedelta(0)
    )


@dataclass(frozen=True)
class ForecastPoint:
    """A monitoring point the adapter requests a forecast for.

    Coordinates are representative operational points, never sensitive
    specimen locations (C-15).
    """

    id: str
    lat: float
    lon: float

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("ForecastPoint.id must be a non-empty string")
        for name, value, low, high in (
            ("lat", self.lat, -90.0, 90.0),
            ("lon", self.lon, -180.0, 180.0),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise TypeError(f"ForecastPoint.{name} must be a number")
            if not math.isfinite(float(value)) or not low <= float(value) <= high:
                raise ValueError(f"ForecastPoint.{name} must be within [{low}, {high}]")


@dataclass(frozen=True)
class ForecastRecord:
    """One normalized hourly forecast row (maps to ``WeatherForecast``).

    ``valid_from`` is aligned to the UTC hour and ``valid_to`` is exactly one
    hour later (``specs/03`` §11). Missing provider values stay ``None``; they
    are never coerced to zero.
    """

    point_id: str
    valid_from: datetime
    valid_to: datetime
    temperature_c: float | None
    wind_speed_kmh: float | None
    wind_gust_kmh: float | None
    precipitation_mm: float | None
    weather_code: int | None
    fetched_at: datetime
    provider: str = PROVIDER_NAME
    source_record_id: str | None = None
    ingestion_run_id: str | None = None
    mode: Mode = Mode.LIVE

    def __post_init__(self) -> None:
        for name in ("valid_from", "valid_to", "fetched_at"):
            if not _is_utc(getattr(self, name)):
                raise ValueError(f"ForecastRecord.{name} must be timezone-aware UTC")
        if self.valid_to <= self.valid_from:
            raise ValueError("ForecastRecord.valid_to must be after valid_from")
        if self.valid_from.minute or self.valid_from.second or self.valid_from.microsecond:
            raise ValueError("ForecastRecord.valid_from must be aligned to the UTC hour")


@dataclass(frozen=True)
class CurrentConditions:
    """Normalized current conditions for one point.

    Open-Meteo labels these values "current"; they are not observations and
    must be displayed separately from the hourly forecast (``specs/07`` §3).
    """

    point_id: str
    observed_at: datetime
    temperature_c: float | None
    wind_speed_kmh: float | None
    wind_gust_kmh: float | None
    precipitation_mm: float | None
    weather_code: int | None
    fetched_at: datetime
    provider: str = PROVIDER_NAME
    source_record_id: str | None = None
    ingestion_run_id: str | None = None
    mode: Mode = Mode.LIVE

    def __post_init__(self) -> None:
        for name in ("observed_at", "fetched_at"):
            if not _is_utc(getattr(self, name)):
                raise ValueError(f"CurrentConditions.{name} must be timezone-aware UTC")


@dataclass(frozen=True)
class BatchError:
    """Structured, provider-format-free error for a failed part of a batch."""

    code: str
    message: str
    point_ids: tuple[str, ...] = ()
    retryable: bool = False
    attempts: int = 1


@dataclass(frozen=True)
class ForecastBatch:
    """Result of one adapter fetch.

    ``partial`` is true when at least one record was produced and at least one
    point or record failed. An all-failed fetch returns no records, ``errors``
    populated and health ``FAILED``; it never invents values.
    """

    records: tuple[ForecastRecord, ...]
    current: Mapping[str, CurrentConditions]
    partial: bool
    errors: tuple[BatchError, ...]
    fetched_at: datetime
    source: str = PROVIDER_NAME
    mode: Mode = Mode.LIVE
    requests_made: int = 0

    def __post_init__(self) -> None:
        if not _is_utc(self.fetched_at):
            raise ValueError("ForecastBatch.fetched_at must be timezone-aware UTC")

    @property
    def health(self) -> SourceHealth:
        """Feed health for the ingestion run, without wall-clock staleness."""

        if not self.records and not self.current:
            return SourceHealth.FAILED if self.errors else SourceHealth.UNKNOWN
        if self.partial or self.errors:
            return SourceHealth.PARTIAL
        return SourceHealth.OK


@runtime_checkable
class ForecastProvider(Protocol):
    """Adapter contract from ``specs/07`` §8 (extended with provenance)."""

    async def fetch(
        self,
        points: Sequence[ForecastPoint],
        horizon_hours: int = 72,
        mode: Mode = Mode.LIVE,
        *,
        ingestion_run_id: str | None = None,
    ) -> ForecastBatch:
        """Fetch and normalize a forecast batch for ``points``."""
        ...


__all__ = [
    "PROVIDER_NAME",
    "BatchError",
    "CurrentConditions",
    "ForecastBatch",
    "ForecastPoint",
    "ForecastProvider",
    "ForecastRecord",
    "Mode",
    "SourceHealth",
    "coerce_mode",
]
