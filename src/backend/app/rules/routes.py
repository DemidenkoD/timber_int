"""``/api/v1/admin/thresholds`` — threshold inspection and append-only edits.

The module-level ``router`` is auto-included by ``app.api.router``.

Authorization (``specs/06`` §2, server-enforced; UI hiding is not
authorization):

* ``GET`` is available to ``admin`` and ``manager`` and is additionally scoped
  to the principal's region ids (403 outside scope, 404 unknown region).
* ``PUT`` is **admin only**; a manager or specialist receives 403.
* ``PUT`` rejects a ``REPLAY`` target with 409 because replay thresholds are
  seed-owned (ADR-0010 §3, AC-17).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth.dependencies import require_roles
from app.auth.types import CurrentUser
from app.db.session import get_session
from app.models.enums import Mode

from . import service
from .schemas import ThresholdCreate, ThresholdListOut, ThresholdOut

router = APIRouter(tags=["rules"])

SessionDep = Annotated[Session, Depends(get_session)]
AdminUser = Annotated[CurrentUser, Depends(require_roles("admin"))]
ManagerUser = Annotated[CurrentUser, Depends(require_roles("admin", "manager"))]

RegionQuery = Annotated[uuid.UUID, Query(description="Region whose thresholds to inspect")]
ModeQuery = Annotated[Mode, Query(description="LIVE or REPLAY threshold namespace")]
AsOfQuery = Annotated[
    datetime | None,
    Query(
        description=(
            "Resolution instant (UTC). Defaults to now at the API edge; REPLAY "
            "callers pass the scenario clock."
        )
    ),
]
HistoryQuery = Annotated[
    bool,
    Query(description="Include every version, including future and disabled rows"),
]


@router.get(
    "/admin/thresholds",
    response_model=ThresholdListOut,
    summary="Effective rule thresholds, coverage and append-only history",
    responses={
        403: {"description": "Region outside the caller's scope"},
        404: {"description": "Unknown region"},
        422: {"description": "Invalid mode or as_of instant"},
    },
)
def list_thresholds(
    user: ManagerUser,
    session: SessionDep,
    region_id: RegionQuery,
    mode: ModeQuery = Mode.LIVE,
    as_of: AsOfQuery = None,
    include_history: HistoryQuery = False,
) -> ThresholdListOut:
    return service.get_thresholds(
        session,
        user,
        region_id=region_id,
        mode=mode,
        as_of=as_of,
        include_history=include_history,
    )


@router.put(
    "/admin/thresholds",
    response_model=ThresholdOut,
    summary="Insert the next threshold version (admin only)",
    responses={
        403: {"description": "Caller is not an administrator or is outside region scope"},
        404: {"description": "Unknown region"},
        409: {"description": "REPLAY target or duplicate version race"},
        422: {"description": "Invalid rule payload"},
    },
)
def create_threshold(
    payload: ThresholdCreate,
    admin: AdminUser,
    session: SessionDep,
) -> ThresholdOut:
    return service.create_threshold(session, admin, payload)


__all__ = ["router"]
