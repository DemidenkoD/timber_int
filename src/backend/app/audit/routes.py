"""Admin read surfaces: ``GET /admin/audit`` and ``GET /admin/integrations``.

Audit read follows the ``docs/specs/06`` §2 matrix ("View audit trail |
A | S (own cases) | S (regions)"): ``admin``, ``manager`` and ``specialist``
may call it, and the query itself is scoped (see :mod:`app.audit.service`):

* manager — only rows whose derived region is in the principal's scope; a row
  with no derivable region is invisible (fail closed);
* specialist — only case rows for cases the principal owns;
* admin — every row.

Provider and integration health stays **admin-only** (``/admin/integrations``
is an administrative surface and specs/06 grants no other role).

Reads are strictly read-only: no audit row is updated or rewritten by these
endpoints.  Audit reads are namespace-scoped like every other read: ``mode``
defaults to ``LIVE`` (D-35), and there is no "both namespaces" value — LIVE and
REPLAY records never appear together (C-04, BR-10).  ``region_id`` stays
derived and mode-aware.

The module-level ``router`` is auto-included by ``app.api.router``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.audit import health, service
from app.audit.schemas import AuditPage, IntegrationHealth
from app.auth.dependencies import require_roles
from app.auth.types import CurrentUser
from app.core.errors import AppError
from app.db.session import get_session
from app.models.enums import ActorType, Mode

router = APIRouter(tags=["admin"])

SessionDep = Annotated[Session, Depends(get_session)]
#: View audit trail: Admin (all), Manager (regions), Specialist (own cases).
AuditUser = Annotated[CurrentUser, Depends(require_roles("admin", "manager", "specialist"))]
#: Integration/provider health has no non-admin grant in specs/06 §2.
AdminUser = Annotated[CurrentUser, Depends(require_roles("admin"))]

ActionQuery = Annotated[str | None, Query(description="Exact audit action filter")]
ActorTypeQuery = Annotated[ActorType | None, Query(description="USER, SYSTEM or AI")]
ActorIdQuery = Annotated[uuid.UUID | None, Query(description="Acting user id")]
EntityTypeQuery = Annotated[str | None, Query(description="Exact entity type filter")]
EntityIdQuery = Annotated[uuid.UUID | None, Query(description="Entity id filter")]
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
RegionQuery = Annotated[
    uuid.UUID | None,
    Query(description="Derived region filter; underivable rows are excluded"),
]
LimitQuery = Annotated[int, Query(ge=1, le=200, description="Page size (1-200)")]
OffsetQuery = Annotated[int, Query(ge=0, description="Rows to skip")]


def _now() -> datetime:
    return datetime.now(UTC)


@router.get(
    "/admin/audit",
    response_model=AuditPage,
    summary="Append-only audit log (admin, manager or specialist)",
    responses={
        403: {"description": "Caller has no admin, manager or specialist role"},
        422: {"description": "Invalid time range or filter value"},
        200: {
            "description": (
                "One namespace-scoped, visibility-scoped page. `count` is the "
                "number of rows in this page, not the total number of matching "
                "rows. Out-of-scope rows are absent, never a 403."
            )
        },
    },
)
def read_audit(
    user: AuditUser,
    session: SessionDep,
    action: ActionQuery = None,
    actor_type: ActorTypeQuery = None,
    actor_id: ActorIdQuery = None,
    entity_type: EntityTypeQuery = None,
    entity_id: EntityIdQuery = None,
    mode: ModeQuery = Mode.LIVE,
    since: SinceQuery = None,
    until: UntilQuery = None,
    region_id: RegionQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> AuditPage:
    now = _now()
    try:
        return service.read_audit(
            session,
            user=user,
            action=action,
            actor_type=actor_type,
            actor_id=actor_id,
            entity_type=entity_type,
            entity_id=entity_id,
            mode=mode,
            since=since,
            until=until,
            region_id=region_id,
            limit=limit,
            offset=offset,
            now=now,
        )
    except service.AuditRangeError as exc:
        raise AppError(str(exc), code="VALIDATION_ERROR", status_code=422) from exc


@router.get(
    "/admin/integrations",
    response_model=IntegrationHealth,
    summary="Integration and provider health (admin only)",
    responses={403: {"description": "Caller is not an administrator"}},
)
def read_integrations(
    admin: AdminUser,
    session: SessionDep,
    mode: Mode = Mode.LIVE,
) -> IntegrationHealth:
    del admin  # authorization only
    return health.read_integration_health(session, mode=mode, now=_now())


__all__ = ["router"]
