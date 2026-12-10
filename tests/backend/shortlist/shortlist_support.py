"""Builders shared by the T1-14 shortlist tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session
from tests.support.case_reference import next_case_reference

from app.auth.tokens import create_access_token
from app.auth.types import CurrentUser
from app.models.cases import (
    AcquisitionOpportunity,
    CaseSpeciesLine,
    Communication,
)
from app.models.contractors import Contractor, ContractorCapability, ContractorRegion
from app.models.enums import (
    ApprovalStatus,
    CommunicationChannel,
    CommunicationDirection,
    CoverageLevel,
    Mode,
    OpportunityStatus,
    RegionLevel,
)
from app.models.reference import Region, TimberSpecies
from app.models.system import AuditLog, User

API = "/api/v1"
MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def make_region(session: Session, code: str = "SEA-ISL", *, mode: Mode = Mode.LIVE) -> Region:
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
) -> User:
    user = User(
        id=uuid.uuid4(),
        username=f"user-{uuid.uuid4().hex[:8]}",
        password_hash="unused-in-this-suite",
        display_name="Test Operator",
        roles=roles,
        region_ids=[str(value) for value in region_ids],
        active=True,
    )
    session.add(user)
    session.flush()
    return user


def auth_headers(user: User) -> dict[str, str]:
    token, _ = create_access_token(user_id=user.id, roles=user.roles, region_ids=user.region_ids)
    return {"Authorization": f"Bearer {token}"}


def principal(user: User) -> CurrentUser:
    return CurrentUser(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        roles=tuple(user.roles),
        region_ids=tuple(str(value) for value in user.region_ids),
        active=True,
    )


def make_contractor(
    session: Session,
    name: str,
    *,
    mode: Mode = Mode.LIVE,
    approval: ApprovalStatus = ApprovalStatus.APPROVED,
    languages: list[str] | None = None,
    qualifications: list[dict] | None = None,
    cooperation: dict | None = None,
    country: str = "Fictionalland",
    legal_name: str | None = None,
) -> Contractor:
    contractor = Contractor(
        id=uuid.uuid4(),
        mode=mode,
        name=name,
        legal_name=legal_name,
        country=country,
        languages=languages or ["en"],
        approval_status=approval,
        qualifications=qualifications or [],
        cooperation_history=cooperation or {},
        fictional=True,
    )
    session.add(contractor)
    session.flush()
    return contractor


def add_coverage(
    session: Session,
    contractor: Contractor,
    region: Region,
    coverage: CoverageLevel = CoverageLevel.PRIMARY,
) -> ContractorRegion:
    row = ContractorRegion(
        id=uuid.uuid4(),
        contractor_id=contractor.id,
        region_id=region.id,
        coverage_level=coverage,
    )
    session.add(row)
    session.flush()
    return row


def add_capability(
    session: Session,
    contractor: Contractor,
    capability: str,
    *,
    verified: bool = True,
    evidence_ref: str | None = "FICTIONAL-EVIDENCE",
) -> ContractorCapability:
    row = ContractorCapability(
        id=uuid.uuid4(),
        contractor_id=contractor.id,
        capability=capability,
        verified=verified,
        verified_at=NOW if verified else None,
        evidence_ref=evidence_ref,
    )
    session.add(row)
    session.flush()
    return row


def make_species(
    session: Session, scientific_name: str = "Swietenia macrophylla", *, cites: str | None = None
) -> TimberSpecies:
    species = TimberSpecies(
        id=uuid.uuid4(),
        scientific_name=scientific_name,
        common_names=[scientific_name.split()[0]],
        uses=["furniture"],
        source_refs=[],
        cites_appendix=cites,
    )
    session.add(species)
    session.flush()
    return species


def make_case(
    session: Session,
    *,
    region: Region,
    species: TimberSpecies | None = None,
    status: OpportunityStatus = OpportunityStatus.IN_PROGRESS,
    mode: Mode | None = None,
) -> AcquisitionOpportunity:
    case = AcquisitionOpportunity(
        id=uuid.uuid4(),
        mode=mode if mode is not None else region.mode,
        case_key=f"CASE-{uuid.uuid4().hex[:12]}",
        dedup_key=uuid.uuid4().hex,
        title="Shortlist case",
        region_id=region.id,
        reference=next_case_reference(
            session, region, mode=mode if mode is not None else region.mode
        ),
        status=status,
        priority_score=50,
        priority_components={"formula_version": "priority-v2"},
        confidence=0.8,
        version=2,
    )
    session.add(case)
    session.flush()
    if species is not None:
        session.add(
            CaseSpeciesLine(
                id=uuid.uuid4(),
                mode=case.mode,
                opportunity_id=case.id,
                species_id=species.id,
                expected_volume_m3=500,
            )
        )
        session.flush()
    return case


def add_communication(
    session: Session, *, case: AcquisitionOpportunity, contractor: Contractor, user: User
) -> Communication:
    row = Communication(
        id=uuid.uuid4(),
        mode=case.mode,
        opportunity_id=case.id,
        contractor_id=contractor.id,
        channel=CommunicationChannel.EMAIL,
        direction=CommunicationDirection.OUTBOUND,
        occurred_at=NOW,
        summary="Fictional outreach logged by a test",
        created_by=user.id,
    )
    session.add(row)
    session.flush()
    return row


def audit_count(session: Session) -> int:
    from sqlalchemy import func, select

    return int(session.execute(select(func.count()).select_from(AuditLog)).scalar_one())


def communication_count(session: Session) -> int:
    from sqlalchemy import func, select

    return int(session.execute(select(func.count()).select_from(Communication)).scalar_one())


__all__ = [
    "API",
    "MULTIPOLYGON_WKT",
    "NOW",
    "add_capability",
    "add_communication",
    "add_coverage",
    "audit_count",
    "auth_headers",
    "communication_count",
    "make_case",
    "make_contractor",
    "make_region",
    "make_species",
    "make_user",
    "principal",
]
