"""Builders shared by the T1-17a audit and integration-health tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session
from tests.support.case_reference import next_case_reference

from app.auth.tokens import create_access_token
from app.models.cases import AcquisitionOpportunity
from app.models.enums import (
    ActorType,
    IngestionStatus,
    Mode,
    OpportunityStatus,
    RegionLevel,
)
from app.models.reference import MonitoringPoint, Region
from app.models.system import AuditLog, User
from app.models.weather import IngestionRun, WeatherForecast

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
        display_name="Audit Test Operator",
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
    closed_at: datetime | None = None,
    mode: Mode | None = None,
) -> AcquisitionOpportunity:
    resolved_mode = mode or region.mode
    case = AcquisitionOpportunity(
        id=uuid.uuid4(),
        mode=resolved_mode,
        case_key=f"CASE-{uuid.uuid4().hex[:10]}",
        dedup_key=f"dedup-{uuid.uuid4().hex}",
        title="Fictional audit investigation",
        region_id=region.id,
        reference=next_case_reference(session, region, mode=resolved_mode),
        status=status,
        priority_score=0,
        priority_components={},
        confidence=0,
        version=1,
        created_at=created_at,
        updated_at=created_at,
        closed_at=closed_at,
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


def make_run(
    session: Session,
    *,
    provider: str,
    status: IngestionStatus = IngestionStatus.SUCCESS,
    records_in: int = 1,
    started_at: datetime = NOW,
    finished_at: datetime | None = None,
    error_code: str | None = None,
    mode: Mode = Mode.LIVE,
) -> IngestionRun:
    run = IngestionRun(
        id=uuid.uuid4(),
        provider=provider,
        started_at=started_at,
        finished_at=started_at + timedelta(minutes=1) if finished_at is None else finished_at,
        status=status,
        records_in=records_in,
        records_upserted=records_in,
        error_code=error_code,
        mode=mode,
    )
    session.add(run)
    session.flush()
    return run


def make_point(session: Session, region: Region, name: str = "Point A") -> MonitoringPoint:
    point = MonitoringPoint(
        id=uuid.uuid4(),
        region_id=region.id,
        name=name,
        lat=-3.1,
        lon=-60.0,
        timezone="UTC",
        active=True,
    )
    session.add(point)
    session.flush()
    return point


def make_forecast(
    session: Session,
    *,
    point: MonitoringPoint,
    run: IngestionRun,
    fetched_at: datetime,
    mode: Mode = Mode.LIVE,
    provider: str = "open-meteo",
) -> WeatherForecast:
    forecast = WeatherForecast(
        id=uuid.uuid4(),
        point_id=point.id,
        provider=provider,
        fetched_at=fetched_at,
        valid_from=fetched_at,
        valid_to=fetched_at + timedelta(hours=1),
        temperature_c=25.0,
        ingestion_run_id=run.id,
        mode=mode,
    )
    session.add(forecast)
    session.flush()
    return forecast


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
    "make_forecast",
    "make_point",
    "make_region",
    "make_run",
    "make_user",
]
