"""Shared builders for the T1-02a schema-extension tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from app.models import (
    IngestionRun,
    MonitoringPoint,
    Region,
    RuleThreshold,
    User,
    WeatherAlert,
)
from app.models.enums import IngestionStatus, Mode, RegionLevel, WarningStatus
from app.models.rules import RuleComparator, RuleMetric
from app.models.weather import AlertKind

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"
_UNSET = object()


def make_region(mode: Mode = Mode.LIVE) -> Region:
    token = uuid.uuid4().hex[:8]
    return Region(
        id=uuid.uuid4(),
        code=f"REG-{token}",
        name="Test Region",
        level=RegionLevel.REGION,
        geometry=MULTIPOLYGON_WKT,
        timezone="UTC",
        active=True,
        mode=mode,
    )


def make_user() -> User:
    token = uuid.uuid4().hex
    return User(
        id=uuid.uuid4(),
        username=f"user-{token}",
        password_hash="not-a-real-hash",
        display_name="Test User",
        roles=["admin"],
        region_ids=[],
    )


def make_point(region: Region, name: str | None = None) -> MonitoringPoint:
    return MonitoringPoint(
        id=uuid.uuid4(),
        region_id=region.id,
        name=name or f"Point-{uuid.uuid4().hex[:6]}",
        lat=0.0,
        lon=-60.0,
        timezone="UTC",
        active=True,
    )


def make_run(mode: Mode = Mode.LIVE) -> IngestionRun:
    return IngestionRun(
        id=uuid.uuid4(),
        provider="open-meteo",
        started_at=NOW,
        finished_at=NOW,
        status=IngestionStatus.SUCCESS,
        records_in=1,
        records_upserted=1,
        mode=mode,
    )


def make_threshold(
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
    created_by: uuid.UUID | None = None,
    note: str | None = None,
) -> RuleThreshold:
    return RuleThreshold(
        id=uuid.uuid4(),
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
        effective_from=NOW,
        created_by=created_by,
        note=note,
    )


def make_alert(
    run: IngestionRun,
    *,
    mode: Mode = Mode.LIVE,
    alert_kind: AlertKind = AlertKind.OFFICIAL,
    dedup_key: str | None = None,
    point_id: uuid.UUID | None = None,
    rule_id: str | None = None,
    threshold_id: uuid.UUID | None = None,
    threshold_version: int | None = None,
    valid_to: datetime | object | None = _UNSET,
) -> WeatherAlert:
    """Build an alert; provenance fields are passed explicitly per kind."""

    resolved_valid_to = NOW + timedelta(hours=6) if valid_to is _UNSET else valid_to
    return WeatherAlert(
        id=uuid.uuid4(),
        provider="internal-rules" if alert_kind is AlertKind.INTERNAL else "gdacs",
        source_record_id=None,
        dedup_key=dedup_key or f"dedup-{uuid.uuid4().hex}",
        alert_kind=alert_kind,
        alert_type="WIND",
        severity="SEVERE",
        urgency="IMMEDIATE",
        certainty="LIKELY",
        headline="High wind warning",
        description="Test fixture",
        area_geojson={"type": "Polygon", "coordinates": []},
        point_id=point_id,
        rule_id=rule_id,
        threshold_id=threshold_id,
        threshold_version=threshold_version,
        rule_facts={} if alert_kind is AlertKind.OFFICIAL else {"metric": "WIND_GUST"},
        valid_from=NOW,
        valid_to=resolved_valid_to,
        status=WarningStatus.ACTIVE,
        fetched_at=NOW,
        raw_json={"provider": "fixture"},
        ingestion_run_id=run.id,
        mode=mode,
    )
