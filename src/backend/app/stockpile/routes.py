"""Global stockpile HTTP surface (D-89/D-90, BR-12).

Frozen contract paths (``docs/contracts/openapi.yaml``):

* ``GET   /stockpiles`` — every ``(mode, species)`` row with the four derived
  quantities and the global totals; readable by every authenticated role.
* ``GET   /regions/{region_id}/stockpiles`` — the same rows projected to
  species + ``desired_m3`` for a region reader; the region is an access check,
  not a stock dimension.
* ``PATCH /stockpiles/{stockpile_id}`` — ADMIN/MANAGER only, global,
  last-write-wins, audited.
* ``POST  /stockpiles/{stockpile_id}/movements`` — ADMIN/MANAGER only,
  append-only consumption/reversal, audited and floor-guarded.
* ``GET   /stockpiles/{stockpile_id}/movements`` — ADMIN/MANAGER only,
  newest-first history.

The ``mode`` query defaults to ``LIVE``; every read and write is scoped to that
namespace, and a row in the other namespace is ``404`` rather than a leak. The
module-level ``router`` is auto-included by ``app.api.router``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth.dependencies import require_roles
from app.auth.types import CurrentUser
from app.db.session import get_session
from app.models.enums import Mode
from app.stockpile import service
from app.stockpile.schemas import (
    RegionStockpileListResponse,
    StockMovement,
    StockMovementCreate,
    StockMovementListResponse,
    StockpileDesiredUpdate,
    StockpileListResponse,
    StockpileRow,
)

router = APIRouter(tags=["stockpile"])

SessionDep = Annotated[Session, Depends(get_session)]
#: Read-only for every authenticated operational role; hiding the page is not
#: authorization, and reads carry no write capability.
ReadUser = Annotated[CurrentUser, Depends(require_roles("admin", "manager", "specialist"))]
#: ``D-90``: stock writes are ADMIN or MANAGER only, global and server-enforced.
WriteUser = Annotated[CurrentUser, Depends(require_roles("admin", "manager"))]

ModeQuery = Annotated[
    Mode,
    Query(description="LIVE (default) or REPLAY namespace; rows never mix (C-04)"),
]
SpeciesQuery = Annotated[uuid.UUID | None, Query(description="Narrow to one species")]
LimitQuery = Annotated[int, Query(ge=1, le=200, description="Page size (1-200)")]
OffsetQuery = Annotated[int, Query(ge=0, description="Rows to skip")]


def _now() -> datetime:
    return datetime.now(UTC)


@router.get(
    "/stockpiles",
    response_model=StockpileListResponse,
    summary="Global stockpile rows with derived quantities (D-89)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Caller holds no operational role"},
        422: {"description": "Malformed species id or mode"},
    },
)
def list_stockpiles(
    user: ReadUser,
    session: SessionDep,
    species_id: SpeciesQuery = None,
    mode: ModeQuery = Mode.LIVE,
) -> StockpileListResponse:
    return service.list_stockpiles(
        session,
        mode=mode,
        species_id=species_id,
        now=_now(),
    )


@router.get(
    "/regions/{region_id}/stockpiles",
    response_model=RegionStockpileListResponse,
    summary="Desired stock targets visible to a region reader (D-89)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Region outside the caller's scope"},
        404: {"description": "Unknown region in this mode"},
        422: {"description": "Malformed region id or mode"},
    },
)
def list_region_stockpiles(
    region_id: uuid.UUID,
    user: ReadUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> RegionStockpileListResponse:
    return service.read_region_stockpiles(
        session,
        user,
        region_id,
        mode=mode,
        now=_now(),
    )


@router.patch(
    "/stockpiles/{stockpile_id}",
    response_model=StockpileRow,
    summary="Set a species' desired stock target (D-89)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Caller is not ADMIN or MANAGER"},
        404: {"description": "Unknown stockpile in this mode; never created on demand"},
        422: {"description": "Negative or over-precision desired_m3"},
    },
)
def update_stockpile_desired(
    stockpile_id: uuid.UUID,
    payload: StockpileDesiredUpdate,
    user: WriteUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> StockpileRow:
    row = service.update_desired(
        session,
        user,
        stockpile_id,
        mode=mode,
        payload=payload,
    )
    session.commit()
    return row


@router.post(
    "/stockpiles/{stockpile_id}/movements",
    response_model=StockMovement,
    status_code=status.HTTP_201_CREATED,
    summary="Record a stock consumption or its reversal (D-90)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Caller is not ADMIN or MANAGER"},
        404: {"description": "Unknown stockpile, or a target in the other namespace"},
        409: {
            "description": (
                "INSUFFICIENT_STOCK, MOVEMENT_ALREADY_REVERSED, "
                "CORRECTION_OF_CORRECTION or REPLAY_DISABLED"
            )
        },
        422: {
            "description": (
                "Zero quantity, wrong sign for the kind, a missing/foreign "
                "reversal target or a non-exact reversal quantity"
            )
        },
    },
)
def create_stock_movement(
    stockpile_id: uuid.UUID,
    payload: StockMovementCreate,
    user: WriteUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> StockMovement:
    movement = service.record_movement(
        session,
        user,
        stockpile_id,
        mode=mode,
        payload=payload,
    )
    session.commit()
    return movement


@router.get(
    "/stockpiles/{stockpile_id}/movements",
    response_model=StockMovementListResponse,
    summary="Movement history for one stockpile (D-90)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Caller is not ADMIN or MANAGER"},
        404: {"description": "Unknown stockpile in this mode"},
        422: {"description": "Invalid limit, offset or mode"},
    },
)
def list_stock_movements(
    stockpile_id: uuid.UUID,
    user: WriteUser,
    session: SessionDep,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
    mode: ModeQuery = Mode.LIVE,
) -> StockMovementListResponse:
    return service.list_movements(
        session,
        stockpile_id,
        mode=mode,
        limit=limit,
        offset=offset,
        now=_now(),
    )


__all__ = ["router"]
