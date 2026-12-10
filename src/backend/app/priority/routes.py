"""``/admin/priority-weights`` and the nested contractor shortlist.

Authorization (``specs/06`` §2, ADR-0014 §6):

* ``GET``/``PUT /admin/priority-weights`` are **admin only**; both the published
  contract ("admin only") and ADR-0014 §6 agree on this.
* The shortlist route lives in :mod:`app.shortlist.routes` and is included here
  because ``app.api.router`` already discovers this module; no central router
  edit is needed.

``app.api.router`` auto-includes the module-level ``router``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth.dependencies import require_roles
from app.auth.types import CurrentUser
from app.db.session import get_session
from app.models.enums import Mode
from app.shortlist.routes import router as shortlist_router

from . import service
from .schemas import PriorityWeightsState, PriorityWeightsUpdate, PriorityWeightsVersion

router = APIRouter(tags=["priority"])

SessionDep = Annotated[Session, Depends(get_session)]
AdminUser = Annotated[CurrentUser, Depends(require_roles("admin"))]
ModeQuery = Annotated[
    Mode,
    Query(description="LIVE or REPLAY weight namespace (REPLAY is seed-owned)"),
]


def _now() -> datetime:
    # The service never reads the wall clock; the route supplies the instant.
    return datetime.now(UTC)


@router.get(
    "/admin/priority-weights",
    response_model=PriorityWeightsState,
    summary="Current and historical priority weight versions (admin only)",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Caller is not an administrator"},
    },
)
def get_priority_weights(
    admin: AdminUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> PriorityWeightsState:
    return service.get_state(session, mode=mode, as_of=_now())


@router.put(
    "/admin/priority-weights",
    response_model=PriorityWeightsVersion,
    status_code=status.HTTP_201_CREATED,
    summary="Publish a new priority weight version (admin only, audited)",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "Caller is not an administrator"},
        status.HTTP_409_CONFLICT: {
            "description": (
                "REPLAY configuration is immutable, effective_from precedes the "
                "latest version, or a concurrent write won the version race"
            )
        },
        422: {"description": "Weight outside 0…1, finer than 0.001, or a sum outside 1.0 ± 0.001"},
    },
)
def create_priority_weights(
    payload: PriorityWeightsUpdate,
    admin: AdminUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> PriorityWeightsVersion:
    return service.create_version(session, admin, payload, mode=mode, now=_now())


# The shortlist is a separate read-only module but shares this discovered router.
router.include_router(shortlist_router)


__all__ = ["router"]
