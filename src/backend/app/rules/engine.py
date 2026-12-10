"""Deterministic internal-alert rule engine (P1-06, ADR-0010 §5).

The engine is a pure function over the effective thresholds and hourly forecast
rows: no randomness, no wall clock, no AI, no I/O.  The caller loads
``weather_forecasts`` rows (``load_forecast_hours``) and resolves thresholds
(``resolve_effective_thresholds``); the same inputs always produce the same
matches in the same order, which is what makes AC-17 replay-stable.

Metrics
-------
``WIND_SPEED``/``WIND_GUST``
    Hourly ``GTE``/``LTE`` comparison on the forecast column (km/h).
``PRECIP_ACCUM``
    Rolling sum of hourly precipitation over ``window_hours`` ending at the
    hour.  A window is evaluated only when every hour is present and no value
    is missing: absent data is never treated as zero (C-09/BR-08).
``WEATHER_CODE``
    Forecast ``weather_code`` membership in ``weather_codes``.
``COMPOUND``
    Every referenced rule fires on the same point and hour.  Consecutive shared
    hours are merged exactly like a scalar rule; cross-rule coincidence itself
    stays a read-model union, not a third alert (ADR-0010 §5).

Merging
-------
Consecutive firing hours of the same rule/point merge into one validity
interval: ``valid_from`` of the first hour to ``valid_to`` of the last hour.
A missing or non-firing hour splits the interval, so dedup keys stay stable.
"""

from __future__ import annotations

import hashlib
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import Mode
from app.models.reference import MonitoringPoint
from app.models.rules import RuleComparator, RuleMetric
from app.models.weather import WeatherForecast

from .thresholds import EffectiveThreshold

#: Chosen over the adapter provider name so an internal alert can never be
#: mistaken for an official warning (BR-01, ADR-0010 §4).
INTERNAL_PROVIDER = "internal-rules"

#: Provider preference when a point/hour has rows from more than one provider.
_PREFERRED_PROVIDER = "open-meteo"

#: Fixed namespace for deterministic internal-alert row ids (AC-17).
INTERNAL_ALERT_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "timber-intelligence/internal-rule-alert")

_ONE_HOUR = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class ForecastHour:
    """One normalized hourly forecast row consumed by the engine."""

    point_id: uuid.UUID
    valid_from: datetime
    valid_to: datetime
    wind_speed_kmh: Decimal | None = None
    wind_gust_kmh: Decimal | None = None
    precipitation_mm: Decimal | None = None
    weather_code: int | None = None
    fetched_at: datetime | None = None
    ingestion_run_id: uuid.UUID | None = None
    provider: str = _PREFERRED_PROVIDER
    source_record_id: str | None = None


@dataclass(frozen=True, slots=True)
class AlertMatch:
    """One candidate internal alert: a rule firing over a merged interval."""

    rule_id: str
    threshold_id: uuid.UUID
    threshold_version: int
    severity: str
    region_id: uuid.UUID
    point_id: uuid.UUID
    interval_start: datetime
    interval_end: datetime
    rule_facts: dict[str, Any]
    fetched_at: datetime | None
    ingestion_run_id: uuid.UUID | None
    source_record_id: str | None
    provider: str = INTERNAL_PROVIDER

    @property
    def dedup_key(self) -> str:
        return internal_alert_dedup_key(
            self.rule_id, self.point_id, self.interval_start, self.severity
        )

    @property
    def alert_id(self) -> uuid.UUID:
        return internal_alert_id(self.dedup_key)


