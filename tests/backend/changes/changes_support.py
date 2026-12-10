"""Builders shared by the T1-73 global change-log tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session
from tests.support.case_reference import next_case_reference

from app.auth.tokens import create_access_token
from app.models.cases import AcquisitionOpportunity
from app.models.enums import ActorType, Mode, OpportunityStatus, RegionLevel
from app.models.reference import Region
from app.models.system import AuditLog, User

API = "/api/v1"
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"


def make_region(
    session: Session,
    code: str = "SAM-AMZ",
    *,
    mode: Mode = Mode.LIVE,
) -> Region:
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
    region_ids: list[uuid.UUID] | list[str] | None = None,
    username: str | None = None,
) -> User:
    user = User(
        id=uuid.uuid4(),
        username=username or f"user-{uuid.uuid4().hex[:8]}",
        password_hash="unused-in-this-suite",
        display_name="Change Log Test Operator",
        roles=roles,
        region_ids=[str(value) for value in (region_ids or [])],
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


def make_case(
    session: Session,
    *,
    region: Region,
    status: OpportunityStatus = OpportunityStatus.OPEN,
    created_at: datetime = NOW,
    mode: Mode | None = None,
) -> AcquisitionOpportunity:
    resolved_mode = mode or region.mode
    case = AcquisitionOpportunity(
        id=uuid.uuid4(),
        mode=resolved_mode,
        case_key=f"CASE-{uuid.uuid4().hex[:10]}",
        dedup_key=f"dedup-{uuid.uuid4().hex}",
        title="Fictional change-log investigation",
        region_id=region.id,
        reference=next_case_reference(session, region, mode=resolved_mode),
        status=status,
        priority_score=0,
        priority_components={},
        confidence=0,
        version=1,
        created_at=created_at,
        updated_at=created_at,
    )
    session.add(case)
    session.flush()
    return case


def make_audit(
    session: Session,
    *,
    action: str = "case.transitioned",
    actor_type: ActorType = ActorType.USER,
    actor_id: uuid.UUID | None = None,
    entity_type: str = "case",
    entity_id: uuid.UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    created_at: datetime = NOW,
    mode: Mode = Mode.LIVE,
    request_id: str = "req-12345678",
) -> AuditLog:
    entry = AuditLog(
        id=uuid.uuid4(),
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before=before,
        after=after,
        request_id=request_id,
        mode=mode,
        created_at=created_at,
    )
    session.add(entry)
    session.flush()
    return entry


def get(client, user: User | None, path: str, **params):
    headers = auth_headers(user) if user is not None else {}
    return client.get(f"{API}{path}", params=params, headers=headers)


__all__ = [
    "API",
    "NOW",
    "auth_headers",
    "get",
    "make_audit",
    "make_case",
    "make_region",
    "make_user",
]
