"""Builders shared by the global-overview tests (T1-33).

Small explicit inserts only: the suite exercises the read projection, not the
seed loader, so each test controls its own regions, orders, cases and
contractors.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session
from tests.support.case_reference import next_case_reference

from app.auth.tokens import create_access_token
from app.integrations.warnings.registry import DEFAULT_REGISTRY
from app.models.cases import AcquisitionOpportunity, CaseSpeciesLine, ComplianceReview
from app.models.contractors import Contractor, ContractorRegion
from app.models.enums import (
    ApprovalStatus,
    ComplianceDecision,
    CoverageLevel,
    HazardClass,
    ImpactTier,
    Mode,
    OpportunityStatus,
    RegionLevel,
    WarningStatus,
)
from app.models.reference import MonitoringPoint, Region, TimberSpecies
from app.models.rules import RuleComparator, RuleMetric, RuleThreshold
from app.models.stockpile import SpeciesStockpile, StockpileMovement, StockpileMovementKind
from app.models.system import User
from app.models.weather import AlertKind, IngestionRun, WeatherAlert

API = "/api/v1"
NOW = datetime(2026, 5, 15, 12, 0, tzinfo=UTC)

#: The registered overlay provider (GDACS) from the one adapter registry.
OVERLAY_PROVIDER = DEFAULT_REGISTRY.overlay_ids()[0]

MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"


def make_region(
    session: Session,
    code: str,
    *,
    name: str | None = None,
    active: bool = True,
    mode: Mode = Mode.LIVE,
) -> Region:
    region = Region(
        id=uuid.uuid4(),
        code=code,
        name=name or f"Region {code}",
        level=RegionLevel.REGION,
        geometry=MULTIPOLYGON_WKT,
        timezone="UTC",
        active=active,
        mode=mode,
    )
    session.add(region)
    session.flush()
    return region


def make_user(
    session: Session,
    *,
    roles: list[str],
    region_ids: list[uuid.UUID] | list[str],
    username: str | None = None,
    active: bool = True,
    permissions: list[str] | None = None,
) -> User:
    user = User(
        id=uuid.uuid4(),
        username=username or f"user-{uuid.uuid4().hex[:8]}",
        password_hash="unused-in-this-suite",
        display_name="Test Operator",
        roles=roles,
        region_ids=[str(value) for value in region_ids],
        permissions=permissions if permissions is not None else [],
        active=active,
    )
    session.add(user)
    session.flush()
    return user


def auth_headers(user: User) -> dict[str, str]:
    token, _ = create_access_token(
        user_id=user.id,
        roles=user.roles,
        region_ids=user.region_ids,
    )
    return {"Authorization": f"Bearer {token}"}


def make_species(
    session: Session,
    scientific_name: str,
    *,
    common_names: list[str] | None = None,
    cites_appendix: str | None = None,
) -> TimberSpecies:
    species = TimberSpecies(
        id=uuid.uuid4(),
        scientific_name=scientific_name,
        common_names=common_names or [scientific_name.split()[0]],
        family="Testaceae",
        description="Fictional test species record.",
        uses=["Furniture"],
        cites_appendix=cites_appendix,
        conservation_status="UNKNOWN",
        source_refs=[],
    )
    session.add(species)
    session.flush()
    return species


def make_stockpile(
    session: Session,
    *,
    species: TimberSpecies,
    desired_m3: Decimal | str = Decimal(100),
    mode: Mode = Mode.LIVE,
) -> SpeciesStockpile:
    row = SpeciesStockpile(
        id=uuid.uuid4(),
        mode=mode,
        species_id=species.id,
        desired_m3=Decimal(str(desired_m3)),
    )
    session.add(row)
    session.flush()
    return row


def make_movement(
    session: Session,
    *,
    stockpile: SpeciesStockpile,
    actor_id: uuid.UUID,
    quantity_m3: Decimal | str,
    kind: StockpileMovementKind = StockpileMovementKind.PRODUCTION_USE,
    reason: str = "Test movement",
) -> StockpileMovement:
    movement = StockpileMovement(
        id=uuid.uuid4(),
        mode=stockpile.mode,
        stockpile_id=stockpile.id,
        quantity_m3=Decimal(str(quantity_m3)),
        kind=kind,
        reason=reason,
        actor_id=actor_id,
    )
    session.add(movement)
    session.flush()
    return movement


def make_case(
    session: Session,
    *,
    region: Region,
    status: OpportunityStatus = OpportunityStatus.IN_PROGRESS,
    mode: Mode = Mode.LIVE,
    closed_at: datetime | None = None,
    case_key: str | None = None,
    title: str | None = None,
    acquired_volume_m3: Decimal | str | None = None,
    awarded_contractor_id: uuid.UUID | None = None,
    created_at: datetime | None = None,
) -> AcquisitionOpportunity:
    case = AcquisitionOpportunity(
        id=uuid.uuid4(),
        mode=mode,
        case_key=case_key or f"case-{uuid.uuid4().hex[:12]}",
        title=title or "Test acquisition case",
        region_id=region.id,
        reference=next_case_reference(session, region, mode=mode),
        status=status,
        closed_at=closed_at,
        acquired_volume_m3=(
            None if acquired_volume_m3 is None else Decimal(str(acquired_volume_m3))
        ),
        awarded_contractor_id=awarded_contractor_id,
    )
    if created_at is not None:
        case.created_at = created_at
        case.updated_at = created_at
    session.add(case)
    session.flush()
    return case


def make_line(
    session: Session,
    *,
    case: AcquisitionOpportunity,
    species: TimberSpecies,
    expected_volume_m3: Decimal | str | None = None,
    acquired_volume_m3: Decimal | str | None = None,
) -> CaseSpeciesLine:
    line = CaseSpeciesLine(
        id=uuid.uuid4(),
        mode=case.mode,
        opportunity_id=case.id,
        species_id=species.id,
        expected_volume_m3=(
            None if expected_volume_m3 is None else Decimal(str(expected_volume_m3))
        ),
        acquired_volume_m3=(
            None if acquired_volume_m3 is None else Decimal(str(acquired_volume_m3))
        ),
    )
    session.add(line)
    session.flush()
    return line


def make_review(
    session: Session,
    *,
    case: AcquisitionOpportunity,
    decision: ComplianceDecision = ComplianceDecision.PENDING,
    created_at: datetime | None = None,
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
    session.add(review)
    session.flush()
    return review


def make_contractor(
    session: Session,
    name: str,
    *,
    approval_status: ApprovalStatus = ApprovalStatus.APPROVED,
    mode: Mode = Mode.LIVE,
) -> Contractor:
    contractor = Contractor(
        id=uuid.uuid4(),
        mode=mode,
        name=name,
        country="Testland",
        languages=["en"],
        approval_status=approval_status,
        qualifications=[],
        cooperation_history={},
        fictional=True,
    )
    session.add(contractor)
    session.flush()
    return contractor


def cover_contractor(
    session: Session,
    contractor: Contractor,
    region: Region,
    *,
    level: CoverageLevel = CoverageLevel.PRIMARY,
) -> ContractorRegion:
    coverage = ContractorRegion(
        id=uuid.uuid4(),
        contractor_id=contractor.id,
        region_id=region.id,
        coverage_level=level,
    )
    session.add(coverage)
    session.flush()
    return coverage


def make_ingestion_run(
    session: Session, *, mode: Mode = Mode.LIVE, provider: str = "fixture"
) -> IngestionRun:
    run = IngestionRun(
        id=uuid.uuid4(),
        provider=provider,
        started_at=NOW,
        finished_at=NOW,
        status="SUCCESS",
        records_in=1,
        records_upserted=1,
        mode=mode,
    )
    session.add(run)
    session.flush()
    return run


def make_monitoring_point(
    session: Session, region: Region, *, name: str | None = None
) -> MonitoringPoint:
    point = MonitoringPoint(
        id=uuid.uuid4(),
        region_id=region.id,
        name=name or f"Point-{uuid.uuid4().hex[:6]}",
        lat=0.0,
        lon=0.0,
        timezone="UTC",
        active=True,
    )
    session.add(point)
    session.flush()
    return point


def make_threshold(
    session: Session,
    region: Region,
    *,
    impact_tier: ImpactTier = ImpactTier.ADVISORY,
    hazard_class: HazardClass = HazardClass.WIND,
    mode: Mode | None = None,
    rule_id: str | None = None,
) -> RuleThreshold:
    threshold = RuleThreshold(
        id=uuid.uuid4(),
        mode=mode if mode is not None else region.mode,
        region_id=region.id,
        rule_id=rule_id or f"TEST-{uuid.uuid4().hex[:8]}",
        version=1,
        metric=RuleMetric.WIND_GUST,
        comparator=RuleComparator.GTE,
        threshold_value=90,
        window_hours=1,
        weather_codes=[],
        all_of_rule_ids=[],
        severity="HIGH",
        hazard_class=hazard_class,
        impact_tier=impact_tier,
        enabled=True,
        effective_from=NOW,
    )
    session.add(threshold)
    session.flush()
    return threshold


def make_internal_alert(
    session: Session,
    *,
    region: Region,
    run: IngestionRun,
    point: MonitoringPoint,
    threshold: RuleThreshold,
    status: WarningStatus = WarningStatus.ACTIVE,
    fetched_at: datetime = NOW,
) -> WeatherAlert:
    alert = WeatherAlert(
        id=uuid.uuid4(),
        provider="internal-rules",
        source_record_id=None,
        dedup_key=f"internal:{threshold.rule_id}:{uuid.uuid4().hex}",
        alert_kind=AlertKind.INTERNAL,
        region_id=region.id,
        alert_type="WIND_GUST",
        severity="HIGH",
        urgency="IMMEDIATE",
        certainty="LIKELY",
        headline=f"Rule {threshold.rule_id} matched",
        point_id=point.id,
        rule_id=threshold.rule_id,
        threshold_id=threshold.id,
        threshold_version=threshold.version,
        rule_facts={"metric": "WIND_GUST"},
        valid_from=fetched_at,
        valid_to=fetched_at + timedelta(hours=6),
        status=status,
        fetched_at=fetched_at,
        ingestion_run_id=run.id,
        mode=region.mode,
    )
    session.add(alert)
    session.flush()
    return alert


def make_official_alert(
    session: Session,
    *,
    region: Region | None,
    run: IngestionRun,
    provider: str = "inmet",
    alert_type: str = "Flood",
    status: WarningStatus = WarningStatus.ACTIVE,
    fetched_at: datetime = NOW,
) -> WeatherAlert:
    resolved_mode = region.mode if region is not None else run.mode
    alert = WeatherAlert(
        id=uuid.uuid4(),
        provider=provider,
        source_record_id=f"warn-{uuid.uuid4().hex[:8]}",
        dedup_key=f"official:{uuid.uuid4().hex}",
        alert_kind=AlertKind.OFFICIAL,
        region_id=region.id if region is not None else None,
        alert_type=alert_type,
        severity="SEVERE",
        urgency="IMMEDIATE",
        certainty="LIKELY",
        headline="Fictional official warning",
        valid_from=fetched_at,
        valid_to=fetched_at + timedelta(hours=12),
        status=status,
        fetched_at=fetched_at,
        ingestion_run_id=run.id,
        mode=resolved_mode,
    )
    session.add(alert)
    session.flush()
    return alert


def make_overlay_alert(
    session: Session,
    *,
    region: Region | None,
    run: IngestionRun,
    alert_type: str = "Flood",
    status: WarningStatus = WarningStatus.ACTIVE,
    fetched_at: datetime = NOW,
) -> WeatherAlert:
    return make_official_alert(
        session,
        region=region,
        run=run,
        provider=OVERLAY_PROVIDER,
        alert_type=alert_type,
        status=status,
        fetched_at=fetched_at,
    )


__all__ = [
    "API",
    "NOW",
    "OVERLAY_PROVIDER",
    "auth_headers",
    "cover_contractor",
    "make_case",
    "make_contractor",
    "make_ingestion_run",
    "make_internal_alert",
    "make_line",
    "make_monitoring_point",
    "make_movement",
    "make_official_alert",
    "make_overlay_alert",
    "make_region",
    "make_review",
    "make_species",
    "make_stockpile",
    "make_threshold",
    "make_user",
]
