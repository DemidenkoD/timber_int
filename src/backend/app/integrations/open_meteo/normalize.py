"""Pure Open-Meteo response normalization.

Only this module knows the provider JSON shape. Functions here perform no I/O
and never mutate inputs, so the same payload always yields the same records.
Missing or null values become ``None``; they are never filled with zero.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .types import (
    PROVIDER_NAME,
    CurrentConditions,
    ForecastPoint,
    ForecastRecord,
    Mode,
    coerce_mode,
)

#: Variables requested for both ``current`` and ``hourly``; order is stable so
#: requests and fixtures are deterministic.
FORECAST_VARIABLES: tuple[str, ...] = (
    "temperature_2m",
    "wind_speed_10m",
    "wind_gusts_10m",
    "precipitation",
    "weather_code",
)

_MAX_ERROR_REASON = 200


class NormalizationError(ValueError):
    """The provider payload is structurally invalid.

    ``code`` is stable and safe to surface; ``message`` never contains raw
    provider payload text or credentials.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class NormalizationResult:
    """Normalized output for one multi-location response."""

    records: tuple[ForecastRecord, ...]
    current: tuple[CurrentConditions, ...]
    skipped_records: int = 0
    skipped_point_ids: tuple[str, ...] = ()


def parse_provider_timestamp(value: object) -> datetime | None:
    """Parse an Open-Meteo ISO-8601 timestamp into an hour-aligned UTC value.

    ``timezone=UTC`` makes Open-Meteo return naive strings such as
    ``2026-12-06T00:00``; those are interpreted as UTC. Offset timestamps are
    converted first and then floored to the hour so the persistence invariant
    (``valid_from`` on the UTC hour) always holds. Invalid values return
    ``None`` and the caller skips that record.
    """

    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    parsed = parsed.astimezone(UTC)
    return parsed.replace(minute=0, second=0, microsecond=0)


def _coerce_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        if math.isfinite(number):
            return number
    return None


def _coerce_weather_code(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    if isinstance(value, (int, float)):
        code = int(value)
        if 0 <= code <= 99:
            return code
    return None


def _extract_locations(payload: object) -> list[object]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, Mapping):
        if payload.get("error"):
            reason = str(payload.get("reason") or "unknown")[:_MAX_ERROR_REASON]
            raise NormalizationError(
                "provider_error",
                f"provider returned an error: {reason}",
            )
        return [payload]
    raise NormalizationError(
        "invalid_payload",
        "response root must be a JSON object or a list of location objects",
    )


def _series(hourly: Mapping[str, object], key: str, length: int) -> list[object]:
    """Return one hourly series, requiring array alignment when present."""

    raw = hourly.get(key)
    if raw is None:
        return [None] * length
    if not isinstance(raw, list):
        raise NormalizationError("invalid_payload", f"hourly.{key} must be a list")
    if len(raw) != length:
        raise NormalizationError(
            "invalid_payload",
            f"hourly.{key} has {len(raw)} entries but hourly.time has {length}",
        )
    return raw


def _normalize_current(
    raw: object,
    *,
    point: ForecastPoint,
    fetched_at: datetime,
    provider: str,
    ingestion_run_id: str | None,
    mode: Mode,
) -> CurrentConditions | None:
    if not isinstance(raw, Mapping):
        return None
    observed_at = parse_provider_timestamp(raw.get("time"))
    if observed_at is None:
        return None
    return CurrentConditions(
        point_id=point.id,
        observed_at=observed_at,
        temperature_c=_coerce_float(raw.get("temperature_2m")),
        wind_speed_kmh=_coerce_float(raw.get("wind_speed_10m")),
        wind_gust_kmh=_coerce_float(raw.get("wind_gusts_10m")),
        precipitation_mm=_coerce_float(raw.get("precipitation")),
        weather_code=_coerce_weather_code(raw.get("weather_code")),
        fetched_at=fetched_at,
        provider=provider,
        ingestion_run_id=ingestion_run_id,
        mode=mode,
    )


