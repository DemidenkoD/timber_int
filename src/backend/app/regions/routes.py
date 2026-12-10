"""``/api/v1/regions`` read API and ``/admin`` region/point CRUD (P1-02, P1-15).

Includes the stored-forecast read used by the map time selector (T1-06b).

The module-level ``router`` is auto-included by ``app.api.router``.

Authorization:

* reads require an authenticated principal and are scoped server-side to the
  principal's region ids (``"*"`` means all regions);
* mutations require the ``admin`` role (``specs/06`` §2: "Create/edit region,
  point, threshold, schedule" is admin-only). UI hiding is never authorization.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth.dependencies import require_roles
from app.auth.types import CurrentUser
from app.db.session import get_session
from app.models.enums import Mode
from app.regions import repository, service
from app.regions.schemas import (
    ForecastAt,
    ForecastResponse,
    PointCreate,
    PointOut,
    PointPatch,
    RegionCreate,
    RegionOut,
    RegionPatch,
)

router = APIRouter(tags=["regions"])

SessionDep = Annotated[Session, Depends(get_session)]
# Reads are available to every role named in the RBAC matrix (Admin, Specialist,
# Manager); an authenticated account with no role is denied. Records are still
# filtered by region scope in the query.
ReadUser = Annotated[CurrentUser, Depends(require_roles("admin", "specialist", "manager"))]
AdminUser = Annotated[CurrentUser, Depends(require_roles("admin"))]
ModeQuery = Annotated[Mode, Query(description="LIVE or REPLAY data namespace")]


@router.get(
    "/regions",
    response_model=list[RegionOut],
    summary="Regions the caller may access",
)
def list_regions(
    user: ReadUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> list[RegionOut]:
    """List only the regions inside the caller's server-enforced scope.

    A scoped principal with an empty scope receives an empty list, never every
    region. ``geometry`` is a broad operational approximation and is labelled.
    """

    return repository.list_regions(session, user, mode)


@router.get(
    "/regions/{region_id}",
    response_model=RegionOut,
    summary="One region the caller may access",
    responses={
        403: {"description": "Region outside the caller's scope"},
        404: {"description": "Unknown region in this mode"},
    },
)
def get_region(
    region_id: uuid.UUID,
    user: ReadUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> RegionOut:
    return repository.get_region(session, user, region_id, mode)


@router.get(
    "/regions/{region_id}/points",
    response_model=list[PointOut],
    summary="Monitoring points with data-freshness metadata",
    responses={
        403: {"description": "Region outside the caller's scope"},
        404: {"description": "Unknown region in this mode"},
    },
)
def list_points(
    region_id: uuid.UUID,
    user: ReadUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> list[PointOut]:
    """Coordinates plus freshness only — never invented weather values."""

    return repository.list_points(session, user, region_id, mode)


@router.get(
    "/regions/{region_id}/weather/forecast",
    response_model=ForecastResponse,
    summary="Stored hourly forecast for a region at a selected UTC hour",
    responses={
        403: {"description": "Region outside the caller's scope"},
        404: {"description": "Unknown region in this mode"},
    },
)
def get_forecast(
    region_id: uuid.UUID,
    user: ReadUser,
    session: SessionDep,
    at: Annotated[
        ForecastAt,
        Query(description="Selected hour: now, +24h, +48h or +72h"),
    ] = "now",
    mode: ModeQuery = Mode.LIVE,
) -> ForecastResponse:
    """Read stored forecast rows for one region and one selected hour.

    Read-only: the response is built from already-ingested ``WeatherForecast``
    rows, so this route makes no provider call and never triggers a refresh.
    The contract publishes a ``502`` for this path for symmetry with other
    provider-backed reads; it is never emitted here.

    Every active monitoring point of the region is returned, ordered by name. A
    point without a row for the selected hour is an explicit ``NO_DATA``
    point (null values and provenance, ``freshness="UNKNOWN"``), not a
    fabricated zero and not an omitted entry (C-16). ``at=now`` selects the row
    covering the current instant; the horizons select the row whose
    ``valid_from`` equals the target UTC hour, with no nearest-row fallback.
    """

    return repository.get_forecast(session, user, region_id, mode, at)


@router.post(
    "/admin/regions",
    response_model=RegionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a region (admin only)",
    responses={
        403: {"description": "Caller is not an administrator"},
        409: {"description": "Region code already exists in this mode"},
        422: {"description": "Invalid geometry or payload"},
    },
)
def create_region(
    payload: RegionCreate,
    admin: AdminUser,
    session: SessionDep,
) -> RegionOut:
    return service.create_region(session, admin, payload)


@router.patch(
    "/admin/regions/{region_id}",
    response_model=RegionOut,
    summary="Edit region metadata, active flag or geometry (admin only)",
    responses={
        403: {"description": "Caller is not an administrator"},
        404: {"description": "Unknown region"},
        409: {"description": "Duplicate code or seed-owned replay region"},
        422: {"description": "Invalid geometry or payload"},
    },
)
def update_region(
    region_id: uuid.UUID,
    payload: RegionPatch,
    admin: AdminUser,
    session: SessionDep,
) -> RegionOut:
    return service.update_region(session, admin, region_id, payload)


@router.post(
    "/admin/regions/{region_id}/points",
    response_model=PointOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a monitoring point (admin only)",
    responses={
        403: {"description": "Caller is not an administrator"},
        404: {"description": "Unknown region"},
        409: {"description": "Point name already exists in the region"},
    },
)
def create_point(
    region_id: uuid.UUID,
    payload: PointCreate,
    admin: AdminUser,
    session: SessionDep,
) -> PointOut:
    return service.create_point(session, admin, region_id, payload)


@router.patch(
    "/admin/points/{point_id}",
    response_model=PointOut,
    summary="Edit a monitoring point (admin only)",
    responses={
        403: {"description": "Caller is not an administrator"},
        404: {"description": "Unknown point"},
        409: {"description": "Duplicate point name or seed-owned replay point"},
    },
)
def update_point(
    point_id: uuid.UUID,
    payload: PointPatch,
    admin: AdminUser,
    session: SessionDep,
) -> PointOut:
    return service.update_point(session, admin, point_id, payload)


__all__ = ["router"]
