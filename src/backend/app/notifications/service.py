"""In-app notification service (P1-14, ADR-0014 §5).

Two separate concerns live here:

* the **read surface** (list / mark-one-read / mark-all-read) used by
  ``app.notifications.routes``; and
* the **deduplicated emitter** used by the domain hooks that produce
  notifications (currently ``ALERT_NEW`` from the rule engine and ``STALE_DATA``
  from the warning expiry sweep).

Visibility rules (D-36, ADR-0014 §5.3)
---------------------------------------
Notifications are global user chrome, not a region view. Every query filters by
``user_id = caller`` and ``mode``; there is no ``region_id`` on the row. Reading
and marking read are low-consequence and are **not** audited (BR-09). A row that
belongs to another user, an unknown id, or a row in the other mode is reported as
``404`` — never ``403`` — so a caller cannot probe another user's ids.

Deduplication (§5.2)
--------------------
The business key is ``sha256(user_id | type | entity_type | entity_id |
change_version)`` (``specs/03`` §7). The database's existing
``UNIQUE (mode, user_id, dedup_key)`` is the idempotency guard; the emitter uses
``INSERT ... ON CONFLICT DO NOTHING`` so a re-run — or a concurrent insert of the
same event — creates no second row and raises no error.

The services flush but never commit: the caller owns the transaction so a state
transition, its audit row and its notifications commit together (NFR-02).
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.auth.service import expand_region_scope
from app.auth.types import ALL_REGIONS, CurrentUser
from app.core.errors import NotFound
from app.models.enums import Mode
from app.models.system import Notification as NotificationRow
from app.models.system import User
from app.notifications.schemas import (
    Notification,
    NotificationEntityType,
    NotificationList,
    NotificationReadAll,
    NotificationType,
    coerce_entity_type,
    coerce_notification_type,
    notification_from_row,
)

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100

#: Roles that receive operational notifications. Admin covers every region;
#: specialists/managers receive only regions inside their own server-side scope.
NOTIFICATION_ROLES: tuple[str, ...] = ("admin", "specialist", "manager")

#: ``ALERT_NEW`` change version: one creation notification per alert entity.
ALERT_NEW_CHANGE_VERSION = "CREATED"


def _resolved_mode(mode: Mode | str) -> Mode:
    return mode if isinstance(mode, Mode) else Mode(mode)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("notifications require a timezone-aware UTC instant")
    return value.astimezone(UTC)


def _uuid(value: uuid.UUID | str) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


def notification_dedup_key(
    user_id: uuid.UUID | str,
    type: NotificationType | str,
    entity_type: NotificationEntityType | str,
    entity_id: uuid.UUID | str,
    change_version: str,
) -> str:
    """Return the 64-char lowercase hex key from ``specs/03`` §7.

    The material is the canonical string form of each field so two callers that
    pass a UUID object and its string form produce the same key. An unknown
    ``type``/``entity_type`` is a programming error and raises ``ValueError``.
    """

    notification_type = coerce_notification_type(type)
    entity = coerce_entity_type(entity_type)
    material = "|".join(
        (
            str(_uuid(user_id)),
            notification_type.value,
            entity.value,
            str(_uuid(entity_id)),
            str(change_version),
        )
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Read surface
# ---------------------------------------------------------------------------


def list_notifications(
    session: Session,
    user: CurrentUser,
    *,
    mode: Mode | str = Mode.LIVE,
    unread_only: bool = False,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> NotificationList:
    """One page of the caller's notifications, with the badge count.

    ``unread_total`` is the caller's unread count in this mode, independent of
    ``unread_only`` and paging. Order is ``created_at DESC, id DESC`` so two
    reads of unchanged data return the same page (ADR-0014 §5.3).
    """

    resolved_mode = _resolved_mode(mode)
    page = max(1, int(page))
    page_size = min(max(1, int(page_size)), MAX_PAGE_SIZE)

    owned = (
        NotificationRow.mode == resolved_mode,
        NotificationRow.user_id == user.id,
    )
    conditions = list(owned)
    if unread_only:
        conditions.append(NotificationRow.read_at.is_(None))

    total = int(
        session.scalar(select(func.count()).select_from(NotificationRow).where(*conditions)) or 0
    )
    unread_total = int(
        session.scalar(
            select(func.count())
            .select_from(NotificationRow)
            .where(*owned, NotificationRow.read_at.is_(None))
        )
        or 0
    )
    rows = list(
        session.scalars(
            select(NotificationRow)
            .where(*conditions)
            .order_by(NotificationRow.created_at.desc(), NotificationRow.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    items = [notification_from_row(row) for row in rows]
    return NotificationList(
        count=len(items),
        total=total,
        page=page,
        page_size=page_size,
        unread_total=unread_total,
        items=items,
    )


def mark_read(
    session: Session,
    user: CurrentUser,
    notification_id: uuid.UUID | str,
    *,
    mode: Mode | str = Mode.LIVE,
    now: datetime | None = None,
) -> Notification:
    """Mark one caller-owned row read; idempotent, never leaks existence.

    Another user's id, an unknown id and a row in the other mode all raise
    ``NotFound`` (``404``). Marking an already-read row returns it unchanged.
    """

    resolved_mode = _resolved_mode(mode)
    row = session.scalar(
        select(NotificationRow).where(
            NotificationRow.id == _uuid(notification_id),
            NotificationRow.mode == resolved_mode,
            NotificationRow.user_id == user.id,
        )
    )
    if row is None:
        raise NotFound("Notification not found")
    if row.read_at is None:
        row.read_at = _utc(now or datetime.now(UTC))
        session.flush()
    return notification_from_row(row)


def read_all(
    session: Session,
    user: CurrentUser,
    *,
    mode: Mode | str = Mode.LIVE,
    now: datetime | None = None,
) -> NotificationReadAll:
    """Mark every unread row owned by the caller in ``mode`` as read.

    Idempotent: a second call reports ``updated = 0``. Other users' rows and the
    other mode are never touched (D-36).
    """

    resolved_mode = _resolved_mode(mode)
    read_at = _utc(now or datetime.now(UTC))
    session.flush()
    result = session.execute(
        update(NotificationRow)
        .where(
            NotificationRow.mode == resolved_mode,
            NotificationRow.user_id == user.id,
            NotificationRow.read_at.is_(None),
        )
        .values(read_at=read_at)
        .execution_options(synchronize_session=False)
    )
    return NotificationReadAll(
        updated=int(result.rowcount or 0),
        unread_total=0,
        read_at=read_at,
    )


# ---------------------------------------------------------------------------
# Deduplicated emitter
# ---------------------------------------------------------------------------


def emit(
    session: Session,
    *,
    mode: Mode | str,
    user_id: uuid.UUID | str,
    type: NotificationType | str,
    entity_type: NotificationEntityType | str,
    entity_id: uuid.UUID | str,
    change_version: str,
    now: datetime | None = None,
) -> bool:
    """Insert one notification unless its dedup key already exists.

    Returns ``True`` when a row was inserted and ``False`` for a duplicate. The
    ``ON CONFLICT DO NOTHING`` path is what makes a re-run idempotent and a
    concurrent insert of the same event harmless (no ``IntegrityError``).

    ``type`` is validated against the closed :class:`NotificationType` enum; an
    unknown value raises ``ValueError`` instead of being stored (ADR-0014 §5.1).

    ``now`` is the caller's write instant. When supplied it stamps
    ``created_at``, so a ``REPLAY`` notification carries the scenario clock and
    not the database wall clock (C-04, AC-17). When omitted the column's server
    default applies, which is what the non-workflow producers (rule engine,
    warning sweep) keep using until they are given an explicit clock.
    """

    resolved_mode = _resolved_mode(mode)
    notification_type = coerce_notification_type(type)
    entity = coerce_entity_type(entity_type)
    resolved_user = _uuid(user_id)
    resolved_entity = _uuid(entity_id)
    key = notification_dedup_key(
        resolved_user, notification_type, entity, resolved_entity, change_version
    )
    values: dict[str, object] = {
        "id": uuid.uuid4(),
        "mode": resolved_mode,
        "user_id": resolved_user,
        "type": notification_type.value,
        "entity_type": entity.value,
        "entity_id": resolved_entity,
        "dedup_key": key,
    }
    if now is not None:
        values["created_at"] = _utc(now)
    statement = (
        pg_insert(NotificationRow)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["mode", "user_id", "dedup_key"])
        # ``RETURNING`` distinguishes an insert from the DO NOTHING conflict
        # branch deterministically; psycopg reports ``rowcount == -1`` for an
        # ORM insert, so the driver count is not usable here.
        .returning(NotificationRow.id)
    )
    return session.execute(statement).scalar_one_or_none() is not None


def _expanded_region_ids(
    session: Session,
    stored: object,
    *,
    cache: dict[tuple[str, ...], frozenset[str]] | None = None,
) -> frozenset[str]:
    """Region ids a stored ``users.region_ids`` list covers (both namespaces).

    Region scope is operational and keyed by ``Region.code`` (ADR-0017 §5): a
    user stored with only the LIVE id of a code still covers the same code's
    REPLAY region. Comparing the raw stored ids would silently drop a REPLAY
    notification. Fail closed: empty stays empty; ``"*"`` is the only
    unrestricted marker.
    """

    values = [str(value).strip() for value in (stored or ()) if str(value).strip()]
    if not values:
        return frozenset()
    if ALL_REGIONS in values:
        return frozenset({ALL_REGIONS})
    key = tuple(values)
    if cache is not None and key in cache:
        return cache[key]
    expanded = frozenset(expand_region_scope(session, values))
    if cache is not None:
        cache[key] = expanded
    return expanded


def notification_recipients(
    session: Session,
    region_id: uuid.UUID | str,
) -> list[uuid.UUID]:
    """Resolve every active user who should see a region notification.

    Active users holding ``admin``/``specialist``/``manager`` whose expanded
    region scope covers ``region_id``. Region scope is enforced here, in the
    service, never inferred from the role alone (C-06), and it is expanded from
    the stored LIVE ids to every region with the same code in both namespaces
    (ADR-0017 §5). The result is ordered by user id.
    """

    region_key = str(_uuid(region_id))
    role_conditions = [User.roles.contains([role]) for role in NOTIFICATION_ROLES]
    rows = session.execute(
        select(User.id, User.region_ids)
        .where(
            User.active.is_(True),
            or_(*role_conditions),
        )
        .order_by(User.id)
    ).all()
    cache: dict[tuple[str, ...], frozenset[str]] = {}
    recipients: list[uuid.UUID] = []
    for user_id, stored in rows:
        scope = _expanded_region_ids(session, stored, cache=cache)
        if ALL_REGIONS in scope or region_key in scope:
            recipients.append(user_id)
    return recipients


def emit_for_region(
    session: Session,
    *,
    mode: Mode | str,
    type: NotificationType | str,
    entity_type: NotificationEntityType | str,
    entity_id: uuid.UUID | str,
    region_id: uuid.UUID | str,
    change_version: str,
    now: datetime | None = None,
) -> int:
    """Emit one entity event to every recipient covering ``region_id``.

    ``now`` is forwarded to :func:`emit` so a REPLAY event is stamped with the
    scenario clock (C-04, AC-17); omitted keeps the database default.
    """

    inserted = 0
    for recipient in notification_recipients(session, region_id):
        if emit(
            session,
            mode=mode,
            user_id=recipient,
            type=type,
            entity_type=entity_type,
            entity_id=entity_id,
            change_version=change_version,
            now=now,
        ):
            inserted += 1
    return inserted


# ---------------------------------------------------------------------------
# Concrete producers reachable in Phase 1
# ---------------------------------------------------------------------------


def emit_alert_new(
    session: Session,
    alert: object,
    *,
    mode: Mode | str,
    now: datetime | None = None,
) -> int:
    """Emit ``ALERT_NEW`` for a first-created internal alert.

    ``change_version = "CREATED"`` (ADR-0014 §5.2): one creation notification per
    alert entity. A material update keeps the same business key and is handled
    by ``ALERT_UPDATED`` (not implemented here), so callers must invoke this only
    on the creation branch.
    """

    region_id = getattr(alert, "region_id", None)
    alert_id = getattr(alert, "id", None)
    if region_id is None or alert_id is None:
        return 0
    return emit_for_region(
        session,
        mode=mode,
        type=NotificationType.ALERT_NEW,
        entity_type=NotificationEntityType.WEATHER_ALERT,
        entity_id=alert_id,
        region_id=region_id,
        change_version=ALERT_NEW_CHANGE_VERSION,
        now=now,
    )


def emit_stale_data(
    session: Session,
    *,
    mode: Mode | str,
    region_id: uuid.UUID | str,
    now: datetime,
) -> int:
    """Emit ``STALE_DATA`` for a region, at most once per user per UTC day.

    ``change_version`` is the UTC date ``YYYY-MM-DD`` (ADR-0014 §5.2), so the
    provider is deliberately not part of the key: two stale providers on the
    same day collapse to one notification. The entity is the region.
    """

    change_version = _utc(now).date().isoformat()
    return emit_for_region(
        session,
        mode=mode,
        type=NotificationType.STALE_DATA,
        entity_type=NotificationEntityType.REGION,
        entity_id=region_id,
        region_id=region_id,
        change_version=change_version,
        now=now,
    )


# Not implemented in T1-16, and deliberately not invented here:
#
# * ``CASE_ASSIGNED`` — owned by T1-15 at the assignment transition. Its
#   ``change_version`` is the case's ``acquisition_opportunities.version`` and
#   assignment must increment that version (ADR-0014 §5.2, R-05); incremented by
#   a workflow service, not by this read module.
# * ``APPROVAL_REQUEST`` — owned by T1-15 when a case enters ``COMPLIANCE_REVIEW``;
#   ``change_version`` is the case ``version`` at the transition.
# * ``DEADLINE`` — owned by T1-19; ``change_version`` is the demand
#   ``target_date`` as ISO ``YYYY-MM-DD``.
#
# ``ALERT_UPDATED`` is likewise a T1-19 revision/terminal-status hook.


__all__ = [
    "ALERT_NEW_CHANGE_VERSION",
    "DEFAULT_PAGE_SIZE",
    "MAX_PAGE_SIZE",
    "NOTIFICATION_ROLES",
    "emit",
    "emit_alert_new",
    "emit_for_region",
    "emit_stale_data",
    "list_notifications",
    "mark_read",
    "notification_dedup_key",
    "notification_recipients",
    "read_all",
]
