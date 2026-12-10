"""Human severity override: provenance, audit, RBAC and score immutability (D-39)."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from workflow_support import (
    API,
    LATER,
    NOW,
    audit_rows,
    auth_headers,
    link_alert,
    make_alert,
    make_case,
    make_region,
    make_run,
    make_user,
    notification_rows,
    override_url,
    reload_case,
    transition,
)

from app.models.enums import Mode, OpportunityStatus
from app.models.weather import WarningVersion
from app.priority.scoring import score_case
from app.priority.weights import resolve_weights

REASON = "Provider label overstated the risk for this salvage window"


def _setup(
    session: Session,
    *,
    status: OpportunityStatus = OpportunityStatus.IN_PROGRESS,
    with_alert: bool = True,
    severity: str | None = "Orange",
):
    region = make_region(session)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    components = score_case(
        computed_at=NOW,
        alerts=(),
        stock_gap=None,
        weights=resolve_weights(session, mode=Mode.LIVE, as_of=NOW),
    )
    case = make_case(
        session,
        region=region,
        status=status,
        owner=specialist,
        priority_score=components.score,
        priority_components=components.model_dump(mode="json"),
        confidence=components.confidence,
    )
    alert = None
    if with_alert:
        run = make_run(session)
        alert = make_alert(session, region=region, run=run, severity=severity)
        link_alert(session, case, alert)
    session.commit()
    return region, specialist, manager, case, alert


def _body(case, *, level: str = "HIGH", reason: str = REASON, **extra):
    payload = {
        "human_severity_override": level,
        "severity_override_reason": reason,
        "version": case.version,
    }
    payload.update(extra)
    return payload


def _components_snapshot(session: Session, case_id: uuid.UUID) -> tuple[str, str]:
    case = reload_case(session, case_id)
    return (
        str(case.priority_score),
        json.dumps(case.priority_components, sort_keys=True),
    )


def test_set_writes_all_five_columns_and_one_audit_row(client, db_session: Session) -> None:
    region, specialist, _manager, case, _alert = _setup(db_session)

    response = client.put(
        override_url(region, case),
        json=_body(case),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["human_severity_override"] == "HIGH"
    assert body["human_severity_override_raw"] == "Orange"
    assert body["severity_override_reason"] == REASON
    assert body["severity_override_by"] == str(specialist.id)
    assert body["severity_override_at"] is not None
    assert body["version"] == case.version + 1

    stored = reload_case(db_session, case.id)
    assert stored.human_severity_override == "HIGH"
    assert stored.human_severity_override_raw == "Orange"
    assert stored.severity_override_by == specialist.id
    assert stored.severity_override_at is not None

    rows = audit_rows(db_session, case.id)
    assert [row.action for row in rows] == ["case.severity_override_set"]
    row = rows[0]
    assert row.actor_type.value == "USER"
    assert row.actor_id == specialist.id
    assert row.before == {
        "human_severity_override": None,
        "human_severity_override_raw": None,
        "severity_override_reason": None,
        "severity_override_by": None,
        "severity_override_at": None,
    }
    assert row.after["human_severity_override"] == "HIGH"
    assert row.after["human_severity_override_raw"] == "Orange"
    assert row.after["severity_override_by"] == str(specialist.id)

    # The override is display/triage only: no notification is produced.
    assert notification_rows(db_session, entity_id=case.id) == []


def test_raw_snapshot_is_null_without_a_trigger_alert(client, db_session: Session) -> None:
    region, specialist, _manager, case, _alert = _setup(db_session, with_alert=False)

    response = client.put(
        override_url(region, case),
        json=_body(case, level="EXTREME"),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 200, response.text
    assert response.json()["human_severity_override_raw"] is None


def test_raw_snapshot_uses_the_earliest_trigger_alert(client, db_session: Session) -> None:
    region, specialist, _manager, case, _alert = _setup(db_session)
    run = make_run(db_session)
    later = make_alert(db_session, region=region, run=run, severity="Red", fetched_at=LATER)
    link_alert(db_session, case, later)
    db_session.commit()

    response = client.put(
        override_url(region, case),
        json=_body(case),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 200, response.text
    assert response.json()["human_severity_override_raw"] == "Orange"


def test_override_never_rewrites_alert_provenance(client, db_session: Session) -> None:
    region, specialist, _manager, case, alert = _setup(db_session)

    response = client.put(
        override_url(region, case),
        json=_body(case),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 200, response.text

    db_session.expire_all()
    stored_alert = db_session.get(type(alert), alert.id)
    assert stored_alert is not None
    assert stored_alert.severity == "Orange"
    versions = db_session.scalar(select(func.count()).select_from(WarningVersion))
    assert versions == 0


def test_override_leaves_the_score_byte_identical(client, db_session: Session) -> None:
    region, specialist, _manager, case, _alert = _setup(db_session)
    before = _components_snapshot(db_session, case.id)

    set_response = client.put(
        override_url(region, case),
        json=_body(case),
        headers=auth_headers(specialist),
    )
    assert set_response.status_code == 200, set_response.text
    assert _components_snapshot(db_session, case.id) == before

    clear_response = client.delete(override_url(region, case), headers=auth_headers(specialist))
    assert clear_response.status_code == 200, clear_response.text
    assert _components_snapshot(db_session, case.id) == before
    assert (
        set_response.json()["priority_components"] == clear_response.json()["priority_components"]
    )


def test_stale_version_is_conflict(client, db_session: Session) -> None:
    region, specialist, _manager, case, _alert = _setup(db_session)

    response = client.put(
        override_url(region, case),
        json=_body(case, version=case.version + 1),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "STALE_VERSION"
    assert audit_rows(db_session, case.id) == []


@pytest.mark.parametrize(
    "status",
    [OpportunityStatus.CLOSED, OpportunityStatus.FAILED],
    ids=lambda item: item.value,
)
def test_terminal_case_rejects_the_override(
    client, db_session: Session, status: OpportunityStatus
) -> None:
    region, specialist, _manager, case, _alert = _setup(db_session, status=status)

    response = client.put(
        override_url(region, case),
        json=_body(case),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "TERMINAL_CASE"
    assert reload_case(db_session, case.id).human_severity_override is None


@pytest.mark.parametrize(
    "status",
    [OpportunityStatus.OPEN, OpportunityStatus.IN_PROGRESS, OpportunityStatus.IN_TRANSPORT],
    ids=lambda item: item.value,
)
def test_pre_terminal_statuses_accept_the_override(
    client, db_session: Session, status: OpportunityStatus
) -> None:
    region, specialist, _manager, case, _alert = _setup(db_session, status=status)

    response = client.put(
        override_url(region, case),
        json=_body(case, level="LOW"),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 200, response.text
    assert response.json()["human_severity_override"] == "LOW"


def test_rbac_denies_admin_alone_and_out_of_region(client, db_session: Session) -> None:
    region, _specialist, _manager, case, _alert = _setup(db_session)
    other_region = make_region(db_session, "CHN-YUN")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    foreign_specialist = make_user(db_session, roles=["specialist"], region_ids=[other_region.id])
    foreign_manager = make_user(db_session, roles=["manager"], region_ids=[other_region.id])
    db_session.commit()

    for user in (admin, foreign_specialist, foreign_manager):
        response = client.put(
            override_url(region, case),
            json=_body(case),
            headers=auth_headers(user),
        )
        assert response.status_code == 403, (user.roles, response.text)
        assert response.json()["code"] == "FORBIDDEN"

    multi_role = make_user(db_session, roles=["admin", "manager"], region_ids=[region.id])
    db_session.commit()
    allowed = client.put(
        override_url(region, case),
        json=_body(case),
        headers=auth_headers(multi_role),
    )
    assert allowed.status_code == 200, allowed.text


def test_nested_region_must_match_the_case_region(client, db_session: Session) -> None:
    region, _specialist, manager, case, _alert = _setup(db_session)
    other_region = make_region(db_session, "LAT-GULF")
    manager.region_ids = [str(region.id), str(other_region.id)]
    db_session.commit()

    mismatched = client.put(
        f"{API}/regions/{other_region.id}/cases/{case.id}/severity-override",
        json=_body(case),
        headers=auth_headers(manager),
    )
    assert mismatched.status_code == 404, mismatched.text

    missing = client.put(
        f"{API}/regions/{region.id}/cases/{uuid.uuid4()}/severity-override",
        json=_body(case),
        headers=auth_headers(manager),
    )
    assert missing.status_code == 404


def test_request_body_is_closed_and_validated(client, db_session: Session) -> None:
    region, specialist, _manager, case, _alert = _setup(db_session)
    headers = auth_headers(specialist)

    for payload in (
        _body(case, human_severity_override_raw="Orange"),
        _body(case, severity_override_by=str(specialist.id)),
        _body(case, severity_override_at=NOW.isoformat()),
        _body(case, level="CRITICAL"),
        _body(case, reason="too short"),
        _body(case, reason="           "),
        _body(case, reason="x" * 501),
        _body(case, version=2_147_483_648),
    ):
        response = client.put(override_url(region, case), json=payload, headers=headers)
        assert response.status_code == 422, (payload, response.text)
        assert response.json()["code"] == "VALIDATION_ERROR"

    assert audit_rows(db_session, case.id) == []


def test_clear_nulls_all_five_and_keeps_the_before_snapshot(client, db_session: Session) -> None:
    region, specialist, _manager, case, _alert = _setup(db_session)
    headers = auth_headers(specialist)
    set_response = client.put(override_url(region, case), json=_body(case), headers=headers)
    assert set_response.status_code == 200
    set_body = set_response.json()

    response = client.delete(
        override_url(region, case), params={"reason": "Provider label stands"}, headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    for field in (
        "human_severity_override",
        "human_severity_override_raw",
        "severity_override_reason",
        "severity_override_by",
        "severity_override_at",
    ):
        assert body[field] is None

    cleared = [
        row
        for row in audit_rows(db_session, case.id)
        if row.action == "case.severity_override_cleared"
    ]
    assert len(cleared) == 1
    assert cleared[0].before["human_severity_override"] == set_body["human_severity_override"]
    assert cleared[0].before["human_severity_override_raw"] == "Orange"
    assert cleared[0].before["severity_override_reason"] == REASON
    assert cleared[0].after == {"reason": "Provider label stands", "version": 3}


def test_override_bumps_the_version_and_stales_old_tokens(client, db_session: Session) -> None:
    region, specialist, _manager, case, _alert = _setup(db_session)
    headers = auth_headers(specialist)
    original_version = case.version

    first = client.put(override_url(region, case), json=_body(case), headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["version"] == original_version + 1
    set_row = audit_rows(db_session, case.id)[0]
    assert set_row.after["version"] == original_version + 1

    replay_of_old_token = client.put(override_url(region, case), json=_body(case), headers=headers)
    assert replay_of_old_token.status_code == 409, replay_of_old_token.text
    assert replay_of_old_token.json()["code"] == "STALE_VERSION"

    # One token across mutations: a transition carrying the pre-override version
    # is stale; the bumped version is accepted.
    stale_transition = transition(
        client, case, specialist, "FAILED", version=original_version, reason="No supply"
    )
    assert stale_transition.status_code == 409, stale_transition.text
    assert stale_transition.json()["code"] == "STALE_VERSION"

    accepted = transition(
        client,
        case,
        specialist,
        "FAILED",
        version=original_version + 1,
        reason="No supply",
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["version"] == original_version + 2
    assert accepted.json()["closure_reason"] == "No supply"


def test_clear_bumps_the_version_and_stales_old_tokens(client, db_session: Session) -> None:
    region, specialist, _manager, case, _alert = _setup(db_session)
    headers = auth_headers(specialist)
    original_version = case.version
    assert (
        client.put(override_url(region, case), json=_body(case), headers=headers).status_code == 200
    )

    cleared = client.delete(
        override_url(region, case),
        params={"version": original_version + 1},
        headers=headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["version"] == original_version + 2
    cleared_row = next(
        row
        for row in audit_rows(db_session, case.id)
        if row.action == "case.severity_override_cleared"
    )
    assert cleared_row.after["version"] == original_version + 2

    replay_of_old_token = client.delete(
        override_url(region, case),
        params={"version": original_version + 1},
        headers=headers,
    )
    assert replay_of_old_token.status_code == 409, replay_of_old_token.text
    assert replay_of_old_token.json()["code"] == "STALE_VERSION"

    stale_transition = transition(
        client,
        case,
        specialist,
        "FAILED",
        version=original_version + 1,
        reason="No supply",
    )
    assert stale_transition.status_code == 409
    assert stale_transition.json()["code"] == "STALE_VERSION"

    accepted = transition(
        client,
        case,
        specialist,
        "FAILED",
        version=original_version + 2,
        reason="No supply",
    )
    assert accepted.status_code == 200, accepted.text


def test_clear_without_an_active_override_is_conflict(client, db_session: Session) -> None:
    region, specialist, _manager, case, _alert = _setup(db_session)

    response = client.delete(override_url(region, case), headers=auth_headers(specialist))
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "OVERRIDE_NOT_SET"


def test_clear_version_check_and_terminal_guard(client, db_session: Session) -> None:
    region, specialist, _manager, case, _alert = _setup(db_session)
    headers = auth_headers(specialist)
    first = client.put(override_url(region, case), json=_body(case), headers=headers)
    assert first.status_code == 200, first.text

    stale = client.delete(override_url(region, case), params={"version": 99}, headers=headers)
    assert stale.status_code == 409
    assert stale.json()["code"] == "STALE_VERSION"

    case.status = OpportunityStatus.CLOSED
    db_session.commit()
    terminal = client.delete(override_url(region, case), headers=headers)
    assert terminal.status_code == 409
    assert terminal.json()["code"] == "TERMINAL_CASE"


def test_override_is_mode_scoped(client, db_session: Session) -> None:
    replay_region = make_region(db_session, mode=Mode.REPLAY)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[replay_region.id])
    case = make_case(
        db_session,
        region=replay_region,
        status=OpportunityStatus.IN_PROGRESS,
        owner=specialist,
        mode=Mode.REPLAY,
    )
    db_session.commit()

    response = client.put(
        override_url(replay_region, case),
        params={"mode": "REPLAY"},
        json=_body(case),
        headers=auth_headers(specialist),
    )
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "REPLAY"

    live_lookup = client.put(
        override_url(replay_region, case),
        params={"mode": "LIVE"},
        json=_body(case),
        headers=auth_headers(specialist),
    )
    assert live_lookup.status_code == 404
