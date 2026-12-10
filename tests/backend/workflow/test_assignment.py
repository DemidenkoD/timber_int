"""OPEN -> IN_PROGRESS assignment rules, audit and CASE_ASSIGNED (ADR-0020 §3.1)."""

from __future__ import annotations

from sqlalchemy.orm import Session
from workflow_support import (
    NOW,
    actions_for,
    audit_rows,
    make_case,
    make_communication,
    make_contractor,
    make_region,
    make_user,
    notification_rows,
    reload_case,
    transition,
)

from app.models.enums import Mode, OpportunityStatus
from app.workflow import service


def _base(session: Session):
    region = make_region(session)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    contractor = make_contractor(session, region=region)
    case = make_case(session, region=region)
    make_communication(session, case, created_by=specialist, contractor=contractor)
    session.commit()
    return region, specialist, manager, case, contractor


def test_specialist_self_assignment_records_owner_audit_and_notification(
    client, db_session: Session
) -> None:
    _region, specialist, _manager, case, _contractor = _base(db_session)

    response = transition(client, case, specialist, "IN_PROGRESS")
    assert response.status_code == 200, response.text
    assert response.json()["owner_id"] == str(specialist.id)

    rows = audit_rows(db_session, case.id)
    assert sorted(row.action for row in rows) == ["case.assigned", "case.transitioned"]
    assigned = next(row for row in rows if row.action == "case.assigned")
    assert assigned.after["owner_id"] == str(specialist.id)
    assert assigned.after["version"] == 2

    notifications = notification_rows(db_session, entity_id=case.id)
    assert len(notifications) == 1
    row = notifications[0]
    assert row.type == "CASE_ASSIGNED"
    assert row.entity_type == "ACQUISITION_OPPORTUNITY"
    assert row.user_id == specialist.id
    # Dedup key is sha256(user_id|type|entity_type|entity_id|change_version).
    from app.notifications.service import notification_dedup_key

    assert row.dedup_key == notification_dedup_key(
        specialist.id, "CASE_ASSIGNED", "ACQUISITION_OPPORTUNITY", case.id, "2"
    )


def test_manager_may_name_another_specialist(client, db_session: Session) -> None:
    region, _specialist, manager, case, _contractor = _base(db_session)
    target = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = transition(client, case, manager, "IN_PROGRESS", owner_id=str(target.id))
    assert response.status_code == 200, response.text
    assert response.json()["owner_id"] == str(target.id)
    assert notification_rows(db_session, entity_id=case.id)[0].user_id == target.id


def test_manager_may_name_a_manager(client, db_session: Session) -> None:
    region, _specialist, manager, case, _contractor = _base(db_session)
    target = make_user(db_session, roles=["manager", "specialist"], region_ids=[region.id])
    db_session.commit()

    response = transition(client, case, manager, "IN_PROGRESS", owner_id=str(target.id))
    assert response.status_code == 200, response.text
    assert response.json()["owner_id"] == str(target.id)


def test_specialist_cannot_name_someone_else(client, db_session: Session) -> None:
    region, specialist, _manager, case, _contractor = _base(db_session)
    other = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = transition(client, case, specialist, "IN_PROGRESS", owner_id=str(other.id))
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert actions_for(db_session, case.id) == []


def test_target_without_region_access_is_rejected(client, db_session: Session) -> None:
    _region, _specialist, manager, case, _contractor = _base(db_session)
    other_region = make_region(db_session, "CHN-YUN")
    foreign = make_user(db_session, roles=["specialist"], region_ids=[other_region.id])
    db_session.commit()

    response = transition(client, case, manager, "IN_PROGRESS", owner_id=str(foreign.id))
    assert response.status_code == 422
    assert "region" in response.json()["message"].lower()


def test_target_must_hold_an_operational_role(client, db_session: Session) -> None:
    region, _specialist, manager, case, _contractor = _base(db_session)
    admin = make_user(db_session, roles=["admin"], region_ids=[region.id])
    inactive = make_user(db_session, roles=["specialist"], region_ids=[region.id], active=False)
    db_session.commit()

    for owner_id in (str(admin.id), str(inactive.id), "00000000-0000-0000-0000-000000000001"):
        response = transition(client, case, manager, "IN_PROGRESS", owner_id=owner_id)
        assert response.status_code == 422, (owner_id, response.text)


