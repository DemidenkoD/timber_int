"""Builders shared by the T1-14 priority tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session
from tests.support.case_reference import next_case_reference

from app.auth.permissions import CASE_OPEN
from app.auth.tokens import create_access_token
from app.models.cases import AcquisitionOpportunity
from app.models.enums import (
    Mode,
    OpportunityStatus,
    PresenceStatus,
    RegionLevel,
    WarningStatus,
)
from app.models.reference import Region, SpeciesDistribution, TimberSpecies
from app.models.stockpile import SpeciesStockpile
from app.models.system import AuditLog, User
from app.models.weather import AlertKind, IngestionRun, WeatherAlert
from app.priority.models import priority_weight_versions
from app.priority.seed import load_priority_weights

API = "/api/v1"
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


def make_species(
    session: Session, scientific_name: str, *, cites_appendix: str | None = None
) -> TimberSpecies:
    species = TimberSpecies(
        id=uuid.uuid4(),
        scientific_name=scientific_name,
        common_names=[scientific_name.split()[0]],
        uses=["furniture"],
        source_refs=[],
        cites_appendix=cites_appendix,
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
    desired_m3: float = 100.0,
    mode: Mode = Mode.LIVE,
) -> SpeciesStockpile:
    stockpile = SpeciesStockpile(
        id=uuid.uuid4(),
        mode=mode,
        species_id=species.id,
        desired_m3=Decimal(str(desired_m3)),
    )
    session.add(stockpile)
    session.flush()
    return stockpile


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
    region: Region,
    run: IngestionRun,
    alert_type: str = "WIND",
    headline: str = "Severe wind warning",
    severity: str | None = "SEVERE",
    urgency: str | None = "IMMEDIATE",
    fetched_at: datetime = NOW,
    valid_from: datetime = NOW,
    valid_to: datetime | None = NOW + timedelta(hours=12),
    status: WarningStatus = WarningStatus.ACTIVE,
) -> WeatherAlert:
    alert = WeatherAlert(
        id=uuid.uuid4(),
        provider="fixture-warnings",
        source_record_id=f"warn-{uuid.uuid4().hex[:8]}",
        dedup_key=f"fixture:{uuid.uuid4().hex}",
        alert_kind=AlertKind.OFFICIAL,
        region_id=region.id,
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
        mode=region.mode,
    )
    session.add(alert)
    session.flush()
    return alert


def make_case(
    session: Session,
    *,
    region: Region,
    title: str = "Scored case",
    status: OpportunityStatus = OpportunityStatus.OPEN,
    priority_score: float = 0,
    priority_components: dict[str, Any] | None = None,
    confidence: float = 0,
    mode: Mode | None = None,
) -> AcquisitionOpportunity:
    case = AcquisitionOpportunity(
        id=uuid.uuid4(),
        mode=mode if mode is not None else region.mode,
        case_key=f"CASE-{uuid.uuid4().hex[:12]}",
        dedup_key=uuid.uuid4().hex,
        title=title,
        region_id=region.id,
        reference=next_case_reference(
            session, region, mode=mode if mode is not None else region.mode
        ),
        status=status,
        priority_score=priority_score,
        priority_components=priority_components or {},
        confidence=confidence,
        version=1,
    )
    session.add(case)
    session.flush()
    return case


def insert_weights(
    session: Session,
    *,
    mode: Mode,
    version: int,
    severity: str = "0.300",
    urgency: str = "0.250",
    stock_gap: str = "0.250",
    freshness: str = "0.200",
    effective_from: datetime = datetime(2026, 1, 1, tzinfo=UTC),
    note: str | None = None,
) -> uuid.UUID:
    row_id = uuid.uuid4()
    session.execute(
        priority_weight_versions.insert().values(
            id=row_id,
            mode=mode,
            version=version,
            severity_weight=Decimal(severity),
            urgency_weight=Decimal(urgency),
            stock_gap_weight=Decimal(stock_gap),
            freshness_weight=Decimal(freshness),
            effective_from=effective_from,
            created_by=None,
            note=note,
        )
    )
    session.flush()
    return row_id


def seed_weights(session: Session) -> None:
    load_priority_weights(session)


def audit_rows(session: Session, entity_id: uuid.UUID | None = None) -> list[AuditLog]:
    from sqlalchemy import select

    statement = select(AuditLog).order_by(AuditLog.created_at, AuditLog.id)
    if entity_id is not None:
        statement = statement.where(AuditLog.entity_id == entity_id)
    return list(session.scalars(statement))
