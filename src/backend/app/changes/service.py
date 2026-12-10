"""Global change-log read model (``GET /changes``, D-94).

One row per ``AuditLog`` domain change, newest first with a deterministic
``id`` tie-break. The read is deliberately the *global* family named by D-94:

* there is no region derivation, region join or region intersection — a
  manager sees every domain change, including changes outside their own
  region scope;
* authentication/session events (every ``auth.*`` action) are excluded in the
  query, before ``offset``/``limit``, so a page's ``count`` and ``next_offset``
  describe domain rows only;
* ``mode`` is always applied (defaults to ``LIVE``); LIVE and REPLAY never mix
  (C-04, BR-10).

The actor username is hydrated with one outer join on ``users`` — never one
query per row — and is null for a ``SYSTEM`` or ``AI`` actor. ``before`` and
``after`` are the stored snapshots and are never re-derived from current state.

Read-only: nothing here writes, updates or deletes an audit row.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.types import CurrentUser
from app.changes.schemas import (
    AuditActor,
    ChangeEntity,
    ChangeListResponse,
    ChangeRow,
)
from app.core.errors import Forbidden
from app.models.enums import ActorType, Mode
from app.models.system import AuditLog, User

#: Every action under this namespace is an authentication/session event and is
#: excluded from the change log before paging (D-94).
AUTH_ACTION_PREFIX = "auth."


class ChangeRangeError(ValueError):
    """Raised when ``since`` is later than ``until`` (the route maps it to 422)."""


def _utc(value: datetime | None) -> datetime | None:
    """Normalise a timestamp to UTC; a naive value is interpreted as UTC."""

    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_range(
    since: datetime | None, until: datetime | None
) -> tuple[datetime | None, datetime | None]:
    """Mirror ``GET /admin/audit``: only ``since > until`` is a 422.

    Equal bounds are accepted and describe an empty window (the lower bound is
    inclusive and the upper bound is exclusive), exactly like the audit read.
    """

    start = _utc(since)
    end = _utc(until)
    if start is not None and end is not None and start > end:
        raise ChangeRangeError("since must not be later than until")
    return start, end


def _change_row(entry: AuditLog, username: str | None) -> ChangeRow:
    """Map one ``AuditLog`` row to the frozen ``ChangeRow`` shape."""

    actor_type = ActorType(entry.actor_type)
    return ChangeRow(
        id=entry.id,
        created_at=_utc(entry.created_at) or entry.created_at,
        mode=Mode(entry.mode),
        actor=AuditActor(
            type=actor_type,
            id=entry.actor_id,
            # Only a USER actor has a user row; SYSTEM/AI are always null.
            username=username if actor_type == ActorType.USER else None,
        ),
        action=entry.action,
        entity=ChangeEntity(type=entry.entity_type, id=entry.entity_id),
        before=entry.before,
        after=entry.after,
    )


def read_changes(
    session: Session,
    *,
    user: CurrentUser,
    action: str | None = None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    mode: Mode = Mode.LIVE,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
    now: datetime,
) -> ChangeListResponse:
    """Return one global, mode-scoped page ordered by ``created_at desc, id desc``."""

    # Defence in depth: the route guard is authoritative, but a direct service
    # call must not widen the read family either (C-06, D-94).
    if not user.has_role("admin", "manager"):
        raise Forbidden("Your role does not permit this action")

    start, end = _validate_range(since, until)

    statement = (
        select(AuditLog, User.username.label("actor_username"))
        .outerjoin(User, User.id == AuditLog.actor_id)
        # Namespace-scoped like every read: there is no "both modes" value.
        .where(AuditLog.mode == mode)
        # D-94: auth/session events are excluded before paging, so the page
        # count and next_offset describe domain rows only.
        .where(AuditLog.action.not_like(f"{AUTH_ACTION_PREFIX}%"))
    )

    if action is not None:
        statement = statement.where(AuditLog.action == action)
    if entity_type is not None:
        statement = statement.where(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        statement = statement.where(AuditLog.entity_id == entity_id)
    if start is not None:
        statement = statement.where(AuditLog.created_at >= start)
    if end is not None:
        statement = statement.where(AuditLog.created_at < end)

    statement = (
        statement.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset(offset)
        .limit(limit + 1)
    )
    rows = session.execute(statement).all()
    has_more = len(rows) > limit
    page = rows[:limit]

    items = [_change_row(entry, username) for entry, username in page]
    return ChangeListResponse(
        generated_at=_utc(now) or now,
        mode=mode,
        count=len(items),
        next_offset=(offset + limit) if has_more else None,
        items=items,
    )


__all__ = ["AUTH_ACTION_PREFIX", "ChangeRangeError", "read_changes"]