def test_owner_id_is_rejected_on_other_transitions(client, db_session: Session) -> None:
    region, specialist, manager, _case, contractor = _base(db_session)
    progress = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.IN_PROGRESS,
        owner=specialist,
    )
    make_communication(db_session, progress, created_by=specialist, contractor=contractor)
    db_session.commit()

    response = transition(
        client,
        progress,
        specialist,
        "FAILED",
        reason="Duplicate lead",
        owner_id=str(manager.id),
    )
    assert response.status_code == 422, response.text
    assert "owner_id" in response.json()["message"]


def test_unchanged_owner_does_not_reassign(client, db_session: Session) -> None:
    _region, specialist, _manager, case, _contractor = _base(db_session)
    case.owner_id = specialist.id
    db_session.commit()

    response = transition(client, case, specialist, "IN_PROGRESS")
    assert response.status_code == 200, response.text
    assert response.json()["owner_id"] == str(specialist.id)
    assert actions_for(db_session, case.id) == ["case.transitioned"]
    assert notification_rows(db_session, entity_id=case.id) == []


def test_assignment_notification_is_deduplicated_per_version(db_session: Session) -> None:
    _region, specialist, _manager, case, _contractor = _base(db_session)

    first = service.emit_case_assigned(
        db_session, case=case, owner_id=specialist.id, version=2, now=NOW
    )
    duplicate = service.emit_case_assigned(
        db_session, case=case, owner_id=specialist.id, version=2, now=NOW
    )
    reassigned = service.emit_case_assigned(
        db_session, case=case, owner_id=specialist.id, version=3, now=NOW
    )
    db_session.commit()

    assert first is True
    assert duplicate is False
    assert reassigned is True
    assert len(notification_rows(db_session, entity_id=case.id)) == 2


def test_assignment_is_scoped_to_the_case_mode(client, db_session: Session) -> None:
    region = make_region(db_session, mode=Mode.REPLAY)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    contractor = make_contractor(db_session, region=region)
    case = make_case(db_session, region=region, mode=Mode.REPLAY)
    make_communication(db_session, case, created_by=specialist, contractor=contractor)
    db_session.commit()

    response = transition(client, case, specialist, "IN_PROGRESS")
    assert response.status_code == 200, response.text
    notifications = notification_rows(db_session, entity_id=case.id)
    assert [row.mode for row in notifications] == [Mode.REPLAY]
    assert reload_case(db_session, case.id).owner_id == specialist.id


def test_assignment_expands_a_live_stored_scope_to_the_replay_region(
    client, db_session: Session
) -> None:
    """Region scope is keyed by code, so a LIVE-stored specialist covers REPLAY."""

    live_region = make_region(db_session, "SEA-ISL", mode=Mode.LIVE)
    replay_region = make_region(db_session, "SEA-ISL", mode=Mode.REPLAY)
    other_region = make_region(db_session, "CHN-YUN", mode=Mode.LIVE)
    manager = make_user(db_session, roles=["manager"], region_ids=[live_region.id])
    target = make_user(db_session, roles=["specialist"], region_ids=[live_region.id])
    foreign = make_user(db_session, roles=["specialist"], region_ids=[other_region.id])
    contractor = make_contractor(db_session, region=replay_region)
    case = make_case(db_session, region=replay_region, mode=Mode.REPLAY)
    make_communication(db_session, case, created_by=target, contractor=contractor)
    db_session.commit()

    rejected = transition(client, case, manager, "IN_PROGRESS", owner_id=str(foreign.id))
    assert rejected.status_code == 422, rejected.text
    assert "region" in rejected.json()["message"].lower()
    assert reload_case(db_session, case.id).owner_id is None

    accepted = transition(client, case, manager, "IN_PROGRESS", owner_id=str(target.id))
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["owner_id"] == str(target.id)
    assert reload_case(db_session, case.id).owner_id == target.id


def test_assignment_never_matches_an_empty_scope(db_session: Session) -> None:
    """An empty stored scope stays empty: it can never become "all regions"."""

    region = make_region(db_session)
    nobody = make_user(db_session, roles=["specialist"], region_ids=[])
    db_session.commit()

    assert service._user_covers_region(db_session, nobody, region.id) is False
