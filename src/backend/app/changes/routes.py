"""``GET /changes`` — the global ADMIN/MANAGER change log (D-94).

This is a separate read family from ``GET /admin/audit``. It is global by
design: there is no region derivation, filter or intersection, and a manager
sees domain changes outside their own region scope. ``ADMIN`` and ``MANAGER``
are allowed; a ``SPECIALIST`` is 403 here even though ``/admin/audit`` is
readable to a specialist (D-52/D-94).

Authentication/session events (``auth.*``) are excluded by the service before
paging. The read is mode-scoped (defaults to ``LIVE``) and strictly read-only.

The module-level ``router`` is auto-included by ``app.api.router``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth.dependencies import require_roles
from app.auth.types import CurrentUser
from app.changes import service
from app.changes.schemas import ChangeListResponse
from app.core.errors import AppError
from app.db.session import get_session
from app.models.enums import Mode

router = APIRouter(tags=["changes"])

SessionDep = Annotated[Session, Depends(get_session)]
#: Global change log: ADMIN or MANAGER only (D-94); a SPECIALIST is 403.
ChangeReader = Annotated[CurrentUser, Depends(require_roles("admin", "manager"))]

EntityTypeQuery = Annotated[
    str | None,
    Query(max_length=64, description="Exact audit entity type filter"),
]
EntityIdQuery = Annotated[uuid.UUID | None, Query(description="Entity id filter")]
ActionQuery = Annotated[
    str | None,
    Query(max_length=64, description="Exact audit action filter"),
]
ModeQuery = Annotated[
    Mode,
    Query(description="LIVE or REPLAY data namespace (defaults to LIVE, D-35)"),
]
SinceQuery = Annotated[
    datetime | None,
    Query(description="Inclusive lower bound on created_at (UTC)"),
]
UntilQuery = Annotated[
    datetime | None,
    Query(description="Exclusive upper bound on created_at (UTC)"),
]
LimitQuery = Annotated[int, Query(ge=1, le=200, description="Page size (1-200)")]
OffsetQuery = Annotated[int, Query(ge=0, description="Rows to skip")]


def _now() -> datetime:
    return datetime.now(UTC)


@router.get(
    "/changes",
    response_model=ChangeListResponse,
    summary="Global change log (admin or manager only, D-94)",
    responses={
        403: {"description": "Caller is not an admin or manager"},
        422: {"description": "Invalid time range or filter value"},
        200: {
            "description": (
                "One global, mode-scoped page of domain changes. Authentication "
                "and session events are excluded before paging. `count` is the "
                "number of rows in this page, not the total number of matching "
                "rows. An empty page does not imply that no action occurred."
            )
        },
    },
)
def read_changes(
    user: ChangeReader,
    session: SessionDep,
    entity_type: EntityTypeQuery = None,
    entity_id: EntityIdQuery = None,
    action: ActionQuery = None,
    since: SinceQuery = None,
    until: UntilQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
    mode: ModeQuery = Mode.LIVE,
) -> ChangeListResponse:
    now = _now()
    try:
        return service.read_changes(
            session,
            user=user,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            mode=mode,
            since=since,
            until=until,
            limit=limit,
            offset=offset,
            now=now,
        )
    except service.ChangeRangeError as exc:
        raise AppError(str(exc), code="VALIDATION_ERROR", status_code=422) from exc


__all__ = ["router"]
