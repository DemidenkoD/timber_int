"""Metric adjustment on a closed case: audited, single row, no new table (D-40)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from workflow_support import (
    NOW,
    audit_rows,
    auth_headers,
    make_case,
    make_region,
    make_user,
    metric_url,
    notification_rows,
    reload_case,
)

from app.models.enums import Mode, OpportunityStatus
from app.models.system import AuditLog

REASON = "Corrected from the weighbridge ticket after reconciliation"


def _closed(session: Session, **metrics):
    region = make_region(session)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    case = make_case(
        session,
        region=region,
        status=OpportunityStatus.CLOSED,
        owner=specialist,
        closed_at=NOW,
        closure_reason="Salvage completed",
        **metrics,
    )
    session.commit()
    return region, specialist, manager, case


def _body(case, *, field: str = "effort_hours", value: float = 44.5, reason: str = REASON, **extra):
    payload = {
        "field": field,
        "value": value,
        "reason": reason,
        "version": case.version,
    }
    payload.update(extra)
    return payload


def test_manager_can_adjust_effort_on_a_closed_case(client, db_session: Session) -> None:
    region, _specialist, manager, case = _closed(
        db_session, acquired_volume_m3=120.5, effort_hours=36.25
    )
    original_version = case.version

    response = client.post(
        metric_url(region, case),
        json=_body(case),
        headers=auth_headers(manager),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["effort_hours"] == pytest.approx(44.5)
    assert body["acquired_volume_m3"] == pytest.approx(120.5)
    assert body["status"] == "CLOSED"
    assert body["version"] == original_version + 1

    stored = reload_case(db_session, case.id)
    assert float(stored.effort_hours) == pytest.approx(44.5)

    rows = audit_rows(db_session, case.id)
    assert [row.action for row in rows] == ["case.metric_adjusted"]
    row = rows[0]
    assert row.actor_id == manager.id
    assert row.before == {
        "acquired_volume_m3": pytest.approx(120.5),
        "effort_hours": pytest.approx(36.25),
    }
    assert row.after["effort_hours"] == pytest.approx(44.5)
    assert row.after["reason"] == REASON
    assert row.after["version"] == original_version + 1

    # No new table, no notification: audit is the history.
    assert notification_rows(db_session, entity_id=case.id) == []
    total_audit = db_session.scalar(select(func.count()).select_from(AuditLog))
    assert total_audit == 1


def test_volume_can_be_corrected_when_it_was_recorded(client, db_session: Session) -> None:
    region, _specialist, manager, case = _closed(
        db_session, acquired_volume_m3=120.5, effort_hours=10
    )

    response = client.post(
        metric_url(region, case),
        json=_body(case, field="acquired_volume_m3", value=150.25),
        headers=auth_headers(manager),
    )
    assert response.status_code == 200, response.text
    assert response.json()["acquired_volume_m3"] == pytest.approx(150.25)
    assert float(reload_case(db_session, case.id).acquired_volume_m3) == pytest.approx(150.25)


def test_adjustment_bumps_the_version_and_stales_old_tokens(client, db_session: Session) -> None:
    region, _specialist, manager, case = _closed(
        db_session, acquired_volume_m3=100, effort_hours=10
    )
    headers = auth_headers(manager)
    original_version = case.version

    first = client.post(metric_url(region, case), json=_body(case), headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["version"] == original_version + 1
    assert audit_rows(db_session, case.id)[0].after["version"] == original_version + 1

    replay_of_old_token = client.post(
        metric_url(region, case), json=_body(case, value=55.0), headers=headers
    )
    assert replay_of_old_token.status_code == 409, replay_of_old_token.text
    assert replay_of_old_token.json()["code"] == "STALE_VERSION"
    assert float(reload_case(db_session, case.id).effort_hours) == pytest.approx(44.5)

    accepted = client.post(
        metric_url(region, case),
        json=_body(case, value=55.0, version=original_version + 1),
        headers=headers,
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["version"] == original_version + 2
    assert accepted.json()["effort_hours"] == pytest.approx(55.0)


def test_volume_never_recorded_is_conflict(client, db_session: Session) -> None:
    region, _specialist, manager, case = _closed(db_session, effort_hours=10)

    response = client.post(
        metric_url(region, case),
        json=_body(case, field="acquired_volume_m3", value=5),
        headers=auth_headers(manager),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "METRIC_NOT_RECORDED"
    assert reload_case(db_session, case.id).acquired_volume_m3 is None
    assert audit_rows(db_session, case.id) == []


@pytest.mark.parametrize(
    "status",
    [
        OpportunityStatus.OPEN,
        OpportunityStatus.IN_PROGRESS,
        OpportunityStatus.IN_TRANSPORT,
        OpportunityStatus.FAILED,
    ],
    ids=lambda item: item.value,
)
def test_only_a_closed_case_can_be_adjusted(
    client, db_session: Session, status: OpportunityStatus
) -> None:
    region = make_region(db_session)
    manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    case = make_case(db_session, region=region, status=status)
    db_session.commit()

    response = client.post(
        metric_url(region, case),
        json=_body(case, field="effort_hours", value=1),
        headers=auth_headers(manager),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "CASE_NOT_CLOSED"


def test_rbac_is_manager_only_and_region_scoped(client, db_session: Session) -> None:
    region, specialist, _manager, case = _closed(
        db_session, acquired_volume_m3=100, effort_hours=10
    )
    other_region = make_region(db_session, "IND-DEO")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    foreign_manager = make_user(db_session, roles=["manager"], region_ids=[other_region.id])
    db_session.commit()

    for user in (specialist, admin, foreign_manager):
        response = client.post(
            metric_url(region, case),
            json=_body(case),
            headers=auth_headers(user),
        )
        assert response.status_code == 403, (user.roles, response.text)
        assert response.json()["code"] == "FORBIDDEN"

    assert audit_rows(db_session, case.id) == []


def test_stale_version_is_conflict(client, db_session: Session) -> None:
    region, _specialist, manager, case = _closed(
        db_session, acquired_volume_m3=100, effort_hours=10
    )

    response = client.post(
        metric_url(region, case),
        json=_body(case, version=case.version + 5),
        headers=auth_headers(manager),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "STALE_VERSION"


def test_validation_and_nested_lookup(client, db_session: Session) -> None:
    region, _specialist, manager, case = _closed(
        db_session, acquired_volume_m3=100, effort_hours=10
    )
    other_region = make_region(db_session, "LAT-GULF")
    manager.region_ids = [str(region.id), str(other_region.id)]
    db_session.commit()
    headers = auth_headers(manager)

    for payload in (
        _body(case, reason="short"),
        _body(case, reason="          "),
        _body(case, reason="y" * 501),
        _body(case, field="duration", value=1),
        _body(case, field="acquired_volume_m3", value=1.2345),
        _body(case, field="acquired_volume_m3", value=1_000_000_000),
        _body(case, field="effort_hours", value=1.234),
        _body(case, field="effort_hours", value=1_000_000),
        _body(case, value=-1),
        _body(case, version=2_147_483_648),
        _body(case, extra_field="nope"),
    ):
        response = client.post(metric_url(region, case), json=payload, headers=headers)
        assert response.status_code == 422, (payload, response.text)
        assert response.json()["code"] == "VALIDATION_ERROR"

    mismatched = client.post(
        f"/api/v1/regions/{other_region.id}/cases/{case.id}/metric-adjustment",
        json=_body(case),
        headers=headers,
    )
    assert mismatched.status_code == 404

    unknown = client.post(
        f"/api/v1/regions/{region.id}/cases/{uuid.uuid4()}/metric-adjustment",
        json=_body(case),
        headers=headers,
    )
    assert unknown.status_code == 404


def test_adjustment_is_mode_scoped(client, db_session: Session) -> None:
    replay_region = make_region(db_session, mode=Mode.REPLAY)
    manager = make_user(db_session, roles=["manager"], region_ids=[replay_region.id])
    case = make_case(
        db_session,
        region=replay_region,
        status=OpportunityStatus.CLOSED,
        mode=Mode.REPLAY,
        closed_at=NOW,
        acquired_volume_m3=50,
        effort_hours=5,
    )
    db_session.commit()

    response = client.post(
        metric_url(replay_region, case),
        params={"mode": "REPLAY"},
        json=_body(case),
        headers=auth_headers(manager),
    )
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "REPLAY"
    assert audit_rows(db_session, case.id)[0].mode == Mode.REPLAY

    live_lookup = client.post(
        metric_url(replay_region, case),
        params={"mode": "LIVE"},
        json=_body(case),
        headers=auth_headers(manager),
    )
    assert live_lookup.status_code == 404
