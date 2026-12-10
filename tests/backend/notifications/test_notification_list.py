"""Notification list: filters, paging, deterministic order and badge count."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from notifications_support import API, auth_headers, make_notification, make_user
from sqlalchemy.orm import Session

from app.models.enums import Mode
from app.notifications.schemas import NotificationType


def _seed_rows(db_session: Session):
    user = make_user(db_session, roles=["specialist"], region_ids=["*"])
    base = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    rows = []
    for index in range(5):
        rows.append(
            make_notification(
                db_session,
                user,
                created_at=base + timedelta(minutes=index),
                read_at=(base if index < 2 else None),
            )
        )
    db_session.commit()
    return user, rows


def test_list_is_page_scoped_and_ordered_newest_first(client, db_session: Session) -> None:
    user, rows = _seed_rows(db_session)
    headers = auth_headers(user)

    first = client.get(f"{API}/notifications", params={"page": 1, "page_size": 2}, headers=headers)
    assert first.status_code == 200, first.text
    body = first.json()
    assert (body["count"], body["total"], body["page"], body["page_size"]) == (
        2,
        5,
        1,
        2,
    )
    # created_at DESC: rows[4], rows[3]
    assert [item["id"] for item in body["items"]] == [
        str(rows[4].id),
        str(rows[3].id),
    ]

    last = client.get(f"{API}/notifications", params={"page": 3, "page_size": 2}, headers=headers)
    assert last.status_code == 200, last.text
    assert last.json()["count"] == 1
    assert [item["id"] for item in last.json()["items"]] == [str(rows[0].id)]


def test_order_breaks_ties_by_id_descending(client, db_session: Session) -> None:
    user = make_user(db_session, roles=["manager"], region_ids=["*"])
    shared = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    low = make_notification(db_session, user, created_at=shared, notification_id=uuid.UUID(int=1))
    high = make_notification(db_session, user, created_at=shared, notification_id=uuid.UUID(int=2))
    db_session.commit()

    response = client.get(f"{API}/notifications", headers=auth_headers(user))
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["items"]] == [
        str(high.id),
        str(low.id),
    ]


def test_unread_total_is_independent_of_unread_only(client, db_session: Session) -> None:
    user, _rows = _seed_rows(db_session)
    headers = auth_headers(user)

    all_rows = client.get(f"{API}/notifications", params={"page_size": 2}, headers=headers)
    assert all_rows.status_code == 200, all_rows.text
    body = all_rows.json()
    assert body["total"] == 5
    assert body["count"] == 2
    assert body["unread_total"] == 3

    unread = client.get(
        f"{API}/notifications",
        params={"unread_only": "true", "page_size": 10},
        headers=headers,
    )
    assert unread.status_code == 200, unread.text
    body = unread.json()
    assert body["total"] == 3
    assert body["count"] == 3
    assert body["unread_total"] == 3
    assert all(item["unread"] is True for item in body["items"])


def test_category_and_unread_are_derived_server_side(client, db_session: Session) -> None:
    user = make_user(db_session, roles=["specialist"], region_ids=["*"])
    row = make_notification(db_session, user, type=NotificationType.CASE_ASSIGNED)
    db_session.commit()

    response = client.get(f"{API}/notifications", headers=auth_headers(user))
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["id"] == str(row.id)
    assert item["type"] == "CASE_ASSIGNED"
    assert item["category"] == "CASES"
    assert item["unread"] is True
    assert item["read_at"] is None
    assert item["mode"] == "LIVE"


def test_mode_is_scoped_and_never_mixed(client, db_session: Session) -> None:
    user = make_user(db_session, roles=["manager"], region_ids=["*"])
    make_notification(db_session, user)
    make_notification(db_session, user, mode=Mode.REPLAY)
    db_session.commit()

    live = client.get(f"{API}/notifications", headers=auth_headers(user))
    assert live.status_code == 200, live.text
    assert live.json()["total"] == 1

    replay = client.get(
        f"{API}/notifications", params={"mode": "REPLAY"}, headers=auth_headers(user)
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["total"] == 1
    assert replay.json()["items"][0]["mode"] == "REPLAY"


def test_every_role_reads_only_own_rows(client, db_session: Session) -> None:
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    specialist = make_user(db_session, roles=["specialist"], region_ids=["*"])
    manager = make_user(db_session, roles=["manager"], region_ids=["*"])
    admin_row = make_notification(db_session, admin)
    specialist_row = make_notification(db_session, specialist)
    manager_row = make_notification(db_session, manager)
    db_session.commit()

    for user, own_row in (
        (admin, admin_row),
        (specialist, specialist_row),
        (manager, manager_row),
    ):
        response = client.get(f"{API}/notifications", headers=auth_headers(user))
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == 1
        assert [item["id"] for item in body["items"]] == [str(own_row.id)]


def test_list_requires_authentication(client) -> None:
    response = client.get(f"{API}/notifications")
    assert response.status_code == 401
