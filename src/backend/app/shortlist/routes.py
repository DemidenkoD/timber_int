"""``GET /regions/{region_id}/cases/{case_id}/shortlist`` (P1-12).

Read-only and region-scoped.  ``ADMIN`` may read any region; ``SPECIALIST`` and
``MANAGER`` are scoped to the case region.  The route is registered through
``app.priority.routes`` (discovered by ``app.api.router``) so no central router
edit is needed.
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

from . import service
from .schemas import ShortlistResponse

router = APIRouter(tags=["shortlist"])

SessionDep = Annotated[Session, Depends(get_session)]
ReadUser = Annotated[CurrentUser, Depends(require_roles("admin", "specialist", "manager"))]
ModeQuery = Annotated[
    Mode,
    Query(description="LIVE or REPLAY data namespace (defaults to LIVE, D-35)"),
]


def _now() -> datetime:
    # The service never reads the wall clock; the route supplies the instant.
    return datetime.now(UTC)


@router.get(
    "/regions/{region_id}/cases/{case_id}/shortlist",
    response_model=ShortlistResponse,
    summary="Explainable contractor shortlist for one case (read-only)",
    responses={
        status.HTTP_403_FORBIDDEN: {
            "description": "Caller lacks ADMIN/SPECIALIST/MANAGER or is outside the region scope"
        },
        status.HTTP_404_NOT_FOUND: {
            "description": "Unknown region, unknown case, or a case in another region"
        },
    },
)
def get_shortlist(
    region_id: uuid.UUID,
    case_id: uuid.UUID,
    user: ReadUser,
    session: SessionDep,
    mode: ModeQuery = Mode.LIVE,
) -> ShortlistResponse:
    return service.get_shortlist(
        session,
        user,
        region_id=region_id,
        case_id=case_id,
        mode=mode,
        now=_now(),
    )


__all__ = ["router"]
