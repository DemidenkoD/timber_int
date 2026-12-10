"""Mark-one-read and mark-all-read semantics (ADR-0014 §5.3)."""

from __future__ import annotations

import uuid

from notifications_support import API, auth_headers, make_notification, make_user
from sqlalchemy.orm import Session

from app.models.enums import Mode


def test_mark_read_is_idempotent(client, db_session: Session) -> None:
    user = make_user(db_session, roles=["specialist"], region_ids=["*"])
    row = make_notification(db_session, user)
    db_session.commit()
    headers = auth_headers(user)

    first = client.post(f"{API}/notifications/{row.id}/read", headers=headers)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["id"] == str(row.id)
    assert body["unread"] is False
    assert body["read_at"] is not None

    second = client.post(f"{API}/notifications/{row.id}/read", headers=headers)
    assert second.status_code == 200, second.text
    assert second.json()["read_at"] == body["read_at"]


def test_foreign_unknown_and_wrong_mode_ids_are_404(client, db_session: Session) -> None:
    owner = make_user(db_session, roles=["specialist"], region_ids=["*"])
    intruder = make_user(db_session, roles=["specialist"], region_ids=["*"])
    owner_row = make_notification(db_session, owner)
    replay_row = make_notification(db_session, owner, mode=Mode.REPLAY)
    db_session.commit()
    headers = auth_headers(intruder)

    foreign = client.post(f"{API}/notifications/{owner_row.id}/read", headers=headers)
    assert foreign.status_code == 404, foreign.text
    assert str(owner_row.id) not in foreign.text

    unknown = client.post(f"{API}/notifications/{uuid.uuid4()}/read", headers=headers)
    assert unknown.status_code == 404

    # The owner, in the wrong mode, must also get 404 rather than a leak.
    owner_headers = auth_headers(owner)
    wrong_mode = client.post(f"{API}/notifications/{replay_row.id}/read", headers=owner_headers)
    assert wrong_mode.status_code == 404

    right_mode = client.post(
        f"{API}/notifications/{replay_row.id}/read",
        params={"mode": "REPLAY"},
        headers=owner_headers,
    )
    assert right_mode.status_code == 200, right_mode.text
    assert right_mode.json()["unread"] is False


def test_read_all_counts_and_leaves_other_scopes_alone(client, db_session: Session) -> None:
    owner = make_user(db_session, roles=["manager"], region_ids=["*"])
    other = make_user(db_session, roles=["manager"], region_ids=["*"])
    for _ in range(3):
        make_notification(db_session, owner)
    make_notification(db_session, owner, read_at=None)
    make_notification(db_session, owner, mode=Mode.REPLAY)
    other_row = make_notification(db_session, other)
    db_session.commit()

    headers = auth_headers(owner)
    response = client.post(f"{API}/notifications/read-all", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["updated"] == 4
    assert body["unread_total"] == 0
    assert body["read_at"] is not None

    again = client.post(f"{API}/notifications/read-all", headers=headers)
    assert again.status_code == 200, again.text
    assert again.json()["updated"] == 0

    live = client.get(f"{API}/notifications", headers=headers)
    assert live.status_code == 200, live.text
    assert live.json()["unread_total"] == 0

    replay = client.get(f"{API}/notifications", params={"mode": "REPLAY"}, headers=headers)
    assert replay.json()["unread_total"] == 1

    untouched = client.get(f"{API}/notifications", headers=auth_headers(other))
    assert untouched.json()["items"][0]["id"] == str(other_row.id)
    assert untouched.json()["unread_total"] == 1


def test_read_state_requires_authentication(client, db_session: Session) -> None:
    user = make_user(db_session, roles=["specialist"], region_ids=["*"])
    row = make_notification(db_session, user)
    db_session.commit()

    assert client.post(f"{API}/notifications/{row.id}/read").status_code == 401
    assert client.post(f"{API}/notifications/read-all").status_code == 401
