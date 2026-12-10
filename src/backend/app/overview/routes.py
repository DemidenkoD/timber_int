"""``/overview/*`` — read-only global reporting API (T1-33, D-60).

Five ``GET`` operations; there is deliberately no ``POST``/``PUT``/``PATCH``/
``DELETE`` under ``/overview`` (a write is ``405`` from the router, ADR-0019
§2.3). Authorization is a reporting role (admin/specialist/manager); region
scope is intersected inside every query, never by trusting a client value.

v0.3 (D-89/D-93) replaces the order-ledger block with the global stockpile
roll-up and removes ``GET /overview/orders``. Contractor reads take a generic
``since``/``until`` window instead of an order period.

The module-level ``router`` is auto-included by ``app.api.router``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth.dependencies import require_roles
from app.auth.types import CurrentUser
from app.db.session import get_session
from app.models.enums import ApprovalStatus, Mode
from app.overview import service
from app.overview.schemas import (
    OutcomeGroup,
    OverviewCasesResponse,
    OverviewContractorDetailResponse,
    OverviewContractorsResponse,
    OverviewRegionsResponse,
    OverviewResponse,
)

router = APIRouter(tags=["overview"])

SessionDep = Annotated[Session, Depends(get_session)]

#: ``specs/06`` §2 grants global reporting reads to all three operational roles;
#: a caller with no reporting role is ``403`` (ADR-0019 §2.1.6).
ReportUser = Annotated[CurrentUser, Depends(require_roles("admin", "specialist", "manager"))]

ModeQuery = Annotated[
    Mode,
    Query(
        description=(
            "Data namespace; defaults to LIVE (D-35). REPLAY returns only replay "
            "rows and never mixes with LIVE (C-04)."
        )
    ),
]
RegionQuery = Annotated[
    uuid.UUID | None,
    Query(description="Optional narrowing filter, intersected with the caller's scope"),
]
AsOfQuery = Annotated[
    datetime | None,
    Query(description="Reference instant for the report envelope"),
]
SinceQuery = Annotated[
    datetime | None,
    Query(description="Inclusive lower bound on the case close instant"),
]
UntilQuery = Annotated[
    datetime | None,
    Query(description="Exclusive upper bound on the case close instant"),
]
PageQuery = Annotated[int, Query(ge=1, description="1-based page number")]
PageSizeQuery = Annotated[int, Query(ge=1, le=100, description="Rows per page")]


@router.get(
    "/overview/overview",
    response_model=OverviewResponse,
    summary="Portfolio KPIs and the global stockpile block (D-60, D-89)",
    responses={status.HTTP_403_FORBIDDEN: {"description": "No reporting role"}},
)
def get_overview(
    user: ReportUser,
    session: SessionDep,
    as_of: AsOfQuery = None,
    region_id: RegionQuery = None,
    mode: ModeQuery = Mode.LIVE,
) -> OverviewResponse:
    return service.build_overview(
        session,
        user,
        mode=mode,
        as_of=as_of,
        requested_region_id=region_id,
    )


@router.get(
    "/overview/regions",
    response_model=OverviewRegionsResponse,
    summary="Per-region activity and success (D-60)",
    responses={status.HTTP_403_FORBIDDEN: {"description": "No reporting role"}},
)
def get_regions_overview(
    user: ReportUser,
    session: SessionDep,
    as_of: AsOfQuery = None,
    region_id: RegionQuery = None,
    mode: ModeQuery = Mode.LIVE,
) -> OverviewRegionsResponse:
    return service.build_regions(
        session,
        user,
        mode=mode,
        as_of=as_of,
        requested_region_id=region_id,
    )


@router.get(
    "/overview/cases",
    response_model=OverviewCasesResponse,
    summary="Global case list grouped by derived outcome (D-60, D-64)",
    responses={status.HTTP_403_FORBIDDEN: {"description": "No reporting role"}},
)
def get_cases_overview(
    user: ReportUser,
    session: SessionDep,
    outcome_group: Annotated[
        OutcomeGroup, Query(description="Derived outcome group; defaults to ongoing")
    ] = "ongoing",
    region_id: RegionQuery = None,
    species_id: Annotated[
        uuid.UUID | None,
        Query(description="Only cases with a species line for this species"),
    ] = None,
    page: PageQuery = 1,
    page_size: PageSizeQuery = 25,
    mode: ModeQuery = Mode.LIVE,
) -> OverviewCasesResponse:
    return service.build_cases(
        session,
        user,
        mode=mode,
        outcome_group=outcome_group,
        page=page,
        page_size=page_size,
        species_id=species_id,
        requested_region_id=region_id,
    )


@router.get(
    "/overview/contractors",
    response_model=OverviewContractorsResponse,
    summary="Contractors with derived acquisition history (D-60, D-64)",
    responses={status.HTTP_403_FORBIDDEN: {"description": "No reporting role"}},
)
def get_contractors_overview(
    user: ReportUser,
    session: SessionDep,
    since: SinceQuery = None,
    until: UntilQuery = None,
    region_id: RegionQuery = None,
    approval_status: Annotated[
        ApprovalStatus | None, Query(description="Filter by approval status")
    ] = None,
    q: Annotated[str | None, Query(description="Name search")] = None,
    page: PageQuery = 1,
    page_size: PageSizeQuery = 25,
    mode: ModeQuery = Mode.LIVE,
) -> OverviewContractorsResponse:
    return service.build_contractors(
        session,
        user,
        mode=mode,
        since=since,
        until=until,
        approval_status=approval_status,
        q=q,
        page=page,
        page_size=page_size,
        requested_region_id=region_id,
    )


@router.get(
    "/overview/contractors/{contractor_id}",
    response_model=OverviewContractorDetailResponse,
    summary="One contractor's derived acquisition history (D-60, D-64)",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "No reporting role"},
        status.HTTP_404_NOT_FOUND: {
            "description": "Unknown or other-mode contractor, or none in scope"
        },
    },
)
def get_contractor_overview(
    contractor_id: uuid.UUID,
    user: ReportUser,
    session: SessionDep,
    since: SinceQuery = None,
    until: UntilQuery = None,
    region_id: RegionQuery = None,
    page: PageQuery = 1,
    page_size: Annotated[int, Query(ge=1, le=50, description="Rows per page")] = 10,
    mode: ModeQuery = Mode.LIVE,
) -> OverviewContractorDetailResponse:
    return service.build_contractor_detail(
        session,
        user,
        contractor_id,
        mode=mode,
        since=since,
        until=until,
        page=page,
        page_size=page_size,
        requested_region_id=region_id,
    )


__all__ = ["router"]
