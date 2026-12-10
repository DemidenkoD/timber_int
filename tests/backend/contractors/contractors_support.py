"""Builders shared by the contractor CRM tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.support.case_reference import next_case_reference

from app.auth.tokens import create_access_token
from app.models.cases import AcquisitionOpportunity, OpportunityAlert
from app.models.contractors import Contractor, ContractorCapability, ContractorRegion
from app.models.enums import (
    AlertRelationship,
    ApprovalStatus,
    CoverageLevel,
    IngestionStatus,
    Mode,
    OpportunityStatus,
    RegionLevel,
    WarningStatus,
)
from app.models.reference import Region
from app.models.system import AuditLog, User
from app.models.weather import AlertKind, IngestionRun, WeatherAlert

API = "/api/v1"

MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"


def make_region(session: Session, code: str, *, mode: Mode = Mode.LIVE) -> Region:
    region = Region(
        id=uuid.uuid4(),
        code=code,
        name=f"Region {code}",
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
    active: bool = True,
) -> User:
    user = User(
        id=uuid.uuid4(),
        username=username or f"user-{uuid.uuid4().hex[:8]}",
        password_hash="unused-in-this-suite",
        display_name="Test Operator",
        roles=roles,
        region_ids=[str(value) for value in region_ids],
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


def make_contractor(
    session: Session,
    *,
    name: str,
    status: ApprovalStatus = ApprovalStatus.APPROVED,
    coverage: list[tuple[Region, CoverageLevel]],
    capabilities: list[str] | None = None,
    languages: list[str] | None = None,
    country: str = "Brazil",
    qualifications: list[dict[str, Any]] | None = None,
    cooperation_history: dict[str, Any] | None = None,
    notes: str | None = None,
    mode: Mode = Mode.LIVE,
) -> Contractor:
    contractor = Contractor(
        id=uuid.uuid4(),
        mode=mode,
        name=name,
        legal_name=f"{name} (fictional)",
        country=country,
        languages=languages or ["pt-BR"],
        approval_status=status,
        qualifications=qualifications or [],
        cooperation_history=cooperation_history or {},
        notes=notes,
        fictional=True,
    )
    session.add(contractor)
    session.flush()
    for region, level in coverage:
        session.add(
            ContractorRegion(
                contractor_id=contractor.id,
                region_id=region.id,
                coverage_level=level,
            )
        )
    for capability in capabilities or []:
        session.add(
            ContractorCapability(
                contractor_id=contractor.id,
                capability=capability,
                verified=True,
                verified_at=datetime(2026, 12, 1, tzinfo=UTC),
                evidence_ref=f"FICTIONAL-{capability}-EVIDENCE",
            )
        )
    session.flush()
    return contractor


def audit_actions(session: Session, contractor_id: uuid.UUID) -> list[str]:
    return list(
        session.scalars(
            select(AuditLog.action)
            .where(
                AuditLog.entity_type == "contractor",
                AuditLog.entity_id == contractor_id,
            )
            .order_by(AuditLog.created_at, AuditLog.id)
        )
    )


def audit_rows(session: Session, contractor_id: uuid.UUID) -> list[AuditLog]:
    return list(
        session.scalars(
            select(AuditLog)
            .where(
                AuditLog.entity_type == "contractor",
                AuditLog.entity_id == contractor_id,
            )
            .order_by(AuditLog.created_at, AuditLog.id)
        )
    )


def make_case(
    session: Session,
    *,
    region: Region,
    status: OpportunityStatus = OpportunityStatus.CLOSED,
    acquired_volume_m3: float | None = None,
    closed_at: datetime | None = None,
    awarded_contractor_id: uuid.UUID | None = None,
    mode: Mode | None = None,
    created_at: datetime | None = None,
) -> AcquisitionOpportunity:
    """A minimal stored case for the performance read (no API workflow)."""

    created = created_at or datetime(2026, 5, 1, tzinfo=UTC)
    case = AcquisitionOpportunity(
        id=uuid.uuid4(),
        mode=mode if mode is not None else region.mode,
        case_key=f"case-{uuid.uuid4().hex[:12]}",
        dedup_key=f"dedup-{uuid.uuid4().hex}",
        title="Fictional performance case",
        region_id=region.id,
        reference=next_case_reference(
            session, region, mode=mode if mode is not None else region.mode
        ),
        status=status,
        priority_score=0.0,
        priority_components={},
        confidence=0.0,
        acquired_volume_m3=acquired_volume_m3,
        closed_at=closed_at,
        awarded_contractor_id=awarded_contractor_id,
        version=1,
        created_at=created,
        updated_at=created,
    )
    session.add(case)
    session.flush()
    return case


def make_ingestion_run(session: Session, *, mode: Mode = Mode.LIVE) -> IngestionRun:
    run = IngestionRun(
        id=uuid.uuid4(),
        mode=mode,
        provider="fixture",
        started_at=datetime(2026, 5, 1, tzinfo=UTC),
        finished_at=datetime(2026, 5, 1, tzinfo=UTC),
        status=IngestionStatus.SUCCESS,
        records_in=1,
        records_upserted=1,
    )
    session.add(run)
    session.flush()
    return run


def make_trigger_alert(
    session: Session,
    *,
    region: Region,
    run: IngestionRun,
    fetched_at: datetime,
) -> WeatherAlert:
    """An official warning row used only as a case ``TRIGGER`` provenance."""

    alert = WeatherAlert(
        id=uuid.uuid4(),
        provider="inmet",
        source_record_id=f"warn-{uuid.uuid4().hex[:8]}",
        dedup_key=f"official:{uuid.uuid4().hex}",
        alert_kind=AlertKind.OFFICIAL,
        region_id=region.id,
        alert_type="Flood",
        severity="SEVERE",
        urgency="IMMEDIATE",
        certainty="LIKELY",
        headline="Fictional official warning",
        valid_from=fetched_at,
        valid_to=None,
        status=WarningStatus.ACTIVE,
        fetched_at=fetched_at,
        rule_facts={},
        ingestion_run_id=run.id,
        mode=region.mode,
    )
    session.add(alert)
    session.flush()
    return alert


def link_trigger(
    session: Session, case: AcquisitionOpportunity, alert: WeatherAlert
) -> OpportunityAlert:
    link = OpportunityAlert(
        id=uuid.uuid4(),
        opportunity_id=case.id,
        alert_id=alert.id,
        relationship=AlertRelationship.TRIGGER,
    )
    session.add(link)
    session.flush()
    return link
