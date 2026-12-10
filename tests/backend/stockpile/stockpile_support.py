"""Builders shared by the T1-69 global stockpile tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.auth.tokens import create_access_token
from app.models.cases import AcquisitionOpportunity, CaseSpeciesLine
from app.models.enums import Mode, OpportunityStatus, RegionLevel
from app.models.reference import Region, TimberSpecies
from app.models.stockpile import SpeciesStockpile, StockpileMovement, StockpileMovementKind
from app.models.system import User

API = "/api/v1"
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
#: The deterministic REPLAY clock used by the suite (far from wall time).
REPLAY_CLOCK = datetime(2030, 1, 15, 8, 30, tzinfo=UTC)
MULTIPOLYGON_WKT = "SRID=4326;MULTIPOLYGON (((-60 0, -59 0, -59 1, -60 1, -60 0)))"


def make_region(
    session: Session,
    *,
    code: str | None = None,
    mode: Mode = Mode.LIVE,
    name: str | None = None,
) -> Region:
    resolved = code or f"R-{uuid.uuid4().hex[:8]}"
    region = Region(
        id=uuid.uuid4(),
        code=resolved,
        name=name or f"Region {resolved}",
        level=RegionLevel.REGION,
        geometry=MULTIPOLYGON_WKT,
        timezone="UTC",
        active=True,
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
) -> TimberSpecies:
    species = TimberSpecies(
        id=uuid.uuid4(),
        scientific_name=scientific_name,
        common_names=common_names or [],
        uses=[],
        source_refs=[],
    )
    session.add(species)
    session.flush()
    return species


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
        display_name="Stockpile Test Operator",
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


def make_stockpile(
    session: Session,
    species: TimberSpecies,
    *,
    desired_m3: float | Decimal = 0,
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


def make_case(
    session: Session,
    *,
    region: Region,
    status: OpportunityStatus = OpportunityStatus.OPEN,
    acquired_volume_m3: float | Decimal | None = None,
    mode: Mode | None = None,
    created_at: datetime = NOW,
) -> AcquisitionOpportunity:
    resolved_mode = mode or region.mode
    case = AcquisitionOpportunity(
        id=uuid.uuid4(),
        mode=resolved_mode,
        case_key=f"T69-{uuid.uuid4().hex[:12]}",
        dedup_key=f"dedup-{uuid.uuid4().hex}",
        title="Fictional stockpile derivation case",
        region_id=region.id,
        reference=f"T69-{uuid.uuid4().hex[:10].upper()}",
        status=status,
        priority_score=0,
        priority_components={},
        confidence=0,
        version=1,
        acquired_volume_m3=(
            None if acquired_volume_m3 is None else Decimal(str(acquired_volume_m3))
        ),
        created_at=created_at,
        updated_at=created_at,
    )
    session.add(case)
    session.flush()
    return case


def make_line(
    session: Session,
    case: AcquisitionOpportunity,
    species: TimberSpecies,
    *,
    expected_volume_m3: float | Decimal | None = None,
    acquired_volume_m3: float | Decimal | None = None,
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


def make_movement(
    session: Session,
    stockpile: SpeciesStockpile,
    *,
    actor: User,
    quantity_m3: float | Decimal = -1,
    kind: StockpileMovementKind = StockpileMovementKind.PRODUCTION_USE,
    reason: str = "production use",
    note: str | None = None,
    reversal_of_id: uuid.UUID | None = None,
    created_at: datetime = NOW,
) -> StockpileMovement:
    movement = StockpileMovement(
        id=uuid.uuid4(),
        mode=stockpile.mode,
        stockpile_id=stockpile.id,
        quantity_m3=Decimal(str(quantity_m3)),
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


def get(client, user: User, path: str, **params):
    return client.get(f"{API}{path}", params=params, headers=auth_headers(user))


__all__ = [
    "API",
    "MULTIPOLYGON_WKT",
    "NOW",
    "REPLAY_CLOCK",
    "auth_headers",
    "get",
    "make_case",
    "make_line",
    "make_movement",
    "make_region",
    "make_species",
    "make_stockpile",
    "make_user",
]