def _normalize_location(
    location: object,
    *,
    point: ForecastPoint,
    fetched_at: datetime,
    provider: str,
    ingestion_run_id: str | None,
    mode: Mode,
    horizon_hours: int | None,
) -> tuple[tuple[ForecastRecord, ...], CurrentConditions | None, int]:
    if not isinstance(location, Mapping):
        raise NormalizationError("invalid_payload", "location entry is not an object")
    if location.get("error"):
        reason = str(location.get("reason") or "unknown")[:_MAX_ERROR_REASON]
        raise NormalizationError("provider_error", f"provider returned an error: {reason}")

    hourly = location.get("hourly")
    if not isinstance(hourly, Mapping):
        raise NormalizationError("invalid_payload", "location is missing the hourly object")
    times = hourly.get("time")
    if not isinstance(times, list):
        raise NormalizationError("invalid_payload", "hourly.time is not a list")

    length = len(times)
    series = {name: _series(hourly, name, length) for name in FORECAST_VARIABLES}

    entries: list[tuple[datetime, int, ForecastRecord]] = []
    skipped = 0
    seen: set[datetime] = set()
    for index, raw_time in enumerate(times):
        valid_from = parse_provider_timestamp(raw_time)
        if valid_from is None or valid_from in seen:
            skipped += 1
            continue
        seen.add(valid_from)
        entries.append(
            (
                valid_from,
                index,
                ForecastRecord(
                    point_id=point.id,
                    valid_from=valid_from,
                    valid_to=valid_from + timedelta(hours=1),
                    temperature_c=_coerce_float(series["temperature_2m"][index]),
                    wind_speed_kmh=_coerce_float(series["wind_speed_10m"][index]),
                    wind_gust_kmh=_coerce_float(series["wind_gusts_10m"][index]),
                    precipitation_mm=_coerce_float(series["precipitation"][index]),
                    weather_code=_coerce_weather_code(series["weather_code"][index]),
                    fetched_at=fetched_at,
                    provider=provider,
                    ingestion_run_id=ingestion_run_id,
                    mode=mode,
                ),
            )
        )

    entries.sort(key=lambda item: (item[0], item[1]))
    if horizon_hours is not None and entries:
        cutoff = entries[0][0] + timedelta(hours=horizon_hours)
        entries = [entry for entry in entries if entry[0] < cutoff]

    current = _normalize_current(
        location.get("current"),
        point=point,
        fetched_at=fetched_at,
        provider=provider,
        ingestion_run_id=ingestion_run_id,
        mode=mode,
    )
    return tuple(record for _, _, record in entries), current, skipped


def normalize_forecast_response(
    payload: object,
    *,
    points: Sequence[ForecastPoint],
    fetched_at: datetime,
    mode: Mode | str = Mode.LIVE,
    ingestion_run_id: str | None = None,
    provider: str = PROVIDER_NAME,
    horizon_hours: int | None = None,
) -> NormalizationResult:
    """Map one Open-Meteo response to records in deterministic order.

    The response must contain exactly one location object per requested point,
    in request order (Open-Meteo preserves the comma-list order). Any structural
    mismatch raises ``NormalizationError`` so the adapter rejects the whole
    chunk instead of committing partial garbage.

    Ordering is point order, then ascending ``valid_from``. Records without a
    parseable timestamp are skipped and reported through ``skipped_records`` /
    ``skipped_point_ids``. ``horizon_hours`` optionally trims each point to the
    requested window measured from its first valid hour (fixture/replay use).
    """

    if not points:
        raise ValueError("points must not be empty")
    if fetched_at.tzinfo is None or fetched_at.utcoffset() != timedelta(0):
        raise ValueError("fetched_at must be timezone-aware UTC")
    fetched_at = fetched_at.astimezone(UTC)
    resolved_mode = coerce_mode(mode)
    if horizon_hours is not None and (
        isinstance(horizon_hours, bool) or not isinstance(horizon_hours, int) or horizon_hours < 1
    ):
        raise ValueError("horizon_hours must be a positive integer")

    locations = _extract_locations(payload)
    if len(locations) != len(points):
        raise NormalizationError(
            "invalid_payload",
            f"expected {len(points)} location payloads, got {len(locations)}",
        )

    records: list[ForecastRecord] = []
    current: list[CurrentConditions] = []
    skipped_records = 0
    skipped_point_ids: list[str] = []

    for point, location in zip(points, locations, strict=True):
        point_records, point_current, skipped = _normalize_location(
            location,
            point=point,
            fetched_at=fetched_at,
            provider=provider,
            ingestion_run_id=ingestion_run_id,
            mode=resolved_mode,
            horizon_hours=horizon_hours,
        )
        records.extend(point_records)
        if point_current is not None:
            current.append(point_current)
        if skipped:
            skipped_records += skipped
            skipped_point_ids.append(point.id)

    return NormalizationResult(
        records=tuple(records),
        current=tuple(current),
        skipped_records=skipped_records,
        skipped_point_ids=tuple(skipped_point_ids),
    )


__all__ = [
    "FORECAST_VARIABLES",
    "NormalizationError",
    "NormalizationResult",
    "normalize_forecast_response",
    "parse_provider_timestamp",
]
