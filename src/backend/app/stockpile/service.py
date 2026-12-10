"""Stockpile read/write service (D-89/D-90, BR-12).

Reads use :func:`app.stockpile.derivation.derive_mode`; nothing derived is
stored. Writes are server-authorized by the route role dependency and repeated
here where the rule needs the loaded row:

* ``desired_m3`` is global, last-write-wins, audited ``stock.desired_updated``;
* a ``PRODUCTION_USE`` movement is negative and consumes stock, audited
  ``stock.consumed``;
* a ``CORRECTION`` is the exact opposite of one earlier production use in the
  same stockpile and mode, audited ``stock.corrected``.

The movement write locks the parent stockpile row (``SELECT ... FOR UPDATE``),
derives in-stock inside the lock and rejects a result below zero with
``409 INSUFFICIENT_STOCK``. The movement and its audit row are added to the
same session and committed by the route in one transaction, so a rejected or
rolled-back write leaves neither row nor audit behind. A REPLAY write is
stamped with :func:`app.replay.service.scenario_clock`; when no scenario clock
is configured it is ``409 REPLAY_DISABLED`` before anything is written.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import ensure_region_access
from app.auth.types import CurrentUser
from app.catalogue.schemas import RegionRefOut
from app.changes.schemas import AuditActor
from app.core.context import get_request_id
from app.core.errors import AppError, NotFound
from app.models.enums import ActorType, Mode
from app.models.reference import Region, TimberSpecies
from app.models.stockpile import SpeciesStockpile, StockpileMovement, StockpileMovementKind
from app.models.system import AuditLog, User
from app.replay.service import scenario_clock
from app.stockpile.derivation import ZERO, ModeDerivation, as_decimal, derive_mode
from app.stockpile.schemas import (
    RegionStockpileListResponse,
    RegionStockpileRow,
    StockMovement,
    StockMovementCreate,
    StockMovementListResponse,
    StockpileDesiredUpdate,
    StockpileListResponse,
    StockpileRow,
    StockpileSpecies,
    StockTotals,
)

#: ``AuditLog.entity_type`` for both the target and its movements.
STOCKPILE_ENTITY_TYPE = "stockpile"
ACTION_DESIRED_UPDATED = "stock.desired_updated"
ACTION_CONSUMED = "stock.consumed"
ACTION_CORRECTED = "stock.corrected"

_REQUEST_ID_MAX = 128

__all__ = [
    "ACTION_CONSUMED",
    "ACTION_CORRECTED",
    "ACTION_DESIRED_UPDATED",
    "STOCKPILE_ENTITY_TYPE",
    "list_movements",
    "list_stockpiles",
    "read_region_stockpiles",
    "record_movement",
    "update_desired",
]


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _as_float(value: Decimal) -> float:
    return float(value)


def _request_id() -> str:
    return (get_request_id() or "-")[:_REQUEST_ID_MAX]


def _write_clock(mode: Mode) -> datetime:
    """Resolve the write instant from the namespace, never from the body.

    ``REPLAY`` is stamped with the one scenario clock and raises
    ``409 REPLAY_DISABLED`` when the process has none; ``LIVE`` uses the wall
    clock. The row has already been loaded before this is called, so an unknown
    or other-mode id is a ``404`` first (D-54).
    """

    if Mode(mode) is Mode.REPLAY:
        return scenario_clock()
    return datetime.now(UTC)


def _audit(
    session: Session,
    *,
    user: CurrentUser,
    action: str,
    stockpile_id: uuid.UUID,
    before: dict[str, object] | None,
    after: dict[str, object] | None,
    mode: Mode,
    now: datetime,
) -> None:
    """Append one safe, mode-scoped audit row (secrets never enter payloads)."""

    session.add(
        AuditLog(
            actor_type=ActorType.USER,
            actor_id=user.id,
            action=action,
            entity_type=STOCKPILE_ENTITY_TYPE,
            entity_id=stockpile_id,
            before=before,
            after=after,
            request_id=_request_id(),
            mode=mode,
            created_at=now,
        )
    )


def _validation(message: str) -> AppError:
    return AppError(message, code="VALIDATION_ERROR", status_code=422)


def _conflict(message: str, code: str) -> AppError:
    return AppError(message, code=code, status_code=409)


def _species_out(species: TimberSpecies) -> StockpileSpecies:
    names = species.common_names or []
    common_name = str(names[0]) if names else None
    return StockpileSpecies(
        id=species.id,
        code=species.code,
        scientific_name=species.scientific_name,
        common_name=common_name,
    )


def _row_out(
    stockpile: SpeciesStockpile,
    species: TimberSpecies,
    derivation: ModeDerivation,
) -> StockpileRow:
    desired = as_decimal(stockpile.desired_m3)
    in_stock = derivation.in_stock(stockpile.species_id)
    on_the_road = derivation.on_the_road(stockpile.species_id)
    potential = derivation.potential(stockpile.species_id)
    to_acquire = desired - in_stock - on_the_road
    return StockpileRow(
        id=stockpile.id,
        mode=Mode(stockpile.mode),
        species=_species_out(species),
        desired_m3=_as_float(desired),
        in_stock_m3=_as_float(in_stock),
        on_the_road_m3=_as_float(on_the_road),
        potential_m3=_as_float(potential),
        to_acquire_m3=_as_float(to_acquire),
        updated_at=stockpile.updated_at,
    )


def _load_rows(session: Session, mode: Mode) -> list[tuple[SpeciesStockpile, TimberSpecies]]:
    """Every stockpile row in one mode, ordered by scientific name then id."""

    statement = (
        select(SpeciesStockpile, TimberSpecies)
        .join(TimberSpecies, TimberSpecies.id == SpeciesStockpile.species_id)
        .where(SpeciesStockpile.mode == mode)
        .order_by(TimberSpecies.scientific_name.asc(), SpeciesStockpile.id.asc())
    )
    return [(stockpile, species) for stockpile, species in session.execute(statement).all()]


def _locked_stockpile(session: Session, stockpile_id: uuid.UUID, mode: Mode) -> SpeciesStockpile:
    """Load and lock the parent row, or ``404`` (never create on demand)."""

    row = session.execute(
        select(SpeciesStockpile)
        .where(SpeciesStockpile.id == stockpile_id, SpeciesStockpile.mode == mode)
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("Stockpile not found")
    return row


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def list_stockpiles(
    session: Session,
    *,
    mode: Mode,
    species_id: uuid.UUID | None,
    now: datetime,
) -> StockpileListResponse:
    """The global stockpile list with global totals.

    ``totals`` sums every row in the mode regardless of the ``species_id``
    filter; only ``items`` is narrowed (contract ``StockpileListResponse``).
    """

    resolved_mode = Mode(mode)
    rows = _load_rows(session, resolved_mode)
    derivation = derive_mode(session, resolved_mode)

    items: list[StockpileRow] = []
    desired_total = ZERO
    in_stock_total = ZERO
    on_the_road_total = ZERO
    potential_total = ZERO
    to_acquire_total = ZERO
    species_with_gap = 0

    for stockpile, species in rows:
        row = _row_out(stockpile, species, derivation)
        species_id_value = stockpile.species_id
        desired_value = as_decimal(stockpile.desired_m3)
        in_stock_value = derivation.in_stock(species_id_value)
        on_the_road_value = derivation.on_the_road(species_id_value)
        potential_value = derivation.potential(species_id_value)
        to_acquire_value = desired_value - in_stock_value - on_the_road_value
        desired_total += desired_value
        in_stock_total += in_stock_value
        on_the_road_total += on_the_road_value
        potential_total += potential_value
        to_acquire_total += to_acquire_value
        if to_acquire_value > 0:
            species_with_gap += 1
        if species_id is None or species_id_value == species_id:
            items.append(row)

    return StockpileListResponse(
        generated_at=now,
        mode=resolved_mode,
        count=len(items),
        totals=StockTotals(
            species_count=len(rows),
            species_with_gap=species_with_gap,
            desired_m3=_as_float(desired_total),
            in_stock_m3=_as_float(in_stock_total),
            on_the_road_m3=_as_float(on_the_road_total),
            potential_m3=_as_float(potential_total),
            to_acquire_m3=_as_float(to_acquire_total),
            unattributed_closed_cases=derivation.unattributed_closed_cases,
            unattributed_acquired_m3=_as_float(derivation.unattributed_acquired_m3),
        ),
        items=items,
    )


def read_region_stockpiles(
    session: Session,
    user: CurrentUser,
    region_id: uuid.UUID,
    *,
    mode: Mode,
    now: datetime,
) -> RegionStockpileListResponse:
    """Every global row projected to species + ``desired_m3`` for a region reader.

    The region is an access check, never a stock dimension: the list is
    identical for every permitted region and carries no derived quantity.
    """

    resolved_mode = Mode(mode)
    ensure_region_access(user, region_id)
    region = session.scalar(
        select(Region).where(Region.id == region_id, Region.mode == resolved_mode)
    )
    if region is None:
        raise NotFound("Region not found")

    rows = _load_rows(session, resolved_mode)
    items = [
        RegionStockpileRow(
            species=_species_out(species),
            desired_m3=_as_float(as_decimal(stockpile.desired_m3)),
        )
        for stockpile, species in rows
    ]
    return RegionStockpileListResponse(
        generated_at=now,
        mode=resolved_mode,
        region=RegionRefOut(id=region.id, code=region.code, name=region.name),
        count=len(items),
        items=items,
    )


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------


def update_desired(
    session: Session,
    user: CurrentUser,
    stockpile_id: uuid.UUID,
    *,
    mode: Mode,
    payload: StockpileDesiredUpdate,
) -> StockpileRow:
    """Set the target; last write wins and the audit keeps both values."""

    resolved_mode = Mode(mode)
    stockpile = _locked_stockpile(session, stockpile_id, resolved_mode)
    now = _write_clock(resolved_mode)

    before = as_decimal(stockpile.desired_m3)
    after = as_decimal(payload.desired_m3)
    stockpile.desired_m3 = after
    stockpile.updated_at = now

    _audit(
        session,
        user=user,
        action=ACTION_DESIRED_UPDATED,
        stockpile_id=stockpile.id,
        before={"desired_m3": _as_float(before)},
        after={"desired_m3": _as_float(after)},
        mode=resolved_mode,
        now=now,
    )

    species = session.get(TimberSpecies, stockpile.species_id)
    if species is None:  # pragma: no cover - the FK guarantees this
        raise NotFound("Stockpile species not found")
    derivation = derive_mode(session, resolved_mode)
    return _row_out(stockpile, species, derivation)


def _movement_out(
    movement: StockpileMovement,
    *,
    username: str | None,
) -> StockMovement:
    return StockMovement(
        id=movement.id,
        quantity_m3=_as_float(as_decimal(movement.quantity_m3)),
        kind=StockpileMovementKind(movement.kind),
        reason=movement.reason,
        note=movement.note,
        reversal_of_id=movement.reversal_of_id,
        actor=AuditActor(
            type=ActorType.USER,
            id=movement.actor_id,
            username=username,
        ),
        created_at=movement.created_at,
    )


def _check_movement_shape(payload: StockMovementCreate) -> Decimal:
    """Validate kind-specific sign and ``reversal_of_id``; return the quantity."""

    quantity = as_decimal(payload.quantity_m3)
    kind = StockpileMovementKind(payload.kind)
    if kind is StockpileMovementKind.PRODUCTION_USE:
        if quantity >= ZERO:
            raise _validation("quantity_m3 must be negative for PRODUCTION_USE")
        if payload.reversal_of_id is not None:
            raise _validation("PRODUCTION_USE must not carry reversal_of_id")
    else:
        if quantity <= ZERO:
            raise _validation("quantity_m3 must be positive for CORRECTION")
        if payload.reversal_of_id is None:
            raise _validation("CORRECTION requires reversal_of_id")
    return quantity


def _resolve_reversal_target(
    session: Session,
    stockpile: SpeciesStockpile,
    mode: Mode,
    target_id: uuid.UUID,
    quantity: Decimal,
) -> StockpileMovement:
    """Load and validate the movement a ``CORRECTION`` reverses."""

    target = session.get(StockpileMovement, target_id)
    if target is None:
        raise _validation("reversal_of_id does not identify a movement")
    if Mode(target.mode) is not mode:
        # An id that exists only in the other namespace is invisible here.
        raise NotFound("Movement not found")
    if target.stockpile_id != stockpile.id:
        raise _validation("reversal_of_id must reference the same stockpile")

    target_kind = StockpileMovementKind(target.kind)
    if target_kind is StockpileMovementKind.CORRECTION:
        raise _conflict(
            "A correction cannot itself be reversed",
            "CORRECTION_OF_CORRECTION",
        )
    if as_decimal(target.quantity_m3) + quantity != ZERO:
        raise _validation("CORRECTION quantity must be the exact opposite of the target")

    existing_reversal = session.scalar(
        select(StockpileMovement.id).where(StockpileMovement.reversal_of_id == target.id)
    )
    if existing_reversal is not None:
        raise _conflict(
            "This movement has already been reversed",
            "MOVEMENT_ALREADY_REVERSED",
        )
    return target


def record_movement(
    session: Session,
    user: CurrentUser,
    stockpile_id: uuid.UUID,
    *,
    mode: Mode,
    payload: StockMovementCreate,
) -> StockMovement:
    """Append one movement, enforcing the non-negative stock floor under a lock."""

    resolved_mode = Mode(mode)
    stockpile = _locked_stockpile(session, stockpile_id, resolved_mode)
    now = _write_clock(resolved_mode)

    quantity = _check_movement_shape(payload)
    kind = StockpileMovementKind(payload.kind)
    target: StockpileMovement | None = None
    if kind is StockpileMovementKind.CORRECTION:
        target_id = payload.reversal_of_id
        if target_id is None:  # _check_movement_shape already rejects this
            raise _validation("CORRECTION requires reversal_of_id")
        target = _resolve_reversal_target(
            session,
            stockpile,
            resolved_mode,
            target_id,
            quantity,
        )

    # Derived inside the parent-row lock: a concurrent movement on the same
    # stockpile waits here, so the floor cannot be crossed by a lost update.
    derivation = derive_mode(session, resolved_mode)
    before_in_stock = derivation.raw_in_stock(stockpile.species_id)
    after_in_stock = before_in_stock + quantity
    if after_in_stock < ZERO:
        raise _conflict(
            "The movement would make in_stock_m3 negative",
            "INSUFFICIENT_STOCK",
        )

    movement = StockpileMovement(
        id=uuid.uuid4(),
        mode=resolved_mode,
        stockpile_id=stockpile.id,
        quantity_m3=quantity,
        kind=kind,
        reason=payload.reason,
        note=payload.note,
        reversal_of_id=payload.reversal_of_id,
        actor_id=user.id,
        created_at=now,
    )
    session.add(movement)

    after_payload: dict[str, object] = {
        "in_stock_m3": _as_float(max(ZERO, after_in_stock)),
        "movement_id": str(movement.id),
        "quantity_m3": _as_float(quantity),
        "kind": kind.value,
        "reason": payload.reason,
    }
    if target is not None:
        after_payload["reversal_of_id"] = str(target.id)
    _audit(
        session,
        user=user,
        action=(
            ACTION_CONSUMED if kind is StockpileMovementKind.PRODUCTION_USE else ACTION_CORRECTED
        ),
        stockpile_id=stockpile.id,
        before={"in_stock_m3": _as_float(max(ZERO, before_in_stock))},
        after=after_payload,
        mode=resolved_mode,
        now=now,
    )

    return _movement_out(movement, username=user.username)


def list_movements(
    session: Session,
    stockpile_id: uuid.UUID,
    *,
    mode: Mode,
    limit: int,
    offset: int,
    now: datetime,
) -> StockMovementListResponse:
    """One page of append-only history, newest first by ``(created_at, id)``."""

    resolved_mode = Mode(mode)
    exists = session.scalar(
        select(SpeciesStockpile.id).where(
            SpeciesStockpile.id == stockpile_id,
            SpeciesStockpile.mode == resolved_mode,
        )
    )
    if exists is None:
        raise NotFound("Stockpile not found")

    statement = (
        select(StockpileMovement, User.username)
        .outerjoin(User, User.id == StockpileMovement.actor_id)
        .where(
            StockpileMovement.stockpile_id == stockpile_id,
            StockpileMovement.mode == resolved_mode,
        )
        .order_by(StockpileMovement.created_at.desc(), StockpileMovement.id.desc())
        .offset(offset)
        .limit(limit + 1)
    )
    rows = session.execute(statement).all()
    has_more = len(rows) > limit
    page = rows[:limit]
    items = [_movement_out(movement, username=username) for movement, username in page]
    return StockMovementListResponse(
        generated_at=now,
        mode=resolved_mode,
        stockpile_id=stockpile_id,
        count=len(items),
        next_offset=(offset + limit) if has_more else None,
        items=items,
    )
