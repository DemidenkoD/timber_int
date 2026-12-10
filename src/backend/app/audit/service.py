"""Append-only audit read model (P1-15, BR-09, AC-09).

The query is read-only: it never updates, deletes or rewrites an audit row and
never touches ``before``/``after``.  ``region_id`` is *derived*:

* ``entity_type = "case"``   → the case's ``region_id`` (same mode; the join is
  mode-aware so LIVE and REPLAY never mix);
* ``entity_type = "region"`` → the region row's id, joined on ``(id, mode)`` so
  a LIVE page can never surface a REPLAY region id (and vice versa);
* anything else               → null.

A ``region_id`` filter therefore matches only rows with that derived value;
rows with no derivable region are excluded from a region-filtered query.  This
is deliberate: an audit row about a user or a threshold does not belong to a
region and must not be attributed to one.

Read visibility follows the ``docs/specs/06`` §2 matrix ("View audit trail |
A | S (own cases) | S (regions)") and is enforced in the query, not only in the
route guard:

* ``admin``      → every row in the namespace;
* ``manager``    → only rows whose *derived* region is in the principal's
  scope.  A row with no derivable region (auth, threshold, export, …) is
  invisible: fail closed, never "unknown region = all regions";
* ``specialist`` → only rows for cases they own (``entity_type = "case"`` and
  the case's ``owner_id = principal.id``).  Non-case entity types are not
  visible to a specialist.

A principal holding both ``manager`` and ``specialist`` receives the union of
the two grants; ``admin`` dominates.  A caller with none of the three roles is
``403`` even if the service is called directly.

The read is namespace-scoped: ``mode`` defaults to ``LIVE`` and is always
applied, so a page can never contain both LIVE and REPLAY rows (C-04, BR-10,
D-35).  ``now`` is a required keyword: the read model never reads the wall
clock, so ``generated_at`` is reproducible (C-16).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import and_, case, or_, select
from sqlalchemy.orm import Session, aliased

from app.audit.schemas import AuditPage, AuditRow
from app.auth.types import CurrentUser
from app.core.errors import Forbidden
from app.models.cases import AcquisitionOpportunity
from app.models.enums import ActorType, Mode
from app.models.reference import Region
from app.models.system import AuditLog, User


class AuditRangeError(ValueError):
    """Raised when ``since`` is later than ``until`` (route maps it to ``422``)."""


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_range(
    since: datetime | None, until: datetime | None
) -> tuple[datetime | None, datetime | None]:
    start = _utc(since)
    end = _utc(until)
    if start is not None and end is not None and start > end:
        raise AuditRangeError("since must not be later than until")
    return start, end


def _scope_uuids(scope: frozenset[str]) -> list[uuid.UUID]:
    """Parse the principal's region scope; a malformed entry grants nothing."""

    ids: list[uuid.UUID] = []
    for value in scope:
        try:
            ids.append(uuid.UUID(str(value)))
        except (ValueError, TypeError):
            continue
    return ids


def _region_expression():
    """SQL expression for the derived region (see module docstring)."""

    case_row = aliased(AcquisitionOpportunity)
    region_row = aliased(Region)
    region_expr = case(
        (AuditLog.entity_type == "case", case_row.region_id),
        (AuditLog.entity_type == "region", region_row.id),
        else_=None,
    )
    return case_row, region_row, region_expr


def _visibility_predicate(
    user: CurrentUser,
    *,
    case_row,
    region_expr,
):
    """SQL predicate restricting the page to rows ``user`` may read.

    ``None`` means "no restriction" (``admin``).  Roles are the exact stored
    list (D-24): there is no implicit inheritance, only the union of the
    grants actually held.
    """

    if user.has_role("admin"):
        return None

    clauses = []
    if user.has_role("manager"):
        scope = user.region_scope
        if scope is None:
            # ``"*"`` means every region, but an underivable row is in none.
            clauses.append(region_expr.is_not(None))
        else:
            clauses.append(region_expr.in_(_scope_uuids(scope)))

    if user.has_role("specialist"):
        clauses.append(and_(AuditLog.entity_type == "case", case_row.owner_id == user.id))

    if not clauses:
        raise Forbidden("Your role does not permit this action")
    return or_(*clauses)


def read_audit(
    session: Session,
    *,
    user: CurrentUser,
    action: str | None = None,
    actor_type: ActorType | None = None,
    actor_id: uuid.UUID | None = None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    mode: Mode = Mode.LIVE,
    since: datetime | None = None,
    until: datetime | None = None,
    region_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
    now: datetime,
) -> AuditPage:
    """Return one visibility-scoped page ordered by ``created_at desc, id desc``."""

    start, end = _validate_range(since, until)
    case_row, region_row, region_expr = _region_expression()

    statement = (
        select(
            AuditLog,
            User.username.label("actor_username"),
            region_expr.label("derived_region_id"),
        )
        .outerjoin(User, User.id == AuditLog.actor_id)
        .outerjoin(
            case_row,
            and_(case_row.id == AuditLog.entity_id, case_row.mode == AuditLog.mode),
        )
        .outerjoin(
            region_row,
            and_(region_row.id == AuditLog.entity_id, region_row.mode == AuditLog.mode),
        )
    )

    if action is not None:
        statement = statement.where(AuditLog.action == action)
    if actor_type is not None:
        statement = statement.where(AuditLog.actor_type == actor_type)
    if actor_id is not None:
        statement = statement.where(AuditLog.actor_id == actor_id)
    if entity_type is not None:
        statement = statement.where(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        statement = statement.where(AuditLog.entity_id == entity_id)
    # Always namespace-scoped: there is no "both namespaces" value (C-04).
    statement = statement.where(AuditLog.mode == mode)
    if start is not None:
        statement = statement.where(AuditLog.created_at >= start)
    if end is not None:
        statement = statement.where(AuditLog.created_at < end)
    if region_id is not None:
        # Rows whose region cannot be derived are excluded by this predicate.
        statement = statement.where(region_expr == region_id)

    visibility = _visibility_predicate(user, case_row=case_row, region_expr=region_expr)
    if visibility is not None:
        statement = statement.where(visibility)

    statement = (
        statement.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset(offset)
        .limit(limit + 1)
    )
    rows = session.execute(statement).all()
    has_more = len(rows) > limit
    page = rows[:limit]

    items = [
        AuditRow(
            id=entry.id,
            created_at=_utc(entry.created_at) or entry.created_at,
            actor_type=ActorType(entry.actor_type),
            actor_id=entry.actor_id,
            actor_username=username,
            action=entry.action,
            entity_type=entry.entity_type,
            entity_id=entry.entity_id,
            before=entry.before,
            after=entry.after,
            request_id=entry.request_id,
            mode=Mode(entry.mode),
            region_id=derived_region,
        )
        for entry, username, derived_region in page
    ]
    return AuditPage(
        generated_at=_utc(now) or now,
        count=len(items),
        next_offset=(offset + limit) if has_more else None,
        items=items,
    )


__all__ = ["AuditRangeError", "read_audit"]
