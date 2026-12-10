"""Builders shared by the v0.3 acceptance tests (AC-24…AC-28, AC-30…AC-32).

Explicit, small inserts only: the acceptance layer drives the public API and
pins the AC wording, so each test controls its own regions, knowledge-base
rows, stockpile rows, alerts and cases. Nothing here calls an internal
derivation to produce an expected value — the assertions come from the spec.

There is no demand/order builder: the stockpile is the only procurement ledger
(D-89), and ``make_stockpile`` / ``make_movement`` replace it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.support.case_reference import next_case_reference

from app.auth.permissions import CASE_OPEN
from app.auth.tokens import create_access_token
from app.integrations.warnings.registry import DEFAULT_REGISTRY
from app.models.cases import (
    AcquisitionOpportunity,
    CaseSpeciesLine,
    Communication,
    ComplianceReview,
)
from app.models.contractors import Contractor, ContractorRegion
from app.models.enums import (
    ApprovalStatus,
    CommunicationChannel,
    CommunicationDirection,
    ComplianceDecision,
    CoverageLevel,
    HazardClass,
    ImpactTier,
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
from app.models.stockpile import SpeciesStockpile, StockpileMovement, StockpileMovementKind
from app.models.system import AuditLog, User
from app.models.weather import AlertKind, IngestionRun, WeatherAlert
from app.workflow import checklist

API = "/api/v1"

#: The v1 core checklist codes, all ``VALID``: a passing C-05 review group.
PASSING_REVIEW_ITEMS: list[dict[str, Any]] = [
    {"item": code, "status": "VALID", "note": "Fictional evidence reviewed"}
    for code in checklist.CORE_ITEMS
]

#: The scenario instant every fixture is anchored to. It is deliberately far
#: from the wall clock so a wall-clock leak is visible, and it is passed as an
#: explicit ``as_of`` to LIVE workspace reads (D-66).
NOW = datetime(2026, 5, 15, 12, 0, tzinfo=UTC)
AS_OF = NOW.isoformat()

MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"

#: The registered overlay provider (GDACS) from the one adapter registry.
OVERLAY_PROVIDER = DEFAULT_REGISTRY.overlay_ids()[0]


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------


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


def make_distribution(
    session: Session,
    species: TimberSpecies,
    region: Region,
    *,
    presence: PresenceStatus = PresenceStatus.NATIVE,
    susceptibility: dict[str, str] | None = None,
) -> SpeciesDistribution:
    """A curated presence row; an empty profile means every key is UNKNOWN."""

    distribution = SpeciesDistribution(
        id=uuid.uuid4(),
        species_id=species.id,
        region_id=region.id,
        presence_status=presence,
        provenance={"source": "fictional test fixture"},
        habitat="Fictional broad-resolution habitat.",
        hazard_susceptibility=dict(susceptibility or {}),
    )
    session.add(distribution)
    session.flush()
    return distribution


def make_stockpile(
    session: Session,
    species: TimberSpecies,
    *,
    desired_m3: float | str = 0,
    mode: Mode = Mode.LIVE,
) -> SpeciesStockpile:
    """One global row per ``(mode, species)``; only ``desired_m3`` is stored."""

    stockpile = SpeciesStockpile(
        id=uuid.uuid4(),
        mode=mode,
        species_id=species.id,
        desired_m3=desired_m3,
    )
    session.add(stockpile)
    session.flush()
    return stockpile


def make_movement(
    session: Session,
    stockpile: SpeciesStockpile,
    *,
    actor: User,
    quantity_m3: float | str = -1,
    kind: StockpileMovementKind = StockpileMovementKind.PRODUCTION_USE,
    reason: str = "Fictional production use",
    note: str | None = None,
    reversal_of_id: uuid.UUID | None = None,
    created_at: datetime = NOW,
) -> StockpileMovement:
    """One append-only movement; signed, mode-scoped and never edited."""

    movement = StockpileMovement(
        id=uuid.uuid4(),
        mode=stockpile.mode,
        stockpile_id=stockpile.id,
        quantity_m3=quantity_m3,
        kind=kind,
        reason=reason,
        note=note,
        reversal_of_id=reversal_of_id,
        actor_id=actor.id,
        created_at=created_at,
    )
    session.add(movement)
    session.flush()
    return movement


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


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


def make_user(
    session: Session,
    *,
    roles: list[str],
    region_ids: list[uuid.UUID] | list[str],
    username: str | None = None,
    active: bool = True,
    permissions: list[str] | None = None,
) -> User:
    """A test operator; ``CASE_OPEN`` is granted unless the test says otherwise."""

    user = User(
        id=uuid.uuid4(),
        username=username or f"user-{uuid.uuid4().hex[:8]}",
        password_hash="unused-in-this-suite",
        display_name="Test Operator",
        roles=roles,
        region_ids=[str(value) for value in region_ids],
        permissions=[CASE_OPEN] if permissions is None else list(permissions),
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


# ---------------------------------------------------------------------------
# Alerts
# ---------------------------------------------------------------------------


def make_ingestion_run(
    session: Session,
    *,
    mode: Mode = Mode.LIVE,
    provider: str = "fixture",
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
    session: Session,
    region: Region,
    *,
    name: str | None = None,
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
    metric: RuleMetric = RuleMetric.WIND_GUST,
) -> RuleThreshold:
    threshold = RuleThreshold(
        id=uuid.uuid4(),
        mode=mode if mode is not None else region.mode,
        region_id=region.id,
        rule_id=rule_id or f"TEST-{uuid.uuid4().hex[:8]}",
        version=1,
        metric=metric,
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
    rule_facts: dict[str, Any] | None = None,
    alert_type: str = "WIND_GUST",
) -> WeatherAlert:
    alert = WeatherAlert(
        id=uuid.uuid4(),
        provider="internal-rules",
        source_record_id=None,
        dedup_key=f"internal:{threshold.rule_id}:{uuid.uuid4().hex}",
        alert_kind=AlertKind.INTERNAL,
        region_id=region.id,
        alert_type=alert_type,
        severity="HIGH",
        urgency="IMMEDIATE",
        certainty="LIKELY",
        headline=f"Rule {threshold.rule_id} matched",
        point_id=point.id,
        rule_id=threshold.rule_id,
        threshold_id=threshold.id,
        threshold_version=threshold.version,
        rule_facts=({"metric": threshold.metric.value} if rule_facts is None else rule_facts),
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
    headline: str = "Fictional official warning",
    status: WarningStatus = WarningStatus.ACTIVE,
    fetched_at: datetime = NOW,
    valid_to: datetime | None = None,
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
        headline=headline,
        description="Fictional warning fixture",
        valid_from=fetched_at,
        valid_to=valid_to if valid_to is not None else fetched_at + timedelta(hours=12),
        status=status,
        fetched_at=fetched_at,
        raw_json={"provider": "fixture"},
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


# ---------------------------------------------------------------------------
# Cases
# ---------------------------------------------------------------------------


def make_case(
    session: Session,
    *,
    region: Region,
    status: OpportunityStatus = OpportunityStatus.OPEN,
    mode: Mode | None = None,
    case_key: str | None = None,
    title: str = "Fictional acquisition case",
    point_id: uuid.UUID | None = None,
    owner_id: uuid.UUID | None = None,
    acquired_volume_m3: float | None = None,
    effort_hours: float | None = None,
    closed_at: datetime | None = None,
    closure_reason: str | None = None,
    confirmation_reference: str | None = None,
    confirmed_at: date | None = None,
    awarded_contractor_id: uuid.UUID | None = None,
    created_at: datetime = NOW,
    priority_score: float = 0.0,
    version: int = 1,
) -> AcquisitionOpportunity:
    """A case fixture at one of the five states (D-91).

    ``point_id`` is the D-95 representative point; ``NULL`` is an explicit
    location ``UNKNOWN``. ``confirmation_reference``/``confirmed_at`` are the
    D-98 transport confirmation, required only by ``IN_PROGRESS →
    IN_TRANSPORT`` and never invented.
    """

    case = AcquisitionOpportunity(
        id=uuid.uuid4(),
        mode=mode if mode is not None else region.mode,
        case_key=case_key or f"case-{uuid.uuid4().hex[:12]}",
        dedup_key=f"dedup-{uuid.uuid4().hex}",
        title=title,
        region_id=region.id,
        point_id=point_id,
        reference=next_case_reference(
            session, region, mode=mode if mode is not None else region.mode
        ),
        status=status,
        owner_id=owner_id,
        priority_score=priority_score,
        priority_components={},
        confidence=0.0,
        acquired_volume_m3=acquired_volume_m3,
        effort_hours=effort_hours,
        closed_at=closed_at,
        closure_reason=closure_reason,
        confirmation_reference=confirmation_reference,
        confirmed_at=confirmed_at,
        awarded_contractor_id=awarded_contractor_id,
        version=version,
        created_at=created_at,
        updated_at=created_at,
    )
    session.add(case)
    session.flush()
    return case


def make_line(
    session: Session,
    case: AcquisitionOpportunity,
    *,
    species: TimberSpecies,
    expected_volume_m3: float | None = None,
    acquired_volume_m3: float | None = None,
    created_at: datetime = NOW,
    line_id: uuid.UUID | None = None,
) -> CaseSpeciesLine:
    line = CaseSpeciesLine(
        id=line_id or uuid.uuid4(),
        opportunity_id=case.id,
        species_id=species.id,
        expected_volume_m3=expected_volume_m3,
        acquired_volume_m3=acquired_volume_m3,
        unit="m³",
        mode=case.mode,
        created_at=created_at,
    )
    session.add(line)
    session.flush()
    return line


def make_communication(
    session: Session,
    case: AcquisitionOpportunity,
    *,
    created_by: User,
    summary: str = "Fictional contractor outreach call",
    occurred_at: datetime = NOW,
    contractor_id: uuid.UUID | None = None,
) -> Communication:
    """One logged contractor contact: the ``OPEN → IN_PROGRESS`` evidence."""

    communication = Communication(
        id=uuid.uuid4(),
        mode=case.mode,
        opportunity_id=case.id,
        contractor_id=contractor_id,
        channel=CommunicationChannel.PHONE,
        direction=CommunicationDirection.OUTBOUND,
        occurred_at=occurred_at,
        summary=summary,
        created_by=created_by.id,
        created_at=occurred_at,
    )
    session.add(communication)
    session.flush()
    return communication


def make_review(
    session: Session,
    case: AcquisitionOpportunity,
    *,
    items: list[dict[str, Any]] | None = None,
    reviewer: User | None = None,
    decision: ComplianceDecision | None = None,
    created_at: datetime = NOW,
    checklist_version: str = "v1",
) -> ComplianceReview:
    """A v1 compliance review group; the default items are all core-VALID.

    The decision defaults to the server's derivation from the items, so a
    fixture with the three core codes ``VALID`` is ``PASSED`` without the test
    spelling it out. The ``IN_PROGRESS → IN_TRANSPORT`` gate reads the latest
    group, so this is the C-05 evidence the transport edge needs.
    """

    stored_items = items if items is not None else PASSING_REVIEW_ITEMS
    review = ComplianceReview(
        id=uuid.uuid4(),
        opportunity_id=case.id,
        checklist_version=checklist_version,
        items=stored_items,
        decision=(
            decision if decision is not None else checklist.evaluate_items(stored_items).decision
        ),
        reviewer_id=reviewer.id if reviewer is not None else None,
        created_at=created_at,
        mode=case.mode,
    )
    session.add(review)
    session.flush()
    return review


def set_case_status(
    session: Session,
    case: AcquisitionOpportunity,
    status: OpportunityStatus,
    *,
    closed_at: datetime | None = None,
) -> None:
    """Fixture shortcut to reach a workflow state without replaying evidence."""

    case.status = status
    if closed_at is not None:
        case.closed_at = closed_at
    session.add(case)
    session.flush()


def reload_case(session: Session, case_id: uuid.UUID) -> AcquisitionOpportunity:
    session.expire_all()
    case = session.get(AcquisitionOpportunity, case_id)
    assert case is not None
    return case


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def audit_rows(session: Session, *, entity_type: str, entity_id: uuid.UUID) -> list[AuditLog]:
    session.expire_all()
    return list(
        session.scalars(
            select(AuditLog)
            .where(
                AuditLog.entity_type == entity_type,
                AuditLog.entity_id == entity_id,
            )
            .order_by(AuditLog.created_at, AuditLog.id)
        )
    )


def transition(
    client,
    case: AcquisitionOpportunity,
    user: User,
    to: OpportunityStatus | str,
    *,
    version: int | None = None,
    **body: Any,
):
    payload: dict[str, Any] = {
        "to": to.value if isinstance(to, OpportunityStatus) else to,
        "version": case.version if version is None else version,
    }
    payload.update(body)
    return client.post(
        f"{API}/cases/{case.id}/transition",
        json=payload,
        headers=auth_headers(user),
    )


__all__ = [
    "API",
    "AS_OF",
    "NOW",
    "OVERLAY_PROVIDER",
    "audit_rows",
    "auth_headers",
    "cover_contractor",
    "make_case",
    "make_communication",
    "make_contractor",
    "make_distribution",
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
    "reload_case",
    "set_case_status",
    "transition",
]