@dataclass(frozen=True, slots=True)
class _Firing:
    """A single hour in which a rule fires."""

    hour: ForecastHour
    value: Decimal
    metric: str
    window_start: datetime
    window_end: datetime
    window_hours: int
    extra: Mapping[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Clock and JSON helpers
# ---------------------------------------------------------------------------


def _as_utc(value: datetime, *, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    return value.astimezone(UTC)


def utc_iso(value: datetime) -> str:
    """Canonical UTC instant used in dedup keys and rule facts."""

    return _as_utc(value, field_name="instant").strftime("%Y-%m-%dT%H:%M:%SZ")


def _number(value: Decimal | int | float | None) -> float | None:
    if value is None:
        return None
    return float(value)


def _decimal(value: Decimal | int | float | None) -> Decimal | None:
    if value is None:
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


# ---------------------------------------------------------------------------
# Dedup / identity (``specs/03`` §7, AC-03, AC-17)
# ---------------------------------------------------------------------------


def internal_alert_dedup_key(
    rule_id: str,
    point_id: uuid.UUID | str,
    interval_start: datetime,
    severity: str,
) -> str:
    """``sha256(rule_id | point_id | interval_start_utc | severity)``.

    A plain 64-character hex digest is stored in ``weather_alerts.dedup_key``
    (``varchar(128)``).  The key is part of the public contract because case
    generation must recompute it without importing persistence internals.
    """

    raw = "|".join(
        (
            str(rule_id),
            str(point_id).lower(),
            utc_iso(interval_start),
            str(severity),
        )
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def internal_alert_id(dedup_key: str) -> uuid.UUID:
    """Deterministic row id so a replay reproduces the same alert ids (AC-17)."""

    return uuid.uuid5(INTERNAL_ALERT_NAMESPACE, dedup_key)


# ---------------------------------------------------------------------------
# Forecast loading
# ---------------------------------------------------------------------------


def load_forecast_hours(
    session: Session,
    *,
    region_id: uuid.UUID | str,
    mode: Mode | str,
    valid_from_gte: datetime | None = None,
    valid_from_lt: datetime | None = None,
) -> list[ForecastHour]:
    """Load mode-scoped forecast rows for every monitoring point in a region.

    No wall clock is read.  Optional bounds let REPLAY pass the scenario window;
    LIVE normally evaluates the whole stored 72 h horizon.
    """

    resolved_mode = Mode(mode)
    resolved_region = region_id if isinstance(region_id, uuid.UUID) else uuid.UUID(str(region_id))
    statement = (
        select(WeatherForecast)
        .join(MonitoringPoint, WeatherForecast.point_id == MonitoringPoint.id)
        .where(
            WeatherForecast.mode == resolved_mode,
            MonitoringPoint.region_id == resolved_region,
        )
        .order_by(
            WeatherForecast.point_id,
            WeatherForecast.valid_from,
            WeatherForecast.provider,
        )
    )
    if valid_from_gte is not None:
        statement = statement.where(
            WeatherForecast.valid_from >= _as_utc(valid_from_gte, field_name="valid_from_gte")
        )
    if valid_from_lt is not None:
        statement = statement.where(
            WeatherForecast.valid_from < _as_utc(valid_from_lt, field_name="valid_from_lt")
        )

    return [
        ForecastHour(
            point_id=row.point_id,
            valid_from=row.valid_from,
            valid_to=row.valid_to,
            wind_speed_kmh=row.wind_speed_kmh,
            wind_gust_kmh=row.wind_gust_kmh,
            precipitation_mm=row.precipitation_mm,
            weather_code=row.weather_code,
            fetched_at=row.fetched_at,
            ingestion_run_id=row.ingestion_run_id,
            provider=row.provider,
            source_record_id=row.source_record_id,
        )
        for row in session.scalars(statement)
    ]


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


def _compare(value: Decimal, comparator: RuleComparator | None, threshold: Decimal | None) -> bool:
    if comparator is None or threshold is None:  # pragma: no cover - DB CHECK forbids
        return False
    if comparator is RuleComparator.GTE:
        return value >= threshold
    if comparator is RuleComparator.LTE:
        return value <= threshold
    return False


def _preferred_rows(hours: Sequence[ForecastHour]) -> dict[datetime, ForecastHour]:
    """One forecast row per hour, preferring Open-Meteo deterministically."""

    chosen: dict[datetime, ForecastHour] = {}
    for hour in hours:
        start = _as_utc(hour.valid_from, field_name="valid_from")
        current = chosen.get(start)
        if current is None or (hour.provider != _PREFERRED_PROVIDER, hour.provider) < (
            current.provider != _PREFERRED_PROVIDER,
            current.provider,
        ):
            chosen[start] = hour
    return chosen


def _scalar_firings(
    threshold: EffectiveThreshold,
    by_time: Mapping[datetime, ForecastHour],
) -> dict[datetime, _Firing]:
    firings: dict[datetime, _Firing] = {}
    code_set = set(threshold.weather_codes)

    if threshold.metric is RuleMetric.PRECIP_ACCUM:
        window_hours = max(1, threshold.window_hours)
        for start, hour in by_time.items():
            window_start = start - timedelta(hours=window_hours - 1)
            window: list[ForecastHour] = []
            complete = True
            for offset in range(window_hours):
                item = by_time.get(window_start + timedelta(hours=offset))
                if item is None or item.precipitation_mm is None:
                    complete = False
                    break
                window.append(item)
            if not complete:
                continue
            total = sum((item.precipitation_mm for item in window), Decimal("0"))
            if _compare(total, threshold.comparator, threshold.threshold_value):
                firings[start] = _Firing(
                    hour=hour,
                    value=total,
                    metric=RuleMetric.PRECIP_ACCUM.value,
                    window_start=window_start,
                    window_end=hour.valid_to,
                    window_hours=window_hours,
                )
        return firings

    for start, hour in by_time.items():
        if threshold.metric is RuleMetric.WIND_SPEED:
            raw = hour.wind_speed_kmh
        elif threshold.metric is RuleMetric.WIND_GUST:
            raw = hour.wind_gust_kmh
        elif threshold.metric is RuleMetric.WEATHER_CODE:
            if hour.weather_code is None or int(hour.weather_code) not in code_set:
                continue
            firings[start] = _Firing(
                hour=hour,
                value=Decimal(int(hour.weather_code)),
                metric=RuleMetric.WEATHER_CODE.value,
                window_start=start,
                window_end=hour.valid_to,
                window_hours=1,
                extra={"weather_code": int(hour.weather_code)},
            )
            continue
        else:  # COMPOUND is resolved separately; unknown metrics never fire.
            continue

        value = _decimal(raw)
        if value is None:
            continue
        if _compare(value, threshold.comparator, threshold.threshold_value):
            firings[start] = _Firing(
                hour=hour,
                value=value,
                metric=threshold.metric.value,
                window_start=start,
                window_end=hour.valid_to,
                window_hours=1,
            )
    return firings


def _compound_firings(
    threshold: EffectiveThreshold,
    by_time: Mapping[datetime, ForecastHour],
    thresholds_by_rule: Mapping[str, EffectiveThreshold],
    memo: dict[str, dict[datetime, _Firing]],
    stack: frozenset[str],
) -> dict[datetime, _Firing]:
    component_maps: list[tuple[str, dict[datetime, _Firing]]] = []
    for reference in threshold.all_of_rule_ids:
        referenced = thresholds_by_rule.get(reference)
        if referenced is None:
            # A missing/disabled reference cannot fire, so the compound cannot.
            return {}
        component_maps.append(
            (
                reference,
                _rule_firings(referenced, by_time, thresholds_by_rule, memo, stack),
            )
        )
    if not component_maps:
        return {}

    common = set(by_time)
    for _, firing_map in component_maps:
        common.intersection_update(firing_map)
    firings: dict[datetime, _Firing] = {}
    for start in sorted(common):
        components = [firing_map[start] for _, firing_map in component_maps]
        extra = {
            "components": [
                {
                    "rule_id": reference,
                    "matched_metric": component.metric,
                    "evaluated_value": _number(component.value),
                    "forecast_valid_from_utc": utc_iso(component.hour.valid_from),
                    "window_start_utc": utc_iso(component.window_start),
                    "window_end_utc": utc_iso(component.window_end),
                    "window_hours": component.window_hours,
                }
                for (reference, _), component in zip(component_maps, components, strict=True)
            ]
        }
        hour = by_time[start]
        firings[start] = _Firing(
            hour=hour,
            value=max(component.value for component in components),
            metric=RuleMetric.COMPOUND.value,
            window_start=start,
            window_end=max(component.window_end for component in components),
            window_hours=max(component.window_hours for component in components),
            extra=extra,
        )
    return firings


def _rule_firings(
    threshold: EffectiveThreshold,
    by_time: Mapping[datetime, ForecastHour],
    thresholds_by_rule: Mapping[str, EffectiveThreshold],
    memo: dict[str, dict[datetime, _Firing]],
    stack: frozenset[str],
) -> dict[datetime, _Firing]:
    cached = memo.get(threshold.rule_id)
    if cached is not None:
        return cached
    if threshold.rule_id in stack:
        # A compound cycle cannot be satisfied; stop without raising.
        return {}
    if threshold.metric is RuleMetric.COMPOUND:
        result = _compound_firings(
            threshold, by_time, thresholds_by_rule, memo, stack | {threshold.rule_id}
        )
    else:
        result = _scalar_firings(threshold, by_time)
    memo[threshold.rule_id] = result
    return result


def _merge_firings(
    threshold: EffectiveThreshold,
    firings: Mapping[datetime, _Firing],
) -> list[tuple[list[_Firing], _Firing]]:
    """Merge consecutive firing hours; return ``(group, representative)`` pairs."""

    ordered = [firings[start] for start in sorted(firings)]
    groups: list[list[_Firing]] = []
    for firing in ordered:
        if not groups:
            groups.append([firing])
            continue
        previous = groups[-1][-1]
        if _as_utc(previous.hour.valid_to, field_name="valid_to") == _as_utc(
            firing.hour.valid_from, field_name="valid_from"
        ):
            groups[-1].append(firing)
        else:
            groups.append([firing])

    merged: list[tuple[list[_Firing], _Firing]] = []
    for group in groups:
        merged.append((group, _representative(threshold, group)))
    return merged


def _representative(threshold: EffectiveThreshold, group: Sequence[_Firing]) -> _Firing:
    """Pick the hour that supplied the extreme value (provenance source)."""

    if threshold.metric is RuleMetric.COMPOUND:
        return group[0]
    if threshold.comparator is RuleComparator.LTE:
        return min(group, key=lambda firing: (firing.value, firing.hour.valid_from))
    if threshold.comparator is RuleComparator.GTE:
        return max(group, key=lambda firing: (firing.value, -firing.hour.valid_from.timestamp()))
    return group[0]


def _extreme(threshold: EffectiveThreshold, group: Sequence[_Firing]) -> Decimal:
    if threshold.comparator is RuleComparator.LTE:
        return min(firing.value for firing in group)
    return max(firing.value for firing in group)


def _rule_facts(
    threshold: EffectiveThreshold,
    group: Sequence[_Firing],
    representative: _Firing,
) -> dict[str, Any]:
    interval_start = group[0].hour.valid_from
    interval_end = group[-1].hour.valid_to
    facts: dict[str, Any] = {
        "rule_id": threshold.rule_id,
        "metric": threshold.metric.value,
        "matched_metric": representative.metric,
        "comparator": threshold.comparator.value if threshold.comparator else None,
        "threshold_value": _number(threshold.threshold_value),
        "evaluated_value": _number(representative.value),
        "extreme_value": _number(_extreme(threshold, group)),
        "window_hours": representative.window_hours,
        "window_start_utc": utc_iso(representative.window_start),
        "window_end_utc": utc_iso(representative.window_end),
        "forecast_valid_from_utc": utc_iso(representative.hour.valid_from),
        "forecast_valid_to_utc": utc_iso(representative.hour.valid_to),
        "interval_start_utc": utc_iso(interval_start),
        "interval_end_utc": utc_iso(interval_end),
        "merged_hours": len(group),
        "provider": representative.hour.provider,
        "source_record_id": representative.hour.source_record_id,
        "threshold_version": threshold.version,
        "severity": threshold.severity,
    }
    if threshold.metric is RuleMetric.WEATHER_CODE:
        facts["weather_codes"] = list(threshold.weather_codes)
    if threshold.metric is RuleMetric.COMPOUND:
        facts["all_of_rule_ids"] = list(threshold.all_of_rule_ids)
    facts.update(representative.extra)
    return facts


def _threshold_index(
    thresholds: Sequence[EffectiveThreshold],
) -> dict[str, EffectiveThreshold]:
    """One threshold per rule id; the highest version wins if duplicated."""

    indexed: dict[str, EffectiveThreshold] = {}
    for threshold in thresholds:
        current = indexed.get(threshold.rule_id)
        if current is None or threshold.version > current.version:
            indexed[threshold.rule_id] = threshold
    return indexed


def evaluate(
    thresholds: Sequence[EffectiveThreshold],
    forecasts: Sequence[ForecastHour],
) -> list[AlertMatch]:
    """Evaluate effective thresholds over forecast rows, deterministically.

    Ordering is ``(rule_id, point_id, interval_start)`` so a caller can persist
    the output in stable order (AC-17).  A region with no thresholds returns an
    empty list; the caller must still report ``RULE COVERAGE: NONE`` rather than
    treating that as "no hazard" (C-09, BR-08).
    """

    by_point: dict[uuid.UUID, list[ForecastHour]] = defaultdict(list)
    for forecast in forecasts:
        by_point[forecast.point_id].append(forecast)

    thresholds_by_rule = _threshold_index(thresholds)
    matches: list[AlertMatch] = []

    for point_id in sorted(by_point, key=str):
        by_time = _preferred_rows(by_point[point_id])
        memo: dict[str, dict[datetime, _Firing]] = {}
        for rule_id in sorted(thresholds_by_rule):
            threshold = thresholds_by_rule[rule_id]
            firings = _rule_firings(threshold, by_time, thresholds_by_rule, memo, frozenset())
            if not firings:
                continue
            for group, representative in _merge_firings(threshold, firings):
                matches.append(
                    AlertMatch(
                        rule_id=threshold.rule_id,
                        threshold_id=threshold.id,
                        threshold_version=threshold.version,
                        severity=threshold.severity,
                        region_id=threshold.region_id,
                        point_id=point_id,
                        interval_start=group[0].hour.valid_from,
                        interval_end=group[-1].hour.valid_to,
                        rule_facts=_rule_facts(threshold, group, representative),
                        fetched_at=representative.hour.fetched_at,
                        ingestion_run_id=representative.hour.ingestion_run_id,
                        source_record_id=representative.hour.source_record_id,
                    )
                )

    matches.sort(
        key=lambda match: (
            match.rule_id,
            str(match.point_id),
            _as_utc(match.interval_start, field_name="interval_start"),
        )
    )
    return matches


__all__ = [
    "INTERNAL_ALERT_NAMESPACE",
    "INTERNAL_PROVIDER",
    "AlertMatch",
    "ForecastHour",
    "evaluate",
    "internal_alert_dedup_key",
    "internal_alert_id",
    "load_forecast_hours",
    "utc_iso",
]
