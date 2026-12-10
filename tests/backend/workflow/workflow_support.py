"""Builders shared by the T1-15a case workflow tests."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.support.case_reference import next_case_reference

from app.auth.permissions import CASE_OPEN
from app.auth.tokens import create_access_token
from app.models.cases import (
    AcquisitionOpportunity,
    CaseNote,
    CaseSpeciesLine,
    Communication,
    ComplianceReview,
    Document,
    OpportunityAlert,
)
from app.models.contractors import Contractor, ContractorRegion
from app.models.enums import (
    SPECIES_LINE_UNIT,
    AlertRelationship,
    ApprovalStatus,
    CommunicationDirection,
    ComplianceDecision,
    CoverageLevel,
    Mode,
    OpportunityStatus,
    PresenceStatus,
    RegionLevel,
    UserRole,
    WarningStatus,
)
from app.models.reference import Region, SpeciesDistribution, TimberSpecies
from app.models.system import AuditLog, Notification, User
from app.models.weather import AlertKind, IngestionRun, WeatherAlert
from app.workflow import checklist

API = "/api/v1"
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=2)

MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"

#: The three core checklist codes, all VALID: an approvable review (D-49).
VALID_ITEMS = [
    {"item": "OWNERSHIP", "status": "VALID"},
    {"item": "ORIGIN_TRACEABILITY", "status": "VALID"},
    {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
]


def make_region(session: Session, code: str = "SAM-AMZ", *, mode: Mode = Mode.LIVE) -> Region:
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
    roles: list[str] | tuple[str, ...] = (UserRole.SPECIALIST.value,),
    region_ids: list[uuid.UUID] | list[str] | None = None,
    username: str | None = None,
    active: bool = True,
    permissions: list[str] | None = None,
) -> User:
    """A test operator; ``CASE_OPEN`` is granted by default (D-65 demo path)."""

    user = User(
        id=uuid.uuid4(),
        username=username or f"user-{uuid.uuid4().hex[:8]}",
        password_hash="unused-in-this-suite",
        display_name="Workflow Test Operator",
        roles=list(roles),
        region_ids=[str(value) for value in (region_ids or [])],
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


def make_contractor(
    session: Session, *, region: Region | None = None, mode: Mode | None = None
) -> Contractor:
    contractor = Contractor(
        id=uuid.uuid4(),
        mode=mode or (region.mode if region is not None else Mode.LIVE),
        name=f"Fictional Salvage Co {uuid.uuid4().hex[:6]}",
        legal_name="Fictional Salvage Co S.A.",
        country="Brazil",
        languages=["pt"],
        approval_status=ApprovalStatus.APPROVED,
        fictional=True,
    )
    session.add(contractor)
    session.flush()
    return contractor


def link_contractor_region(
    session: Session,
    contractor: Contractor,
    region: Region,
    *,
    coverage_level: CoverageLevel = CoverageLevel.PRIMARY,
) -> ContractorRegion:
    """Coverage row that makes a contractor visible in a region (D-64 award)."""

    link = ContractorRegion(
        contractor_id=contractor.id,
        region_id=region.id,
        coverage_level=coverage_level,
    )
    session.add(link)
    session.flush()
    return link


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


def make_alert(
    session: Session,
    *,
    region: Region,
    run: IngestionRun,
    severity: str | None = "Severe",
    fetched_at: datetime = NOW,
    mode: Mode | None = None,
) -> WeatherAlert:
    alert = WeatherAlert(
        id=uuid.uuid4(),
        provider="fixture-warnings",
        source_record_id=f"warn-{uuid.uuid4().hex[:8]}",
        dedup_key=f"fixture:{uuid.uuid4().hex}",
        alert_kind=AlertKind.OFFICIAL,
        region_id=region.id,
        alert_type="WIND",
        severity=severity,
        urgency="IMMEDIATE",
        certainty="LIKELY",
        headline="Fictional severe wind warning",
        description="Fictional warning fixture",
        valid_from=fetched_at,
        valid_to=fetched_at + timedelta(hours=12),
        status=WarningStatus.ACTIVE,
        fetched_at=fetched_at,
        raw_json={"provider": "fixture"},
        ingestion_run_id=run.id,
        mode=mode or region.mode,
    )
    session.add(alert)
    session.flush()
    return alert


def link_alert(
    session: Session,
    case: AcquisitionOpportunity,
    alert: WeatherAlert,
    *,
    relationship: AlertRelationship = AlertRelationship.TRIGGER,
) -> OpportunityAlert:
    link = OpportunityAlert(
        opportunity_id=case.id,
        alert_id=alert.id,
        relationship=relationship,
    )
    session.add(link)
    session.flush()
    return link


def make_case(
    session: Session,
    *,
    region: Region,
    status: OpportunityStatus = OpportunityStatus.OPEN,
    owner: User | None = None,
    version: int = 1,
    mode: Mode | None = None,
    priority_score: float = 0,
    priority_components: dict[str, Any] | None = None,
    confidence: float = 0,
    acquired_volume_m3: float | None = None,
    effort_hours: float | None = None,
    confirmation_reference: str | None = None,
    confirmed_at: date | None = None,
    human_severity_override: str | None = None,
    human_severity_override_raw: str | None = None,
    severity_override_reason: str | None = None,
    severity_override_by: uuid.UUID | None = None,
    severity_override_at: datetime | None = None,
    closed_at: datetime | None = None,
    closure_reason: str | None = None,
    created_at: datetime = NOW,
    title: str = "Fictional salvage investigation",
) -> AcquisitionOpportunity:
    resolved_mode = mode or region.mode
    case = AcquisitionOpportunity(
        id=uuid.uuid4(),
        mode=resolved_mode,
        case_key=f"CASE-{uuid.uuid4().hex[:10]}",
        dedup_key=f"dedup-{uuid.uuid4().hex}",
        title=title,
        region_id=region.id,
        reference=next_case_reference(session, region, mode=resolved_mode),
        status=status,
        owner_id=owner.id if owner is not None else None,
        priority_score=priority_score,
        priority_components=priority_components if priority_components is not None else {},
        confidence=confidence,
        version=version,
        created_at=created_at,
        updated_at=created_at,
        acquired_volume_m3=acquired_volume_m3,
        effort_hours=effort_hours,
        confirmation_reference=confirmation_reference,
        confirmed_at=confirmed_at,
        human_severity_override=human_severity_override,
        human_severity_override_raw=human_severity_override_raw,
        severity_override_reason=severity_override_reason,
        severity_override_by=severity_override_by,
        severity_override_at=severity_override_at,
        closed_at=closed_at,
        closure_reason=closure_reason,
    )
    session.add(case)
    session.flush()
    return case


def make_communication(
    session: Session,
    case: AcquisitionOpportunity,
    *,
    created_by: User,
    direction: CommunicationDirection = CommunicationDirection.OUTBOUND,
    contractor: Contractor | None = None,
    summary: str = "Fictional outreach call",
    occurred_at: datetime = NOW,
    channel: str = "PHONE",
    body: str | None = None,
) -> Communication:
    communication = Communication(
        id=uuid.uuid4(),
        opportunity_id=case.id,
        contractor_id=contractor.id if contractor is not None else None,
        channel=channel,
        direction=direction,
        occurred_at=occurred_at,
        summary=summary,
        body=body,
        created_by=created_by.id,
        mode=case.mode,
        created_at=occurred_at,
    )
    session.add(communication)
    session.flush()
    return communication


def make_note(
    session: Session,
    case: AcquisitionOpportunity,
    *,
    created_by: User,
    body: str = "Fictional internal note",
    created_at: datetime = NOW,
    mode: Mode | None = None,
) -> CaseNote:
    """Insert one ``case_notes`` row directly (bypassing the API)."""

    note = CaseNote(
        id=uuid.uuid4(),
        opportunity_id=case.id,
        body=body,
        created_by=created_by.id,
        mode=mode or case.mode,
        created_at=created_at,
    )
    session.add(note)
    session.flush()
    return note


def make_document(
    session: Session,
    case: AcquisitionOpportunity,
    *,
    uploaded_by: User,
    document_type: str = "PERMIT",
    filename: str = "evidence.pdf",
    mime_type: str = "application/pdf",
    storage_ref: str | None = None,
    sha256: str | None = None,
    size_bytes: int = 1234,
    note: str | None = None,
    uploaded_at: datetime = NOW,
    sensitivity: str = "INTERNAL",
    version: int = 1,
    mode: Mode | None = None,
) -> Document:
    document = Document(
        id=uuid.uuid4(),
        opportunity_id=case.id,
        document_type=document_type,
        filename=filename,
        mime_type=mime_type,
        storage_ref=storage_ref or f"documents/{case.mode.value}/{case.id}/{uuid.uuid4().hex}.pdf",
        sha256=sha256 or hashlib.sha256(uuid.uuid4().bytes).hexdigest(),
        size_bytes=size_bytes,
        note=note,
        uploaded_by=uploaded_by.id,
        uploaded_at=uploaded_at,
        sensitivity=sensitivity,
        version=version,
        mode=mode or case.mode,
        created_at=uploaded_at,
    )
    session.add(document)
    session.flush()
    return document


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
    """A catalogue presence row; the D-63 line validator requires one."""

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


def make_species_line(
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
        unit=SPECIES_LINE_UNIT,
        mode=case.mode,
        created_at=created_at,
    )
    session.add(line)
    session.flush()
    return line


def species_lines_url(case: AcquisitionOpportunity) -> str:
    return f"{API}/cases/{case.id}/species-lines"


def award_url(case: AcquisitionOpportunity) -> str:
    return f"{API}/cases/{case.id}/awarded-contractor"


def count_rows(session: Session, model: type[Any]) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def make_review(
    session: Session,
    case: AcquisitionOpportunity,
    *,
    items: list[dict[str, Any]] | None = None,
    reviewer: User | None = None,
    decision: ComplianceDecision | None = None,
    created_at: datetime = NOW,
    checklist_version: str = "v1",
    mode: Mode | None = None,
    review_id: uuid.UUID | None = None,
) -> ComplianceReview:
    """Insert a review row directly (bypassing the API).

    ``decision`` defaults to the server's v1 derivation from the items (D-49),
    so a fixture review with the three core codes VALID is PASSED without every
    test spelling it out. Pass ``decision`` explicitly to simulate a row written
    by an older helper.

    ``review_id`` pins the primary key so a tie-group test can make the failing
    row carry the larger id and prove the gate/order never depends on UUIDs.
    """

    stored_items = items if items is not None else []
    resolved_decision = (
        decision if decision is not None else checklist.evaluate_items(stored_items).decision
    )
    review = ComplianceReview(
        id=review_id if review_id is not None else uuid.uuid4(),
        opportunity_id=case.id,
        checklist_version=checklist_version,
        items=stored_items,
        decision=resolved_decision,
        reviewer_id=reviewer.id if reviewer is not None else None,
        created_at=created_at,
        mode=mode or case.mode,
    )
    session.add(review)
    session.flush()
    return review


def audit_rows(session: Session, case_id: uuid.UUID) -> list[AuditLog]:
    return list(
        session.scalars(
            select(AuditLog)
            .where(AuditLog.entity_type == "case", AuditLog.entity_id == case_id)
            .order_by(AuditLog.action, AuditLog.created_at, AuditLog.id)
        )
    )


def actions_for(session: Session, case_id: uuid.UUID) -> list[str]:
    return [row.action for row in audit_rows(session, case_id)]


def notification_rows(
    session: Session,
    *,
    entity_id: uuid.UUID | None = None,
    mode: Mode | None = None,
) -> list[Notification]:
    statement = select(Notification).order_by(Notification.created_at, Notification.id)
    if entity_id is not None:
        statement = statement.where(Notification.entity_id == entity_id)
    if mode is not None:
        statement = statement.where(Notification.mode == mode)
    return list(session.scalars(statement))


def reload_case(session: Session, case_id: uuid.UUID) -> AcquisitionOpportunity:
    session.expire_all()
    case = session.get(AcquisitionOpportunity, case_id)
    assert case is not None
    return case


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


def override_url(region: Region, case: AcquisitionOpportunity) -> str:
    return f"{API}/regions/{region.id}/cases/{case.id}/severity-override"


def metric_url(region: Region, case: AcquisitionOpportunity) -> str:
    return f"{API}/regions/{region.id}/cases/{case.id}/metric-adjustment"


def communications_url(case: AcquisitionOpportunity) -> str:
    return f"{API}/cases/{case.id}/communications"


def notes_url(case: AcquisitionOpportunity) -> str:
    return f"{API}/cases/{case.id}/notes"


def documents_url(case: AcquisitionOpportunity) -> str:
    return f"{API}/cases/{case.id}/documents"


def compliance_url(case: AcquisitionOpportunity) -> str:
    return f"{API}/cases/{case.id}/compliance"


def case_detail_url(case: AcquisitionOpportunity) -> str:
    return f"{API}/cases/{case.id}"


def queue_url(region: Region) -> str:
    return f"{API}/regions/{region.id}/cases"


__all__ = [
    "API",
    "LATER",
    "NOW",
    "VALID_ITEMS",
    "actions_for",
    "audit_rows",
    "auth_headers",
    "award_url",
    "case_detail_url",
    "communications_url",
    "compliance_url",
    "count_rows",
    "documents_url",
    "link_alert",
    "link_contractor_region",
    "make_alert",
    "make_case",
    "make_communication",
    "make_contractor",
    "make_distribution",
    "make_document",
    "make_note",
    "make_region",
    "make_review",
    "make_run",
    "make_species",
    "make_species_line",
    "make_user",
    "metric_url",
    "notes_url",
    "notification_rows",
    "override_url",
    "queue_url",
    "reload_case",
    "species_lines_url",
    "transition",
]
