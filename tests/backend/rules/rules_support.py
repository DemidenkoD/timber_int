"""Shared builders for the T1-09 rule-engine tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from geoalchemy2.elements import WKTElement
from sqlalchemy import select

from app.models.enums import IngestionStatus, Mode, RegionLevel
from app.models.reference import MonitoringPoint, Region
from app.models.rules import RuleComparator, RuleMetric, RuleThreshold
from app.models.weather import IngestionRun, WeatherForecast
from app.rules.engine import AlertMatch, ForecastHour

API = "/api/v1"
PASSWORD = "correct-horse-battery-staple"
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
EFFECTIVE = datetime(2026, 1, 1, tzinfo=UTC)
FUTURE = datetime(2026, 12, 1, tzinfo=UTC)
GEOMETRY = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"


def make_region(db, code: str = "SEA-ISL", *, mode: Mode = Mode.LIVE) -> Region:
    region = Region(
        code=code,
        name=f"{code} test region",
        level=RegionLevel.REGION,
        geometry=WKTElement(GEOMETRY, srid=4326),
        timezone="UTC",
        active=True,
        mode=mode,
    )
    db.add(region)
    db.flush()
    return region


def make_point(db, region: Region, name: str = "Pontianak") -> MonitoringPoint:
    point = MonitoringPoint(
        region_id=region.id,
        name=name,
        lat=-0.03,
        lon=109.33,
        timezone="UTC",
        active=True,
    )
    db.add(point)
    db.flush()
    return point


def make_run(db, *, mode: Mode = Mode.LIVE, started_at: datetime = NOW) -> IngestionRun:
    run = IngestionRun(
        provider="open-meteo",
        started_at=started_at,
        finished_at=started_at,
        status=IngestionStatus.SUCCESS,
        records_in=0,
        records_upserted=0,
        mode=mode,
    )
    db.add(run)
    db.flush()
    return run


def make_threshold(
    db,
    region: Region,
    *,
    mode: Mode = Mode.LIVE,
    rule_id: str = "SEA-GUST-01",
    version: int = 1,
    metric: RuleMetric = RuleMetric.WIND_GUST,
    comparator: RuleComparator | None = RuleComparator.GTE,
    threshold_value: float | None = 90.0,
    window_hours: int | None = 1,
    weather_codes: list[int] | None = None,
    all_of_rule_ids: list[str] | None = None,
    severity: str = "HIGH",
    enabled: bool = True,
    effective_from: datetime = EFFECTIVE,
) -> RuleThreshold:
    row = RuleThreshold(
        mode=mode,
        region_id=region.id,
        rule_id=rule_id,
        version=version,
        metric=metric,
        comparator=comparator,
        threshold_value=threshold_value,
        window_hours=window_hours,
        weather_codes=weather_codes if weather_codes is not None else [],
        all_of_rule_ids=all_of_rule_ids if all_of_rule_ids is not None else [],
        severity=severity,
        enabled=enabled,
        effective_from=effective_from,
    )
    db.add(row)
    db.flush()
    return row


def make_forecast(
    db,
    run: IngestionRun,
    point: MonitoringPoint,
    valid_from: datetime,
    *,
    mode: Mode = Mode.LIVE,
    wind_speed_kmh: float | None = None,
    wind_gust_kmh: float | None = None,
    precipitation_mm: float | None = None,
    weather_code: int | None = None,
    fetched_at: datetime | None = None,
    provider: str = "open-meteo",
) -> WeatherForecast:
    row = WeatherForecast(
        point_id=point.id,
        provider=provider,
        source_record_id=None,
        fetched_at=fetched_at or valid_from,
        valid_from=valid_from,
        valid_to=valid_from + timedelta(hours=1),
        temperature_c=28.0,
        wind_speed_kmh=wind_speed_kmh,
        wind_gust_kmh=wind_gust_kmh,
        precipitation_mm=precipitation_mm,
        weather_code=weather_code,
        raw_json=None,
        ingestion_run_id=run.id,
        mode=mode,
    )
    db.add(row)
    db.flush()
    return row


def effective_threshold(
    *,
    rule_id: str = "SEA-GUST-01",
    version: int = 1,
    metric: RuleMetric = RuleMetric.WIND_GUST,
    comparator: RuleComparator | None = RuleComparator.GTE,
    threshold_value: float | None = 90.0,
    window_hours: int = 1,
    weather_codes: tuple[int, ...] = (),
    all_of_rule_ids: tuple[str, ...] = (),
    severity: str = "HIGH",
) -> Any:
    from app.rules.thresholds import EffectiveThreshold

    return EffectiveThreshold(
        id=uuid.uuid5(uuid.NAMESPACE_URL, f"{rule_id}:{version}"),
        mode=Mode.LIVE,
        region_id=uuid.uuid4(),
        rule_id=rule_id,
        version=version,
        metric=metric,
        comparator=comparator,
        threshold_value=Decimal(str(threshold_value)) if threshold_value is not None else None,
        window_hours=window_hours,
        weather_codes=weather_codes,
        all_of_rule_ids=all_of_rule_ids,
        severity=severity,
        enabled=True,
        effective_from=EFFECTIVE,
        created_at=EFFECTIVE,
        created_by=None,
        note=None,
    )


def forecast_series(
    point_id: uuid.UUID,
    values: list[dict[str, Any]],
    *,
    start: datetime = NOW,
    run_id: uuid.UUID | None = None,
    provider: str = "open-meteo",
) -> list[ForecastHour]:
    """Build hourly ``ForecastHour`` rows from per-hour value dicts."""

    rows: list[ForecastHour] = []
    for index, values_for_hour in enumerate(values):
        valid_from = start + timedelta(hours=index)
        rows.append(
            ForecastHour(
                point_id=point_id,
                valid_from=valid_from,
                valid_to=valid_from + timedelta(hours=1),
                wind_speed_kmh=_decimal(values_for_hour.get("wind_speed_kmh")),
                wind_gust_kmh=_decimal(values_for_hour.get("wind_gust_kmh")),
                precipitation_mm=_decimal(values_for_hour.get("precipitation_mm")),
                weather_code=values_for_hour.get("weather_code"),
                fetched_at=values_for_hour.get("fetched_at") or valid_from,
                ingestion_run_id=run_id or uuid.uuid4(),
                provider=provider,
                source_record_id=values_for_hour.get("source_record_id"),
            )
        )
    return rows


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))


def make_match(
    *,
    rule_id: str = "SEA-GUST-01",
    severity: str = "HIGH",
    point_id: uuid.UUID,
    region_id: uuid.UUID,
    interval_start: datetime = NOW,
    interval_end: datetime | None = None,
    metric: str = "WIND_GUST",
    evaluated_value: float = 120.0,
    fetched_at: datetime = NOW,
    ingestion_run_id: uuid.UUID,
    threshold_id: uuid.UUID,
    threshold_version: int = 1,
) -> AlertMatch:
    return AlertMatch(
        rule_id=rule_id,
        threshold_id=threshold_id,
        threshold_version=threshold_version,
        severity=severity,
        region_id=region_id,
        point_id=point_id,
        interval_start=interval_start,
        interval_end=interval_end or interval_start + timedelta(hours=3),
        rule_facts={
            "rule_id": rule_id,
            "metric": metric,
            "matched_metric": metric,
            "comparator": "GTE",
            "threshold_value": 90.0,
            "evaluated_value": evaluated_value,
            "extreme_value": evaluated_value,
            "window_hours": 1,
            "window_start_utc": interval_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "window_end_utc": (interval_start + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "interval_start_utc": interval_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "interval_end_utc": (interval_end or interval_start + timedelta(hours=3)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "merged_hours": 3,
        },
        fetched_at=fetched_at,
        ingestion_run_id=ingestion_run_id,
        source_record_id=None,
    )


def make_match_for(
    db,
    region: Region,
    point: MonitoringPoint,
    run: IngestionRun,
    *,
    rule_id: str = "SEA-GUST-01",
    threshold_version: int = 1,
    metric: RuleMetric = RuleMetric.WIND_GUST,
    comparator: RuleComparator = RuleComparator.GTE,
    threshold_value: float = 90.0,
    window_hours: int = 1,
    **match_kwargs: Any,
) -> AlertMatch:
    """Build a match whose ``threshold_id`` satisfies the weather_alerts FK."""

    threshold = db.scalars(
        select(RuleThreshold).where(
            RuleThreshold.region_id == region.id,
            RuleThreshold.mode == Mode.LIVE,
            RuleThreshold.rule_id == rule_id,
            RuleThreshold.version == threshold_version,
        )
    ).first()
    if threshold is None:
        threshold = make_threshold(
            db,
            region,
            rule_id=rule_id,
            version=threshold_version,
            metric=metric,
            comparator=comparator,
            threshold_value=threshold_value,
            window_hours=window_hours,
        )
    return make_match(
        rule_id=rule_id,
        point_id=point.id,
        region_id=region.id,
        ingestion_run_id=run.id,
        threshold_id=threshold.id,
        threshold_version=threshold.version,
        **match_kwargs,
    )


__all__ = [
    "API",
    "EFFECTIVE",
    "FUTURE",
    "GEOMETRY",
    "NOW",
    "PASSWORD",
    "effective_threshold",
    "forecast_series",
    "make_forecast",
    "make_match",
    "make_match_for",
    "make_point",
    "make_region",
    "make_run",
    "make_threshold",
]
