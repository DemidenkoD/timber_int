"""Manual communication log: append-only writes, D-48 token, audit and RBAC."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from workflow_support import (
    API,
    NOW,
    actions_for,
    audit_rows,
    auth_headers,
    communications_url,
    count_rows,
    make_case,
    make_contractor,
    make_region,
    make_user,
    notification_rows,
    reload_case,
    transition,
)

from app.models.cases import Communication
from app.models.enums import (
    CommunicationChannel,
    CommunicationDirection,
    Mode,
    OpportunityStatus,
)

BASE_BODY = {
    "channel": "PHONE",
    "direction": "OUTBOUND",
    "occurred_at": NOW.isoformat(),
    "summary": "Fictional call about a salvage window",
}


def _setup(session: Session, *, status: OpportunityStatus = OpportunityStatus.IN_PROGRESS):
    region = make_region(session)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    case = make_case(session, region=region, status=status, owner=specialist)
    contractor = make_contractor(session, region=region)
    session.commit()
    return region, specialist, manager, case, contractor


def _body(case, **extra):
    payload = dict(BASE_BODY)
    payload["version"] = case.version
    payload.update(extra)
    return payload


def _rows(session: Session, case_id: uuid.UUID) -> list[Communication]:
    session.expire_all()
    return list(
        session.scalars(
            select(Communication)
            .where(Communication.opportunity_id == case_id)
            .order_by(Communication.created_at)
        )
    )


def test_append_writes_row_and_safe_audit_and_bumps_version(client, db_session: Session) -> None:
    _region, specialist, _manager, case, contractor = _setup(db_session)
    original_version = case.version

    response = client.post(
        communications_url(case),
        json=_body(
            case,
            channel="EMAIL",
            direction="INBOUND",
            body="  Detailed fictional reply body  ",
            contractor_id=str(contractor.id),
        ),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 201, response.text
    body = response.json()

    assert body["opportunity_id"] == str(case.id)
    assert body["contractor_id"] == str(contractor.id)
    assert body["channel"] == "EMAIL"
    assert body["direction"] == "INBOUND"
    assert body["summary"] == BASE_BODY["summary"]
    assert body["body"] == "Detailed fictional reply body"
    assert body["created_by"] == str(specialist.id)
    assert body["occurred_at"].startswith("2026-06-01T12:00:00")
    assert body["created_at"]
    # CommunicationOut carries no version: the caller refetches the case.
    assert "version" not in body

    rows = _rows(db_session, case.id)
    assert len(rows) == 1
    assert rows[0].mode is Mode.LIVE
    assert rows[0].created_by == specialist.id

    # D-48: the evidence write is a case mutation and bumps the token by one.
    assert reload_case(db_session, case.id).version == original_version + 1

    audits = audit_rows(db_session, case.id)
    assert [row.action for row in audits] == ["case.communication_added"]
    row = audits[0]
    assert row.entity_type == "case"
    assert row.entity_id == case.id
    assert row.before is None
    assert set(row.after) == {
        "communication_id",
        "channel",
        "direction",
        "occurred_at",
        "contractor_id",
        "version",
    }
    assert row.after["communication_id"] == body["id"]
    assert row.after["contractor_id"] == str(contractor.id)
    assert row.after["version"] == original_version + 1
    # The summary/body are case data, never duplicated into the audit trail.
    serialised = json.dumps(row.after)
    assert BASE_BODY["summary"] not in serialised
    assert "Detailed fictional reply body" not in serialised


def test_stale_token_is_409_and_writes_nothing(client, db_session: Session) -> None:
    _region, specialist, _manager, case, contractor = _setup(db_session)
    original_version = case.version

    response = client.post(
        communications_url(case),
        json=_body(case, version=original_version + 1, contractor_id=str(contractor.id)),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "STALE_VERSION"
    assert _rows(db_session, case.id) == []
    assert audit_rows(db_session, case.id) == []
    assert reload_case(db_session, case.id).version == original_version


def test_same_token_twice_second_is_409(client, db_session: Session) -> None:
    _region, specialist, _manager, case, _contractor = _setup(db_session)
    token = case.version

    first = client.post(
        communications_url(case),
        json=_body(case, version=token),
        headers=auth_headers(specialist),
    )
    assert first.status_code == 201, first.text

    second = client.post(
        communications_url(case),
        json=_body(case, version=token),
        headers=auth_headers(specialist),
    )
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "STALE_VERSION"

    assert len(_rows(db_session, case.id)) == 1
    assert reload_case(db_session, case.id).version == token + 1
    assert (
        len(
            [
                row
                for row in audit_rows(db_session, case.id)
                if row.action == "case.communication_added"
            ]
        )
        == 1
    )


def test_transition_token_taken_before_evidence_write_is_stale(client, db_session: Session) -> None:
    _region, specialist, _manager, case, _contractor = _setup(db_session)
    token = case.version

    created = client.post(
        communications_url(case),
        json=_body(case, version=token),
        headers=auth_headers(specialist),
    )
    assert created.status_code == 201, created.text

    stale = transition(client, case, specialist, "FAILED", version=token, reason="No lawful supply")
    assert stale.status_code == 409, stale.text
    assert stale.json()["code"] == "STALE_VERSION"

    refreshed = reload_case(db_session, case.id)
    accepted = transition(
        client,
        case,
        specialist,
        "FAILED",
        version=refreshed.version,
        reason="No lawful supply",
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["version"] == token + 2


def test_occurred_at_requires_an_explicit_offset(client, db_session: Session) -> None:
    _region, specialist, _manager, case, _contractor = _setup(db_session)

    naive = client.post(
        communications_url(case),
        json=_body(case, occurred_at="2026-06-01T12:00:00"),
        headers=auth_headers(specialist),
    )
    assert naive.status_code == 422, naive.text
    assert naive.json()["code"] == "VALIDATION_ERROR"

    offset = client.post(
        communications_url(case),
        json=_body(case, occurred_at="2026-06-01T14:00:00+02:00"),
        headers=auth_headers(specialist),
    )
    assert offset.status_code == 201, offset.text
    assert offset.json()["occurred_at"] == "2026-06-01T12:00:00Z" or offset.json()[
        "occurred_at"
    ].startswith("2026-06-01T12:00:00")


def test_body_is_closed_and_bounded(client, db_session: Session) -> None:
    _region, specialist, _manager, case, _contractor = _setup(db_session)
    original_version = case.version
    headers = auth_headers(specialist)

    invalid = [
        _body(case, channel="CARRIER_PIGEON"),
        _body(case, direction="SIDEWAYS"),
        _body(case, summary="   "),
        _body(case, summary="x" * 513),
        _body(case, body="y" * 4001),
        _body(case, created_by=str(specialist.id)),
        _body(case, mode="REPLAY"),
        _body(case, occurred_at="not-a-date"),
        _body(case, version=0),
    ]
    before = count_rows(db_session, Communication)
    for payload in invalid:
        response = client.post(communications_url(case), json=payload, headers=headers)
        assert response.status_code == 422, (payload, response.text)
        assert response.json()["code"] == "VALIDATION_ERROR"
    assert count_rows(db_session, Communication) == before
    assert audit_rows(db_session, case.id) == []
    # Rejected payloads never execute the guarded token update either.
    assert reload_case(db_session, case.id).version == original_version


def test_contractor_must_exist_in_the_case_mode(client, db_session: Session) -> None:
    _region, specialist, _manager, case, contractor = _setup(db_session)

    allowed = client.post(
        communications_url(case),
        json=_body(case, contractor_id=str(contractor.id)),
        headers=auth_headers(specialist),
    )
    assert allowed.status_code == 201, allowed.text

    current = reload_case(db_session, case.id)
    unknown = client.post(
        communications_url(case),
        json=_body(case, version=current.version, contractor_id=str(uuid.uuid4())),
        headers=auth_headers(specialist),
    )
    assert unknown.status_code == 422, unknown.text
    assert unknown.json()["code"] == "VALIDATION_ERROR"
    assert reload_case(db_session, case.id).version == current.version

    replay_contractor = make_contractor(db_session, mode=Mode.REPLAY)
    db_session.commit()
    cross_mode = client.post(
        communications_url(case),
        json=_body(case, version=current.version, contractor_id=str(replay_contractor.id)),
        headers=auth_headers(specialist),
    )
    assert cross_mode.status_code == 422, cross_mode.text


@pytest.mark.parametrize(
    "status",
    [
        OpportunityStatus.OPEN,
        OpportunityStatus.IN_PROGRESS,
        OpportunityStatus.IN_TRANSPORT,
        OpportunityStatus.FAILED,
        OpportunityStatus.CLOSED,
    ],
    ids=lambda value: value.value,
)
def test_allowed_in_every_case_status(
    client, db_session: Session, status: OpportunityStatus
) -> None:
    _region, specialist, _manager, case, _contractor = _setup(db_session, status=status)
    original_version = case.version

    response = client.post(
        communications_url(case),
        json=_body(case),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 201, response.text
    assert reload_case(db_session, case.id).version == original_version + 1


def test_authorization_401_403_404(client, db_session: Session) -> None:
    _region, _specialist, _manager, case, _contractor = _setup(db_session)
    other_region = make_region(db_session, "CHN-YUN")
    foreign = make_user(db_session, roles=["specialist"], region_ids=[other_region.id])
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()

    unauthenticated = client.post(communications_url(case), json=_body(case))
    assert unauthenticated.status_code == 401

    out_of_scope = client.post(
        communications_url(case), json=_body(case), headers=auth_headers(foreign)
    )
    assert out_of_scope.status_code == 403
    assert out_of_scope.json()["code"] == "FORBIDDEN"

    missing = client.post(
        f"{API}/cases/{uuid.uuid4()}/communications",
        json=_body(case),
        headers=auth_headers(foreign),
    )
    assert missing.status_code == 404

    allowed = client.post(communications_url(case), json=_body(case), headers=auth_headers(admin))
    assert allowed.status_code == 201, allowed.text


def test_append_only_surface_has_no_update_or_delete(client, db_session: Session) -> None:
    _region, specialist, _manager, case, _contractor = _setup(db_session)
    headers = auth_headers(specialist)
    created = client.post(communications_url(case), json=_body(case), headers=headers)
    assert created.status_code == 201

    for method in ("put", "delete", "patch"):
        response = getattr(client, method)(communications_url(case), headers=headers)
        assert response.status_code == 405, (method, response.text)

    assert count_rows(db_session, Communication) == 1
    assert actions_for(db_session, case.id) == ["case.communication_added"]


def test_replay_is_record_only(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AMZ", mode=Mode.REPLAY)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    case = make_case(db_session, region=region, mode=Mode.REPLAY)
    db_session.commit()

    response = client.post(
        communications_url(case),
        json=_body(case, channel="SMS", direction="INBOUND"),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 201, response.text

    rows = _rows(db_session, case.id)
    assert [row.mode for row in rows] == [Mode.REPLAY]
    assert rows[0].channel is CommunicationChannel.SMS
    assert rows[0].direction is CommunicationDirection.INBOUND
    # A communication never sends anything: no notification/outbox row appears.
    assert notification_rows(db_session) == []
