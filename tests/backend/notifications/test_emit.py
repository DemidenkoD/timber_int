"""Deduplicated emitter: key recipe, idempotency and race-safety (ADR-0014 §5.2)."""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, datetime

import pytest
from notifications_support import make_notification, make_user
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.enums import Mode
from app.models.system import Notification
from app.notifications.schemas import NotificationEntityType, NotificationType
from app.notifications.service import emit, notification_dedup_key

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _count(session: Session, user_id: uuid.UUID) -> int:
    return int(
        session.scalar(
            select(func.count()).select_from(Notification).where(Notification.user_id == user_id)
        )
        or 0
    )


def test_dedup_key_is_lowercase_sha256_of_the_recipe() -> None:
    user_id = uuid.UUID(int=7)
    entity_id = uuid.UUID(int=9)
    key = notification_dedup_key(
        user_id,
        NotificationType.ALERT_NEW,
        NotificationEntityType.WEATHER_ALERT,
        entity_id,
        "CREATED",
    )
    assert _HEX64.match(key), key
    expected = hashlib.sha256(
        f"{user_id}|ALERT_NEW|WEATHER_ALERT|{entity_id}|CREATED".encode()
    ).hexdigest()
    assert key == expected


def test_emit_twice_produces_one_row_and_does_not_raise(db_session: Session) -> None:
    user = make_user(db_session, roles=["specialist"], region_ids=["*"])
    entity_id = uuid.uuid4()

    def _emit() -> bool:
        return emit(
            db_session,
            mode=Mode.LIVE,
            user_id=user.id,
            type=NotificationType.ALERT_NEW,
            entity_type=NotificationEntityType.WEATHER_ALERT,
            entity_id=entity_id,
            change_version="CREATED",
        )

    assert _emit() is True
    assert _emit() is False
    db_session.commit()
    assert _count(db_session, user.id) == 1

    row = db_session.scalar(select(Notification).where(Notification.user_id == user.id))
    assert row is not None
    assert _HEX64.match(row.dedup_key)
    assert row.type == "ALERT_NEW"
    assert row.entity_id == entity_id


def test_conflicting_insert_from_another_session_is_absorbed(
    session_factory,
) -> None:
    """Simulate a concurrent insert of the same event: no error, one row."""

    with session_factory() as first:
        user = make_user(first, roles=["manager"], region_ids=["*"])
        first.commit()
        user_id = user.id

    entity_id = uuid.uuid4()

    with session_factory() as first:
        assert (
            emit(
                first,
                mode=Mode.LIVE,
                user_id=user_id,
                type=NotificationType.STALE_DATA,
                entity_type=NotificationEntityType.REGION,
                entity_id=entity_id,
                change_version="2026-12-01",
            )
            is True
        )
        first.commit()

    with session_factory() as second:
        assert (
            emit(
                second,
                mode=Mode.LIVE,
                user_id=user_id,
                type=NotificationType.STALE_DATA,
                entity_type=NotificationEntityType.REGION,
                entity_id=entity_id,
                change_version="2026-12-01",
            )
            is False
        )
        second.commit()
        assert _count(second, user_id) == 1


def test_same_event_in_two_modes_and_for_two_users_is_distinct(
    db_session: Session,
) -> None:
    first = make_user(db_session, roles=["specialist"], region_ids=["*"])
    second = make_user(db_session, roles=["specialist"], region_ids=["*"])
    entity_id = uuid.uuid4()

    assert emit(
        db_session,
        mode=Mode.LIVE,
        user_id=first.id,
        type=NotificationType.ALERT_NEW,
        entity_type=NotificationEntityType.WEATHER_ALERT,
        entity_id=entity_id,
        change_version="CREATED",
    )
    assert emit(
        db_session,
        mode=Mode.REPLAY,
        user_id=first.id,
        type=NotificationType.ALERT_NEW,
        entity_type=NotificationEntityType.WEATHER_ALERT,
        entity_id=entity_id,
        change_version="CREATED",
    )
    assert emit(
        db_session,
        mode=Mode.LIVE,
        user_id=second.id,
        type=NotificationType.ALERT_NEW,
        entity_type=NotificationEntityType.WEATHER_ALERT,
        entity_id=entity_id,
        change_version="CREATED",
    )
    db_session.commit()
    assert _count(db_session, first.id) == 2
    assert _count(db_session, second.id) == 1


def test_unknown_type_is_a_programming_error(db_session: Session) -> None:
    user = make_user(db_session, roles=["specialist"], region_ids=["*"])
    with pytest.raises(ValueError):
        emit(
            db_session,
            mode=Mode.LIVE,
            user_id=user.id,
            type="GENERATED_TEXT",
            entity_type=NotificationEntityType.WEATHER_ALERT,
            entity_id=uuid.uuid4(),
            change_version="CREATED",
        )
    assert _count(db_session, user.id) == 0


def test_unknown_entity_type_is_rejected(db_session: Session) -> None:
    user = make_user(db_session, roles=["specialist"], region_ids=["*"])
    with pytest.raises(ValueError):
        emit(
            db_session,
            mode=Mode.LIVE,
            user_id=user.id,
            type=NotificationType.ALERT_NEW,
            entity_type="AI_ANALYSIS",
            entity_id=uuid.uuid4(),
            change_version="CREATED",
        )


def test_naive_instant_for_stale_data_is_rejected(db_session: Session) -> None:
    from app.notifications.service import emit_stale_data

    user = make_user(db_session, roles=["specialist"], region_ids=["*"])
    region_entity = uuid.uuid4()
    with pytest.raises(ValueError):
        emit_stale_data(
            db_session,
            mode=Mode.LIVE,
            region_id=region_entity,
            now=datetime(2026, 12, 1, 12, 0),
        )
    assert _count(db_session, user.id) == 0


def test_created_at_is_server_assigned(db_session: Session) -> None:
    row = make_notification(db_session, make_user(db_session, roles=["admin"], region_ids=["*"]))
    db_session.commit()
    db_session.refresh(row)
    assert row.created_at is not None
    assert row.created_at.tzinfo is not None
    assert row.created_at <= datetime.now(UTC)
