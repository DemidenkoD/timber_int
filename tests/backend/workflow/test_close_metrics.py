"""Close inputs on ``IN_TRANSPORT -> CLOSED``: required, forbidden, immutable."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session
from workflow_support import (
    VALID_ITEMS,
    audit_rows,
    auth_headers,
    make_case,
    make_communication,
    make_contractor,
    make_region,
    make_review,
    make_user,
    reload_case,
    transition,
)

from app.models.enums import OpportunityStatus


def _base(session: Session, status: OpportunityStatus = OpportunityStatus.IN_TRANSPORT):
    region = make_region(session)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    contractor = make_contractor(session, region=region)
    case = make_case(
        session,
        region=region,
        status=status,
        owner=specialist,
        confirmation_reference="PO-TEST-0001",
        confirmed_at=None,
    )
    make_communication(session, case, created_by=specialist, contractor=contractor)
    make_review(session, case, items=[dict(item) for item in VALID_ITEMS])
    session.commit()
    return region, specialist, manager, case


def _transition_rows(session: Session, case_id):
    return [row for row in audit_rows(session, case_id) if row.action == "case.transitioned"]


@pytest.mark.parametrize(
    "close",
    [
        {},
        {"acquired_volume_m3": 120.5},
        {"effort_hours": 36.25},
    ],
    ids=["missing-both", "missing-effort", "missing-volume"],
)
def test_close_requires_both_metrics(client, db_session: Session, close: dict) -> None:
    _region, _specialist, manager, case = _base(db_session)

    response = transition(client, case, manager, "CLOSED", reason="Salvage completed", **close)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert reload_case(db_session, case.id).status is OpportunityStatus.IN_TRANSPORT


@pytest.mark.parametrize("volume", [0, -1.0])
def test_close_requires_a_positive_acquired_volume(
    client, db_session: Session, volume: float
) -> None:
    _region, _specialist, manager, case = _base(db_session)

    response = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Salvage completed",
        acquired_volume_m3=volume,
        effort_hours=1,
    )
    assert response.status_code == 422, response.text
    assert reload_case(db_session, case.id).status is OpportunityStatus.IN_TRANSPORT


def test_close_stores_both_metrics_in_one_transition(client, db_session: Session) -> None:
    _region, _specialist, manager, case = _base(db_session)

    response = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Salvage completed",
        acquired_volume_m3=120.5,
        effort_hours=36.25,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "CLOSED"
    assert body["outcome"] == "SUCCESS"
    assert body["acquired_volume_m3"] == pytest.approx(120.5)
    assert body["effort_hours"] == pytest.approx(36.25)
    assert body["closed_at"] is not None
    assert body["closure_reason"] == "Salvage completed"

    rows = _transition_rows(db_session, case.id)
    assert len(rows) == 1
    assert rows[0].after["acquired_volume_m3"] == pytest.approx(120.5)
    assert rows[0].after["effort_hours"] == pytest.approx(36.25)
    assert rows[0].after["closure_reason"] == "Salvage completed"


def test_failed_case_is_terminal_and_carries_no_metrics(client, db_session: Session) -> None:
    _region, specialist, manager, _case = _base(db_session)
    failed = make_case(
        db_session,
        region=_region,
        status=OpportunityStatus.IN_PROGRESS,
        owner=specialist,
    )
    contractor = make_contractor(db_session, region=_region)
    make_communication(db_session, failed, created_by=specialist, contractor=contractor)
    db_session.commit()

    response = transition(client, failed, specialist, "FAILED", reason="No lawful supply")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "FAILED"
    assert body["acquired_volume_m3"] is None
    assert body["effort_hours"] is None
    assert body["closed_at"] is not None
    assert body["closure_reason"] == "No lawful supply"

    second = transition(
        client,
        failed,
        manager,
        "CLOSED",
        reason="Try to close",
        acquired_volume_m3=1,
        effort_hours=1,
    )
    assert second.status_code == 409
    assert second.json()["code"] == "TERMINAL_CASE"


@pytest.mark.parametrize(
    "source,target,actor_role,reason,confirmation",
    [
        ("OPEN", "IN_PROGRESS", "specialist", None, None),
        ("IN_PROGRESS", "IN_TRANSPORT", "manager", "Confirm", True),
        ("IN_PROGRESS", "FAILED", "specialist", "Not viable", None),
    ],
    ids=["open-in-progress", "in-progress-transport", "in-progress-failed"],
)
def test_metrics_are_rejected_on_non_close_transitions(
    client,
    db_session: Session,
    source: str,
    target: str,
    actor_role: str,
    reason: str | None,
    confirmation: bool | None,
) -> None:
    region = make_region(db_session)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    contractor = make_contractor(db_session, region=region)
    case = make_case(db_session, region=region, status=OpportunityStatus(source), owner=specialist)
    make_communication(db_session, case, created_by=specialist, contractor=contractor)
    if target == "IN_TRANSPORT":
        make_review(db_session, case, items=[dict(item) for item in VALID_ITEMS])
    db_session.commit()
    actor = manager if actor_role == "manager" else specialist

    extra: dict = {}
    if confirmation:
        extra = {
            "confirmation_reference": "PO-NOT-A-CLOSE",
            "confirmed_at": "2026-06-01",
        }
    for metrics in (
        {"effort_hours": 1.0},
        {"acquired_volume_m3": 1.0},
        {"species_lines": []},
    ):
        response = transition(client, case, actor, target, reason=reason, **extra, **metrics)
        assert response.status_code == 422, (source, target, metrics, response.text)
        assert response.json()["code"] == "VALIDATION_ERROR"


def test_metric_column_bounds_are_422(client, db_session: Session) -> None:
    _region, _specialist, manager, case = _base(db_session)
    original = reload_case(db_session, case.id)

    for volume, effort in (
        (1_000_000_000, 10),
        (10, 1_000_000),
        (0, -0.01),
        (10, 10.123),
        (1.2345, 10),
    ):
        response = transition(
            client,
            case,
            manager,
            "CLOSED",
            reason="Salvage completed",
            acquired_volume_m3=volume,
            effort_hours=effort,
        )
        assert response.status_code == 422, (volume, effort, response.text)
        assert response.json()["code"] == "VALIDATION_ERROR"

    too_long_reason = transition(
        client, case, manager, "CLOSED", reason="x" * 501, acquired_volume_m3=1, effort_hours=1
    )
    assert too_long_reason.status_code == 422, too_long_reason.text

    assert reload_case(db_session, case.id).status == original.status
    assert reload_case(db_session, case.id).version == original.version


def test_closed_metrics_are_immutable_after_the_close(client, db_session: Session) -> None:
    _region, _specialist, manager, case = _base(db_session)
    closed = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Salvage completed",
        acquired_volume_m3=150.25,
        effort_hours=40.0,
    )
    assert closed.status_code == 200, closed.text

    second = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Second close attempt",
        acquired_volume_m3=1.0,
        effort_hours=1.0,
    )
    assert second.status_code == 409
    assert second.json()["code"] == "TERMINAL_CASE"

    stored = reload_case(db_session, case.id)
    assert float(stored.acquired_volume_m3) == pytest.approx(150.25)
    assert float(stored.effort_hours) == pytest.approx(40.0)
    assert len(_transition_rows(db_session, case.id)) == 1


def test_close_is_region_scoped(client, db_session: Session) -> None:
    _region, _specialist, _manager, case = _base(db_session)
    other_region = make_region(db_session, "LAT-GULF")
    foreign = make_user(db_session, roles=["manager"], region_ids=[other_region.id])
    db_session.commit()

    response = client.post(
        f"/api/v1/cases/{case.id}/transition",
        json={
            "to": "CLOSED",
            "version": case.version,
            "reason": "Salvage completed",
            "acquired_volume_m3": 10,
            "effort_hours": 2,
        },
        headers=auth_headers(foreign),
    )
    assert response.status_code == 403
    assert reload_case(db_session, case.id).status is OpportunityStatus.IN_TRANSPORT


def test_transport_reason_is_audit_only_and_close_sets_closure_reason(
    client, db_session: Session
) -> None:
    region = make_region(db_session)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    contractor = make_contractor(db_session, region=region)
    case = make_case(
        db_session, region=region, status=OpportunityStatus.IN_PROGRESS, owner=specialist
    )
    make_communication(db_session, case, created_by=specialist, contractor=contractor)
    make_review(db_session, case, items=[dict(item) for item in VALID_ITEMS])
    db_session.commit()

    confirmed = transition(
        client,
        case,
        manager,
        "IN_TRANSPORT",
        reason="Confirmation note",
        confirmation_reference="PO-CONFIRM",
        confirmed_at="2026-06-01",
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["closure_reason"] is None
    assert reload_case(db_session, case.id).closure_reason is None

    closed = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Close note",
        acquired_volume_m3=1,
        effort_hours=1,
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["closure_reason"] == "Close note"
    assert reload_case(db_session, case.id).closure_reason == "Close note"

    reasons = [row.after["reason"] for row in _transition_rows(db_session, case.id)]
    assert reasons == ["Confirmation note", "Close note"]
