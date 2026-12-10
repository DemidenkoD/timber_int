"""Builders shared by the T1-13 correlation and case tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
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
    OpportunityAlert,
)
from app.models.enums import (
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
from app.models.system import AuditLog, User
from app.models.weather import AlertKind, IngestionRun, WeatherAlert

API = "/api/v1"

#: The registered overlay provider from the adapter registry — the same single
#: definition the correlation service filters on (ADR-0018 §6.1).
OVERLAY_PROVIDER = DEFAULT_REGISTRY.overlay_ids()[0]

MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def make_region(
    session: Session, code: str, *, mode: Mode = Mode.LIVE, name: str | None = None
) -> Region:
    region = Region(
        id=uuid.uuid4(),
        code=code,
        name=name or f"Region {code}",
        level=RegionLevel.REGION,
        geometry=MULTIPOLYGON_WKT,
        timezone="UTC",
        active=True,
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
    permissions: list[str] | None = None,
) -> User:
    """A test operator; ``CASE_OPEN`` is granted by default (D-65 demo path)."""

    user = User(
        id=uuid.uuid4(),
        username=username or f"user-{uuid.uuid4().hex[:8]}",
        password_hash="unused-in-this-suite",
        display_name="Test Operator",
        roles=roles,
        region_ids=[str(value) for value in region_ids],
        permissions=[CASE_OPEN] if permissions is None else list(permissions),
        active=True,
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


def make_species(session: Session, scientific_name: str) -> TimberSpecies:
    species = TimberSpecies(
        id=uuid.uuid4(),
        scientific_name=scientific_name,
        common_names=[scientific_name.split()[0]],
        uses=["furniture"],
        source_refs=[],
    )
    session.add(species)
    session.flush()
    return species


def make_distribution(
    session: Session,
    species: TimberSpecies,
    region: Region,
    presence: PresenceStatus = PresenceStatus.NATIVE,
) -> SpeciesDistribution:
    distribution = SpeciesDistribution(
        id=uuid.uuid4(),
        species_id=species.id,
        region_id=region.id,
        presence_status=presence,
        provenance={"source": "fictional test fixture"},
    )
    session.add(distribution)
    session.flush()
    return distribution


def make_stockpile(
    session: Session,
    *,
    species: TimberSpecies,
    mode: Mode = Mode.LIVE,
    desired_m3: float = 1200,
) -> SpeciesStockpile:
    """One global stock target for a species (D-89); relevance needs a gap > 0."""

    existing = session.scalar(
        select(SpeciesStockpile).where(
            SpeciesStockpile.mode == mode,
            SpeciesStockpile.species_id == species.id,
        )
    )
    if existing is not None:
        return existing
    row = SpeciesStockpile(
        id=uuid.uuid4(),
        mode=mode,
        species_id=species.id,
        desired_m3=desired_m3,
    )
    session.add(row)
    session.flush()
    return row


def make_run(session: Session, *, mode: Mode = Mode.LIVE) -> IngestionRun:
    run = IngestionRun(
        id=uuid.uuid4(),
        provider="fixture",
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


def make_official_alert(
    session: Session,
    *,
    region: Region | None,
    run: IngestionRun,
    provider: str = "fixture-warnings",
    alert_type: str = "WIND",
    headline: str = "Severe wind warning",
    severity: str = "SEVERE",
    urgency: str = "IMMEDIATE",
    fetched_at: datetime = NOW,
    valid_from: datetime = NOW,
    valid_to: datetime | None = NOW + timedelta(hours=12),
    status: WarningStatus = WarningStatus.ACTIVE,
) -> WeatherAlert:
    """Official warning fixture.

    ``region=None`` stores an unassigned alert (``region_id IS NULL``), as the
    overlay ingestion does for events outside every operational region; the mode
    then comes from the ingestion run.
    """

    resolved_mode = region.mode if region is not None else run.mode
    alert = WeatherAlert(
        id=uuid.uuid4(),
        provider=provider,
        source_record_id=f"warn-{uuid.uuid4().hex[:8]}",
        dedup_key=f"fixture:{uuid.uuid4().hex}",
        alert_kind=AlertKind.OFFICIAL,
        region_id=region.id if region is not None else None,
        alert_type=alert_type,
        severity=severity,
        urgency=urgency,
        certainty="LIKELY",
        headline=headline,
        description="Fictional warning fixture",
        valid_from=valid_from,
        valid_to=valid_to,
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
    alert_type: str = "EARTHQUAKE",
    headline: str = "Earthquake M 6.1 offshore",
    severity: str = "SEVERE",
    urgency: str = "IMMEDIATE",
    fetched_at: datetime = NOW,
    valid_from: datetime = NOW,
    valid_to: datetime | None = NOW + timedelta(hours=24),
    status: WarningStatus = WarningStatus.ACTIVE,
) -> WeatherAlert:
    """A registered overlay-provider event (``gdacs``) for the T1-27b tests."""

    return make_official_alert(
        session,
        region=region,
        run=run,
        provider=OVERLAY_PROVIDER,
        alert_type=alert_type,
        headline=headline,
        severity=severity,
        urgency=urgency,
        fetched_at=fetched_at,
        valid_from=valid_from,
        valid_to=valid_to,
        status=status,
    )


def make_internal_context(
    session: Session,
    region: Region,
    *,
    rule_id: str = "SEA-GUST-01",
    mode: Mode | None = None,
) -> tuple[MonitoringPoint, RuleThreshold]:
    resolved_mode = mode if mode is not None else region.mode
    point = MonitoringPoint(
        id=uuid.uuid4(),
        region_id=region.id,
        name=f"Point-{uuid.uuid4().hex[:6]}",
        lat=-0.03,
        lon=109.33,
        timezone="UTC",
        active=True,
    )
    session.add(point)
    session.flush()
    threshold = RuleThreshold(
        id=uuid.uuid4(),
        mode=resolved_mode,
        region_id=region.id,
        rule_id=rule_id,
        version=1,
        metric=RuleMetric.WIND_GUST,
        comparator=RuleComparator.GTE,
        threshold_value=90,
        window_hours=1,
        weather_codes=[],
        all_of_rule_ids=[],
        severity="HIGH",
        enabled=True,
        effective_from=NOW,
    )
    session.add(threshold)
    session.flush()
    return point, threshold


def make_internal_alert(
    session: Session,
    *,
    region: Region,
    run: IngestionRun,
    point: MonitoringPoint,
    threshold: RuleThreshold,
    rule_id: str = "SEA-GUST-01",
    alert_type: str = "WIND_GUST",
    headline: str = "Rule SEA-GUST-01 matched",
    severity: str = "HIGH",
    fetched_at: datetime = NOW,
) -> WeatherAlert:
    alert = WeatherAlert(
        id=uuid.uuid4(),
        provider="internal-rules",
        source_record_id=None,
        dedup_key=f"internal:{rule_id}:{uuid.uuid4().hex}",
        alert_kind=AlertKind.INTERNAL,
        region_id=region.id,
        alert_type=alert_type,
        severity=severity,
        urgency="IMMEDIATE",
        certainty="LIKELY",
        headline=headline,
        description="Fictional internal alert fixture",
        point_id=point.id,
        rule_id=rule_id,
        threshold_id=threshold.id,
        threshold_version=threshold.version,
        rule_facts={"metric": "WIND_GUST"},
        valid_from=fetched_at,
        valid_to=fetched_at + timedelta(hours=6),
        status=WarningStatus.ACTIVE,
        fetched_at=fetched_at,
        raw_json={"provider": "fixture"},
        ingestion_run_id=run.id,
        mode=region.mode,
    )
    session.add(alert)
    session.flush()
    return alert


def make_case(
    session: Session,
    *,
    region: Region,
    dedup_key: str,
    case_key: str,
    status: OpportunityStatus = OpportunityStatus.OPEN,
    mode: Mode | None = None,
    title: str | None = None,
) -> AcquisitionOpportunity:
    resolved_mode = mode if mode is not None else region.mode
    case = AcquisitionOpportunity(
        id=uuid.uuid4(),
        mode=resolved_mode,
        case_key=case_key,
        dedup_key=dedup_key,
        title=title or "Existing case",
        region_id=region.id,
        reference=next_case_reference(session, region, mode=resolved_mode),
        status=status,
        priority_score=0,
        priority_components={},
        confidence=0,
        version=1,
        created_at=NOW,
        updated_at=NOW,
    )
    session.add(case)
    session.flush()
    return case


def make_case_line(
    session: Session,
    case: AcquisitionOpportunity,
    *,
    species: TimberSpecies,
    expected_volume_m3: float | None = None,
    acquired_volume_m3: float | None = None,
    created_at: datetime = NOW,
    line_id: uuid.UUID | None = None,
) -> CaseSpeciesLine:
    """Insert one ``case_species_lines`` row (D-63) without the API."""

    line = CaseSpeciesLine(
        id=line_id or uuid.uuid4(),
        opportunity_id=case.id,
        species_id=species.id,
        expected_volume_m3=expected_volume_m3,
        acquired_volume_m3=acquired_volume_m3,
        mode=case.mode,
        created_at=created_at,
    )
    session.add(line)
    session.flush()
    return line


def cases_for(session: Session, region: Region, *, mode: Mode = Mode.LIVE):
    return list(
        session.scalars(
            select(AcquisitionOpportunity).where(
                AcquisitionOpportunity.region_id == region.id,
                AcquisitionOpportunity.mode == mode,
            )
        )
    )


def alert_links(session: Session, case_id: uuid.UUID) -> dict[uuid.UUID, str]:
    return {
        row.alert_id: row.relationship.value
        for row in session.scalars(
            select(OpportunityAlert).where(OpportunityAlert.opportunity_id == case_id)
        )
    }


def audit_rows(session: Session, case_id: uuid.UUID) -> list[AuditLog]:
    return list(
        session.scalars(
            select(AuditLog)
            .where(AuditLog.entity_type == "case", AuditLog.entity_id == case_id)
            .order_by(AuditLog.created_at, AuditLog.id)
        )
    )


def opportunity_row(**overrides: Any) -> dict[str, Any]:
    """Minimal raw-SQL payload for constraint tests (unique per call)."""

    token = uuid.uuid4().hex
    payload: dict[str, Any] = {
        "case_key": f"CASE-{token}",
        "title": "Constraint test case",
        "status": "OPEN",
        "priority_score": 0,
        "priority_components": "{}",
        "confidence": 0,
        "version": 1,
        "mode": "LIVE",
    }
    payload.update(overrides)
    return payload
