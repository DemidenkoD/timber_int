"""Region recipient targeting is expanded by code, not by stored id (ADR-0017 §5).

``users.region_ids`` stores LIVE ids, so comparing a REPLAY region id against
the raw list would drop every recipient. The resolver loads the candidates and
expands each stored scope through ``expand_region_scope`` before comparing.
"""

from __future__ import annotations

import uuid

from notifications_support import make_region, make_user
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import Mode
from app.models.system import Notification
from app.notifications.schemas import NotificationEntityType, NotificationType
from app.notifications.service import emit_for_region, notification_recipients


def _fixture(session: Session):
    live_region = make_region(session, "SEA-ISL", mode=Mode.LIVE)
    replay_region = make_region(session, "SEA-ISL", mode=Mode.REPLAY)
    other_region = make_region(session, "CHN-YUN", mode=Mode.LIVE)

    specialist = make_user(
        session, roles=["specialist"], region_ids=[live_region.id], username="specialist"
    )
    manager = make_user(session, roles=["manager"], region_ids=[live_region.id], username="manager")
    admin = make_user(session, roles=["admin"], region_ids=["*"], username="admin")
    remote = make_user(session, roles=["manager"], region_ids=[other_region.id], username="remote")
    empty = make_user(session, roles=["manager"], region_ids=[], username="empty")
    inactive = make_user(
        session,
        roles=["manager"],
        region_ids=[live_region.id],
        username="inactive",
        active=False,
    )
    viewer = make_user(session, roles=["viewer"], region_ids=[live_region.id], username="viewer")
    session.commit()
    return {
        "live": live_region,
        "replay": replay_region,
        "specialist": specialist,
        "manager": manager,
        "admin": admin,
        "remote": remote,
        "empty": empty,
        "inactive": inactive,
        "viewer": viewer,
    }


def test_replay_region_reaches_users_stored_with_the_live_id(
    db_session: Session,
) -> None:
    data = _fixture(db_session)

    recipients = notification_recipients(db_session, data["replay"].id)
    assert recipients == sorted([data["specialist"].id, data["manager"].id, data["admin"].id])
    assert data["remote"].id not in recipients
    assert data["empty"].id not in recipients
    assert data["inactive"].id not in recipients
    assert data["viewer"].id not in recipients


def test_live_region_matches_the_same_scoped_users(db_session: Session) -> None:
    data = _fixture(db_session)

    assert notification_recipients(db_session, data["live"].id) == sorted(
        [data["specialist"].id, data["manager"].id, data["admin"].id]
    )


def test_a_user_of_another_code_is_not_notified_in_either_mode(
    db_session: Session,
) -> None:
    data = _fixture(db_session)

    assert data["remote"].id not in notification_recipients(db_session, data["live"].id)
    assert data["remote"].id not in notification_recipients(db_session, data["replay"].id)


def test_emit_for_region_writes_one_replay_row_per_recipient(
    db_session: Session,
) -> None:
    data = _fixture(db_session)
    entity_id = uuid.uuid4()

    inserted = emit_for_region(
        db_session,
        mode=Mode.REPLAY,
        type=NotificationType.STALE_DATA,
        entity_type=NotificationEntityType.REGION,
        entity_id=entity_id,
        region_id=data["replay"].id,
        change_version="2030-01-15",
    )
    db_session.commit()

    assert inserted == 3
    rows = list(db_session.scalars(select(Notification)))
    assert {row.mode for row in rows} == {Mode.REPLAY}
    assert {row.user_id for row in rows} == {
        data["specialist"].id,
        data["manager"].id,
        data["admin"].id,
    }
