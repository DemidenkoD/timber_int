"""Case queue, case detail and manual investigation routes (T1-13/T1-15b).

* ``GET  /api/v1/regions/{region_id}/cases`` — region work queue (nested per
  D-34), mode-scoped (D-35, default ``LIVE``), with server-side ``status``,
  ``owner_id``, priority-range, creation-window and ``sort`` filters (T1-15b).
* ``GET  /api/v1/cases/{id}`` — case detail: the ``Case`` shape plus its
  communications, document metadata, compliance reviews and linked ids
  (T1-15b).  No document bytes and no download route.
* ``POST /api/v1/cases`` — manual investigation case with a mandatory reason;
  ``201``, status ``DETECTED``, audit actor ``USER``.

Automatic correlation is not exposed as an HTTP mutation: it is a deterministic
worker/job entry point (:func:`app.correlation.service.correlate_region`) so a
caller cannot invent cases.  Routes own the transaction boundary and supply the
explicit ``now`` used by the service.

The module-level ``router`` is auto-included by ``app.api.router``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth.dependencies import (
    ensure_region_access,
    require_roles,
)
from app.auth.permissions import CASE_OPEN, has_permission
from app.auth.types import CurrentUser
from app.core.errors import Forbidden
from app.correlation import service
from app.correlation.schemas import (
    CaseListResponse,
    CaseOut,
    ManualCaseCreate,
    OutcomeGroup,
)
from app.db.session import get_session
from app.models.cases import AcquisitionOpportunity
from app.models.enums import Mode, OpportunityStatus
from app.workflow.detail import case_detail
from app.workflow.schemas import CaseDetail
from app.workflow.service import load_case

router = APIRouter(tags=["cases"])

SessionDep = Annotated[Session, Depends(get_session)]

#: ``specs/06`` §2 grants "View case" and "Create manual case" to every
#: operational role; region scope is enforced by the service, never inferred
#: from the role (C-06).
ReadUser = Annotated[CurrentUser, Depends(require_roles("admin", "specialist", "manager"))]


#: D-65: effective case creation = role AND the per-user ``CASE_OPEN`` grant.
#: One dependency, because FastAPI keeps only the **last** ``Depends`` of an
#: ``Annotated`` parameter: nesting the role guard here means both checks run.
#: ``has_permission`` is the single predicate (``app/auth/permissions``).
def require_case_open(
    user: Annotated[CurrentUser, Depends(require_roles("admin", "specialist", "manager"))],
) -> CurrentUser:
    if not has_permission(user, CASE_OPEN):
        raise Forbidden("This action requires a permission your account does not hold")
    return user


CaseOpenUser = Annotated[CurrentUser, Depends(require_case_open)]

ModeQuery = Annotated[
    Mode,
    Query(description="LIVE or REPLAY data namespace (defaults to LIVE, D-35)"),
]

SortQuery = Annotated[
    Literal["priority_desc", "created_desc", "age_desc"],
    Query(description="Queue order: priority_desc (default), created_desc, age_desc"),
]


def _now() -> datetime:
    # The service never reads the wall clock; the route supplies the timestamp.
    return datetime.now(UTC)


@router.get(
    "/regions/{region_id}/cases",
    response_model=CaseListResponse,
    summary="Case work queue for the active region",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Region is outside the caller scope"},
        status.HTTP_404_NOT_FOUND: {"description": "Region does not exist in this mode"},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "description": "Invalid filter combination or range"
        },
    },
)
def list_region_cases(
    region_id: uuid.UUID,
    user: ReadUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
    status_filter: Annotated[
        OpportunityStatus | None,
        Query(alias="status", description="Case status filter"),
    ] = None,
    outcome_group: Annotated[
        OutcomeGroup | None,
        Query(
            description=(
                "Derived outcome group (D-64): ongoing, success or failed; a "
                "derived filter, not a status value"
            )
        ),
    ] = None,
    owner_id: Annotated[
        uuid.UUID | None,
        Query(description="Only cases owned by this user"),
    ] = None,
    priority_min: Annotated[
        float | None,
        Query(ge=0, le=100, description="Inclusive minimum priority score"),
    ] = None,
    priority_max: Annotated[
        float | None,
        Query(ge=0, le=100, description="Inclusive maximum priority score"),
    ] = None,
    sort: SortQuery = "priority_desc",
    created_after: Annotated[
        datetime | None,
        Query(description="Inclusive lower bound on created_at (UTC)"),
    ] = None,
    created_before: Annotated[
        datetime | None,
        Query(description="Exclusive upper bound on created_at (UTC)"),
    ] = None,
) -> CaseListResponse:
    region = service.resolve_region_for_user(session, user, region_id, mode=mode)
    items = service.list_cases(
        session,
        region,
        mode=mode,
        status=status_filter,
        outcome_group=outcome_group,
        owner_id=owner_id,
        priority_min=priority_min,
        priority_max=priority_max,
        sort=sort,
        created_after=created_after,
        created_before=created_before,
    )
    return CaseListResponse(
        region=service.region_ref(region),
        count=len(items),
        items=items,
    )


@router.get(
    "/cases/{id}",
    response_model=CaseDetail,
    summary="Case detail with evidence and links",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Case region is outside the caller scope"},
        status.HTTP_404_NOT_FOUND: {
            "description": "Case does not exist or is not in the requested mode"
        },
    },
)
def get_case_detail(
    id: uuid.UUID,
    user: ReadUser,
    session: SessionDep,
    mode: Annotated[
        Mode | None,
        Query(
            description=(
                "Optional LIVE/REPLAY guard: a case in the other mode is 404; "
                "omitted returns the case's own mode"
            )
        ),
    ] = None,
) -> CaseDetail:
    """The case plus its evidence and links in one flat response.

    A case id is globally unique, so the case row supplies the mode; an unknown
    id is ``404``, a known case in an out-of-scope region is ``403`` (the same
    order as the T1-15a workflow routes), and a supplied ``mode`` that does not
    match the row is ``404`` (mode isolation, C-04). All evidence arrays are
    returned in full: there is no nested paging in Phase 1.
    """

    case: AcquisitionOpportunity = load_case(session, id)
    ensure_region_access(user, case.region_id)
    return case_detail(session, case, mode=mode)


@router.post(
    "/cases",
    response_model=CaseOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a manual investigation case",
    responses={
        status.HTTP_403_FORBIDDEN: {
            "description": (
                "Region is outside the caller scope, the caller lacks an "
                "operational role, or the account does not hold CASE_OPEN (D-65)"
            )
        },
        status.HTTP_404_NOT_FOUND: {"description": "Region does not exist in LIVE mode"},
        422: {
            "description": (
                "Missing/short reason, an alert from another region or mode, "
                "a species line with no presence row in the region, a "
                "duplicate line, or a negative/over-precise volume"
            )
        },
    },
)
def create_manual_case(
    payload: ManualCaseCreate,
    user: CaseOpenUser,
    session: SessionDep,
) -> CaseOut:
    case = service.create_manual_case(session, user, payload, now=_now())
    session.commit()
    return case


__all__ = ["router"]
