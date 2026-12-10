"""Shared builders for the T1-09b internal-alert read API suite.

Named ``alerts_support`` (not ``support``) because pytest inserts every test
directory on ``sys.path`` and another suite already has a top-level ``support``
module. The builders create exactly the rows the rule engine writes (T1-09):
``alert_kind = INTERNAL`` with full rule provenance, and an official row for the
exclusion tests.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from geoalchemy2.elements import WKTElement
from sqlalchemy.orm import Session
from tests.support.case_reference import next_case_reference

from app.models.cases import (
    AcquisitionOpportunity,
    ComplianceReview,
    OpportunityAlert,
)
from app.models.enums import (
    AlertRelationship,
    IngestionStatus,
    Mode,
    OpportunityStatus,
    PresenceStatus,
    RegionLevel,
    WarningStatus,
)
from app.models.reference import (
    MonitoringPoint,
    Region,
    SpeciesDistribution,
    TimberSpecies,
)
from app.models.rules import RuleComparator, RuleMetric, RuleThreshold
from app.models.stockpile import SpeciesStockpile
from app.models.weather import AlertKind, IngestionRun, WeatherAlert, WeatherForecast

API = "/api/v1"
PASSWORD = "alerts-test-password"

#: Fixed reference instant: the suite never depends on the wall clock.
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class _Unset:
    """Type marker for the ``region_id`` sentinel (distinct from explicit ``None``)."""

    __slots__ = ()


_UNSET = _Unset()


def box_wkt(lon: float, lat: float, half: float = 2.0) -> str:
    ring = [
        (lon - half, lat - half),
        (lon + half, lat - half),
        (lon + half, lat + half),
        (lon - half, lat + half),
        (lon - half, lat - half),
    ]
    points = ", ".join(f"{x} {y}" for x, y in ring)
    return f"MULTIPOLYGON ((({points})))"


def make_region(
    db: Session,
    *,
    code: str,
    mode: Mode,
    name: str | None = None,
    lon: float = -60.0,
    lat: float = -3.0,
) -> Region:
    region = Region(
        code=code,
        name=name or f"{code} {mode.value.lower()} region",
        level=RegionLevel.REGION,
        geometry=WKTElement(box_wkt(lon, lat), srid=4326),
        timezone="UTC",
        active=True,
        mode=mode,
    )
    db.add(region)
    db.flush()
    return region


def make_point(db: Session, region: Region, name: str) -> MonitoringPoint:
    point = MonitoringPoint(
        region_id=region.id,
        name=name,
        lat=-3.10,
        lon=-60.02,
        timezone="UTC",
        active=True,
    )
    db.add(point)
    db.flush()
    return point


def make_run(db: Session, *, mode: Mode, provider: str = "internal-rules") -> IngestionRun:
    run = IngestionRun(
        provider=provider,
        started_at=NOW,
        finished_at=NOW,
        status=IngestionStatus.SUCCESS,
        records_in=1,
        records_upserted=0,
        mode=mode,
    )
    db.add(run)
    db.flush()
    return run


def make_threshold(
    db: Session,
    region: Region,
    *,
    mode: Mode,
    rule_id: str = "SAM-GUST-01",
    version: int = 1,
    metric: RuleMetric = RuleMetric.WIND_GUST,
    threshold_value: float = 80,
    severity: str = "HIGH",
    hazard_class: str | None = None,
    impact_tier: str | None = None,
    enabled: bool = True,
) -> RuleThreshold:
    classification: dict[str, Any] = {}
    if hazard_class is not None:
        classification["hazard_class"] = hazard_class
    if impact_tier is not None:
        classification["impact_tier"] = impact_tier
    threshold = RuleThreshold(
        region_id=region.id,
        rule_id=rule_id,
        version=version,
        metric=metric,
        comparator=RuleComparator.GTE,
        threshold_value=threshold_value,
        window_hours=None,
        weather_codes=[],
        all_of_rule_ids=[],
        severity=severity,
        enabled=enabled,
        effective_from=NOW,
        mode=mode,
        **classification,
    )
    db.add(threshold)
    db.flush()
    return threshold


def add_internal_alert(
    db: Session,
    *,
    region: Region,
    point: MonitoringPoint,
    run: IngestionRun,
    threshold: RuleThreshold,
    valid_from: datetime,
    valid_to: datetime | None = None,
    status: WarningStatus = WarningStatus.ACTIVE,
    region_id: uuid.UUID | _Unset | None = _UNSET,
    rule_id: str | None = None,
    alert_type: str = "WIND",
    severity: str | None = "HIGH",
    urgency: str | None = None,
    certainty: str | None = None,
    headline: str | None = None,
    description: str | None = "Fixed template internal alert.",
    rule_facts: dict | None = None,
    fetched_at: datetime | None = None,
    source_record_id: str | None = None,
    threshold_id: uuid.UUID | None = None,
) -> WeatherAlert:
    """Insert one internal alert with complete rule provenance.

    ``region_id`` defaults to the point's region; pass ``None`` explicitly to
    model a row whose denormalised region column is null. ``valid_to=None``
    models expiry ``UNKNOWN`` (C-09). ``threshold_id`` overrides the cited row
    so a test can model an unloadable threshold reference.
    """

    resolved_region_id = region.id if region_id is _UNSET else region_id
    resolved_rule_id = rule_id or threshold.rule_id
    alert = WeatherAlert(
        id=uuid.uuid4(),
        provider="internal-rules",
        source_record_id=source_record_id,
        dedup_key=uuid.uuid4().hex,
        alert_kind=AlertKind.INTERNAL,
        region_id=resolved_region_id,
        alert_type=alert_type,
        severity=severity,
        urgency=urgency,
        certainty=certainty,
        headline=headline or f"Internal alert: {resolved_rule_id}",
        description=description,
        area_geojson=None,
        point_id=point.id,
        rule_id=resolved_rule_id,
        threshold_id=threshold_id or threshold.id,
        threshold_version=threshold.version,
        rule_facts=rule_facts if rule_facts is not None else {"metric": "WIND_GUST"},
        valid_from=valid_from,
        valid_to=valid_to,
        status=status,
        fetched_at=fetched_at or valid_from,
        ingestion_run_id=run.id,
        mode=region.mode,
    )
    db.add(alert)
    db.flush()
    return alert


def add_official_alert(
    db: Session,
    *,
    region: Region,
    run: IngestionRun,
    valid_from: datetime,
    valid_to: datetime | None = None,
    status: WarningStatus = WarningStatus.ACTIVE,
    provider: str = "inmet",
    alert_type: str = "WIND",
    severity: str | None = "HIGH",
    headline: str | None = None,
    area_geojson: dict | None = None,
    source_record_id: str | None = None,
    fetched_at: datetime | None = None,
) -> WeatherAlert:
    """Insert one official warning (no rule provenance — schema CHECK)."""

    resolved_source_id = source_record_id or f"OFFICIAL-{uuid.uuid4().hex[:12]}"
    alert = WeatherAlert(
        id=uuid.uuid4(),
        provider=provider,
        source_record_id=resolved_source_id,
        dedup_key=f"{provider}:{resolved_source_id}",
        alert_kind=AlertKind.OFFICIAL,
        region_id=region.id,
        alert_type=alert_type,
        severity=severity,
        urgency=None,
        certainty=None,
        headline=headline or "Official warning (must not appear in the internal-alert list)",
        description=None,
        area_geojson=area_geojson,
        point_id=None,
        rule_id=None,
        threshold_id=None,
        threshold_version=None,
        rule_facts={},
        valid_from=valid_from,
        valid_to=valid_to,
        status=status,
        fetched_at=fetched_at or valid_from,
        ingestion_run_id=run.id,
        mode=region.mode,
    )
    db.add(alert)
    db.flush()
    return alert


def make_species(
    db: Session,
    *,
    scientific_name: str,
    common_names: list[str] | None = None,
    cites_appendix: str | None = None,
    region: Region | None = None,
    presence: PresenceStatus = PresenceStatus.NATIVE,
    susceptibility: dict | None = None,
) -> TimberSpecies:
    """Create a species and, when ``region`` is given, one distribution row."""

    species = TimberSpecies(
        scientific_name=scientific_name,
        common_names=common_names or [scientific_name.split()[0]],
        cites_appendix=cites_appendix,
        uses=[],
        source_refs=[],
    )
    db.add(species)
    db.flush()
    if region is not None:
        add_distribution(
            db,
            region=region,
            species=species,
            presence=presence,
            susceptibility=susceptibility,
        )
    return species


def add_distribution(
    db: Session,
    *,
    region: Region,
    species: TimberSpecies,
    presence: PresenceStatus = PresenceStatus.NATIVE,
    susceptibility: dict | None = None,
) -> SpeciesDistribution:
    distribution = SpeciesDistribution(
        species_id=species.id,
        region_id=region.id,
        presence_status=presence,
        provenance={"source": "test fixture", "resolution": "region"},
        habitat=None,
        hazard_susceptibility=susceptibility or {},
        salvage_suitability=None,
    )
    db.add(distribution)
    db.flush()
    return distribution


def add_stockpile(
    db: Session,
    *,
    species: TimberSpecies,
    mode: Mode = Mode.LIVE,
    desired_m3: float = 100,
) -> SpeciesStockpile:
    """One global stock target; relevance needs ``to_acquire_m3 > 0``."""

    row = SpeciesStockpile(
        id=uuid.uuid4(),
        mode=mode,
        species_id=species.id,
        desired_m3=desired_m3,
    )
    db.add(row)
    db.flush()
    return row


def add_case(
    db: Session,
    *,
    region: Region,
    mode: Mode | None = None,
    status: OpportunityStatus = OpportunityStatus.OPEN,
    priority_score: float = 50.0,
    title: str = "Test case",
    acquired_volume_m3: float | None = None,
    owner_id: uuid.UUID | None = None,
) -> AcquisitionOpportunity:
    case = AcquisitionOpportunity(
        case_key=f"TST-{uuid.uuid4().hex[:10].upper()}",
        title=title,
        region_id=region.id,
        reference=next_case_reference(db, region, mode=mode or region.mode),
        status=status,
        priority_score=priority_score,
        acquired_volume_m3=acquired_volume_m3,
        owner_id=owner_id,
        mode=mode or region.mode,
    )
    db.add(case)
    db.flush()
    return case


def add_review(
    db: Session,
    *,
    case: AcquisitionOpportunity,
    decision: str = "PENDING",
    created_at=None,
) -> ComplianceReview:
    review = ComplianceReview(
        id=uuid.uuid4(),
        mode=case.mode,
        opportunity_id=case.id,
        checklist_version="v1",
        items=[],
        decision=decision,
    )
    if created_at is not None:
        review.created_at = created_at
    db.add(review)
    db.flush()
    return review


def add_opportunity_alert(
    db: Session,
    *,
    case: AcquisitionOpportunity,
    alert: WeatherAlert,
    relationship: AlertRelationship = AlertRelationship.TRIGGER,
) -> OpportunityAlert:
    link = OpportunityAlert(
        opportunity_id=case.id,
        alert_id=alert.id,
        relationship=relationship,
    )
    db.add(link)
    db.flush()
    return link


def add_forecast(
    db: Session,
    *,
    point: MonitoringPoint,
    run: IngestionRun,
    mode: Mode,
    valid_from: datetime,
    valid_to: datetime | None = None,
    provider: str = "open-meteo",
    fetched_at: datetime | None = None,
    wind_gust_kmh: float | None = 96.5,
    wind_speed_kmh: float | None = 40.0,
    precipitation_mm: float | None = 3.0,
    temperature_c: float | None = 28.5,
    weather_code: int | None = 61,
) -> WeatherForecast:
    forecast = WeatherForecast(
        point_id=point.id,
        provider=provider,
        fetched_at=fetched_at or valid_from,
        valid_from=valid_from,
        valid_to=valid_to or valid_from + timedelta(hours=1),
        wind_gust_kmh=wind_gust_kmh,
        wind_speed_kmh=wind_speed_kmh,
        precipitation_mm=precipitation_mm,
        temperature_c=temperature_c,
        weather_code=weather_code,
        ingestion_run_id=run.id,
        mode=mode,
    )
    db.add(forecast)
    db.flush()
    return forecast


@dataclass(frozen=True, slots=True)
class AlertDataset:
    """The minimum LIVE/REPLAY/other-region reference data for this suite."""

    live_region: Region
    live_point: MonitoringPoint
    live_run: IngestionRun
    live_threshold: RuleThreshold
    other_live_region: Region
    other_live_point: MonitoringPoint
    other_live_run: IngestionRun
    other_live_threshold: RuleThreshold
    replay_region: Region
    replay_point: MonitoringPoint
    replay_run: IngestionRun
    replay_threshold: RuleThreshold


__all__ = [
    "API",
    "NOW",
    "PASSWORD",
    "AlertDataset",
    "add_case",
    "add_distribution",
    "add_forecast",
    "add_internal_alert",
    "add_official_alert",
    "add_opportunity_alert",
    "add_review",
    "add_stockpile",
    "box_wkt",
    "make_point",
    "make_region",
    "make_run",
    "make_species",
    "make_threshold",
]
