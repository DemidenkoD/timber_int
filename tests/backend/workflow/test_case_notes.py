"""Case notes: append-only commentary (P1-13, D-76, AC-29).

Notes are not communications: they carry no channel or direction, are never
workflow evidence, and remain readable and add-only after a case is terminal.
The write still claims the case ``version`` token (D-48) and audits the note id
without copying the body (C-10).
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from workflow_support import (
    API,
    NOW,
    actions_for,
    audit_rows,
    auth_headers,
    count_rows,
    make_case,
    make_note,
    make_region,
    make_user,
    notes_url,
    reload_case,
)

from app.models.cases import CaseNote
from app.models.enums import Mode, OpportunityStatus

NOTE_BODY = "Fictional internal note about the salvage window"


def _setup(session: Session, *, status: OpportunityStatus = OpportunityStatus.IN_PROGRESS):
    region = make_region(session)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    case = make_case(session, region=region, status=status, owner=specialist)
    session.commit()
    return region, specialist, manager, case


def _body(case, **extra):
    payload = {"body": NOTE_BODY, "version": case.version}
    payload.update(extra)
    return payload


def _rows(session: Session, case_id: uuid.UUID) -> list[CaseNote]:
    session.expire_all()
    return list(
        session.scalars(
            select(CaseNote)
            .where(CaseNote.opportunity_id == case_id)
            .order_by(CaseNote.created_at, CaseNote.id)
        )
    )


def test_append_writes_row_and_safe_audit_and_bumps_version(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    original_version = case.version

    response = client.post(
        notes_url(case),
        json=_body(case, body=f"  {NOTE_BODY}  "),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 201, response.text
    body = response.json()

    assert body["opportunity_id"] == str(case.id)
    assert body["body"] == NOTE_BODY
    assert body["created_by"] == str(specialist.id)
    assert body["author_display_name"] == "Workflow Test Operator"
    assert body["mode"] == "LIVE"
    assert body["created_at"]
    assert "version" not in body

    rows = _rows(db_session, case.id)
    assert len(rows) == 1
    assert rows[0].mode is Mode.LIVE
    assert rows[0].created_by == specialist.id
    assert rows[0].body == NOTE_BODY

    # D-48: the note write is a case mutation and bumps the token by one.
    assert reload_case(db_session, case.id).version == original_version + 1
    # Commentary never changes the case status.
    assert reload_case(db_session, case.id).status is OpportunityStatus.IN_PROGRESS

    audits = audit_rows(db_session, case.id)
    assert [row.action for row in audits] == ["case.note_added"]
    row = audits[0]
    assert row.entity_type == "case"
    assert row.entity_id == case.id
    assert row.actor_id == specialist.id
    assert row.before is None
    assert set(row.after) == {"note_id", "version"}
    assert row.after["note_id"] == body["id"]
    assert row.after["version"] == original_version + 1
    # The body is case data, never duplicated into the audit trail.
    assert NOTE_BODY not in json.dumps(row.after)

    listed = client.get(notes_url(case), headers=auth_headers(specialist))
    assert listed.status_code == 200, listed.text
    assert [note["id"] for note in listed.json()] == [body["id"]]


def test_list_orders_by_created_at_then_id(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    late = make_note(
        db_session, case, created_by=specialist, body="late", created_at=NOW + timedelta(hours=2)
    )
    first = make_note(db_session, case, created_by=specialist, body="first", created_at=NOW)
    # Same instant: the id is the deterministic tie-break.
    second = make_note(db_session, case, created_by=specialist, body="second", created_at=NOW)
    db_session.commit()

    response = client.get(notes_url(case), headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    ids = [note["id"] for note in response.json()]
    # ``created_at`` first, the UUID ascending as the deterministic tie-break.
    assert ids == [
        str(first.id) if first.id < second.id else str(second.id),
        str(second.id) if first.id < second.id else str(first.id),
        str(late.id),
    ]


def test_author_falls_back_to_username(client, db_session: Session) -> None:
    _region, specialist, manager, case = _setup(db_session)
    manager.display_name = ""
    db_session.commit()
    make_note(db_session, case, created_by=manager)
    db_session.commit()

    response = client.get(notes_url(case), headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    assert [note["author_display_name"] for note in response.json()] == [manager.username]
    assert manager.password_hash not in response.text


def test_stale_token_is_409_and_writes_nothing(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    original_version = case.version

    response = client.post(
        notes_url(case),
        json=_body(case, version=original_version + 1),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "STALE_VERSION"
    assert _rows(db_session, case.id) == []
    assert audit_rows(db_session, case.id) == []
    assert reload_case(db_session, case.id).version == original_version


def test_same_token_twice_second_is_409(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    token = case.version

    first = client.post(
        notes_url(case), json=_body(case, version=token), headers=auth_headers(specialist)
    )
    assert first.status_code == 201, first.text

    second = client.post(
        notes_url(case), json=_body(case, version=token), headers=auth_headers(specialist)
    )
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "STALE_VERSION"

    assert len(_rows(db_session, case.id)) == 1
    assert reload_case(db_session, case.id).version == token + 1
    assert actions_for(db_session, case.id) == ["case.note_added"]


def test_body_is_closed_and_bounded(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    original_version = case.version
    headers = auth_headers(specialist)

    invalid = [
        _body(case, body=""),
        _body(case, body="   "),
        _body(case, body="x" * 4001),
        _body(case, version=0),
        _body(case, created_by=str(specialist.id)),
        _body(case, mode="REPLAY"),
        {"version": case.version},
        {"body": NOTE_BODY},
    ]
    before = count_rows(db_session, CaseNote)
    for payload in invalid:
        response = client.post(notes_url(case), json=payload, headers=headers)
        assert response.status_code == 422, (payload, response.text)
        assert response.json()["code"] == "VALIDATION_ERROR"
    assert count_rows(db_session, CaseNote) == before
    assert audit_rows(db_session, case.id) == []
    # Rejected payloads never execute the guarded token update either.
    assert reload_case(db_session, case.id).version == original_version

    # The upper bound itself is accepted.
    allowed = client.post(notes_url(case), json=_body(case, body="y" * 4000), headers=headers)
    assert allowed.status_code == 201, allowed.text
    assert len(allowed.json()["body"]) == 4000


@pytest.mark.parametrize(
    "status",
    [OpportunityStatus.CLOSED, OpportunityStatus.FAILED],
    ids=lambda value: value.value,
)
def test_note_allowed_on_terminal_case(
    client, db_session: Session, status: OpportunityStatus
) -> None:
    _region, specialist, _manager, case = _setup(db_session, status=status)
    original_version = case.version

    created = client.post(notes_url(case), json=_body(case), headers=auth_headers(specialist))
    assert created.status_code == 201, created.text

    listed = client.get(notes_url(case), headers=auth_headers(specialist))
    assert listed.status_code == 200, listed.text
    assert [note["id"] for note in listed.json()] == [created.json()["id"]]

    refreshed = reload_case(db_session, case.id)
    assert refreshed.status is status
    assert refreshed.version == original_version + 1


def test_region_scope_and_unknown_case(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    other_region = make_region(db_session, "CHN-YUN")
    foreign = make_user(db_session, roles=["specialist"], region_ids=[other_region.id])
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()

    out_of_scope = client.post(notes_url(case), json=_body(case), headers=auth_headers(foreign))
    assert out_of_scope.status_code == 403
    assert out_of_scope.json()["code"] == "FORBIDDEN"
    assert _rows(db_session, case.id) == []

    out_of_scope_get = client.get(notes_url(case), headers=auth_headers(foreign))
    assert out_of_scope_get.status_code == 403

    missing_id = uuid.uuid4()
    assert (
        client.post(
            f"{API}/cases/{missing_id}/notes",
            json=_body(case),
            headers=auth_headers(specialist),
        ).status_code
        == 404
    )
    assert (
        client.get(f"{API}/cases/{missing_id}/notes", headers=auth_headers(specialist)).status_code
        == 404
    )

    allowed = client.post(notes_url(case), json=_body(case), headers=auth_headers(admin))
    assert allowed.status_code == 201, allowed.text


def test_mode_isolation_and_replay_clock(client, db_session: Session, replay_clock) -> None:
    live_region = make_region(db_session, "SAM-AMZ")
    replay_region = make_region(db_session, "SAM-AMZ-R", mode=Mode.REPLAY)
    specialist = make_user(
        db_session,
        roles=["specialist"],
        region_ids=[live_region.id, replay_region.id],
    )
    replay_case = make_case(db_session, region=replay_region, mode=Mode.REPLAY, owner=specialist)
    live_case = make_case(db_session, region=live_region, owner=specialist)
    db_session.commit()

    live_note = client.post(
        notes_url(live_case), json=_body(live_case), headers=auth_headers(specialist)
    )
    assert live_note.status_code == 201, live_note.text
    replay_note = client.post(
        notes_url(replay_case), json=_body(replay_case), headers=auth_headers(specialist)
    )
    assert replay_note.status_code == 201, replay_note.text
    assert replay_note.json()["mode"] == "REPLAY"
    assert replay_note.json()["created_at"].startswith("2030-01-15T08:30:00")
    assert _rows(db_session, replay_case.id)[0].created_at == replay_clock

    # A hand-written cross-mode row is never projected.
    make_note(
        db_session,
        live_case,
        created_by=specialist,
        body="should not leak",
        mode=Mode.REPLAY,
    )
    make_note(
        db_session,
        replay_case,
        created_by=specialist,
        body="should not leak either",
        mode=Mode.LIVE,
    )
    db_session.commit()

    live_list = client.get(
        notes_url(live_case), params={"mode": "LIVE"}, headers=auth_headers(specialist)
    )
    assert live_list.status_code == 200, live_list.text
    assert [note["id"] for note in live_list.json()] == [live_note.json()["id"]]
    assert all(note["mode"] == "LIVE" for note in live_list.json())

    replay_list = client.get(
        notes_url(replay_case), params={"mode": "REPLAY"}, headers=auth_headers(specialist)
    )
    assert replay_list.status_code == 200, replay_list.text
    assert [note["id"] for note in replay_list.json()] == [replay_note.json()["id"]]
    assert all(note["mode"] == "REPLAY" for note in replay_list.json())

    # Naming the other namespace is 404, never a cross-mode read.
    assert (
        client.get(
            notes_url(live_case), params={"mode": "REPLAY"}, headers=auth_headers(specialist)
        ).status_code
        == 404
    )
    assert (
        client.get(
            notes_url(replay_case), params={"mode": "LIVE"}, headers=auth_headers(specialist)
        ).status_code
        == 404
    )


def test_authorization_requires_a_role_and_auth(client, db_session: Session) -> None:
    _region, _specialist, _manager, case = _setup(db_session)
    viewer = make_user(db_session, roles=[], region_ids=["*"])
    db_session.commit()

    assert client.get(notes_url(case)).status_code == 401
    assert client.post(notes_url(case), json=_body(case)).status_code == 401

    denied = client.get(notes_url(case), headers=auth_headers(viewer))
    assert denied.status_code == 403
    assert denied.json()["code"] == "FORBIDDEN"
    denied_post = client.post(notes_url(case), json=_body(case), headers=auth_headers(viewer))
    assert denied_post.status_code == 403


def test_append_only_surface_has_no_update_or_delete(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    headers = auth_headers(specialist)
    created = client.post(notes_url(case), json=_body(case), headers=headers)
    assert created.status_code == 201

    for method in ("put", "delete", "patch"):
        response = getattr(client, method)(notes_url(case), headers=headers)
        assert response.status_code == 405, (method, response.text)

    assert count_rows(db_session, CaseNote) == 1
    assert actions_for(db_session, case.id) == ["case.note_added"]
