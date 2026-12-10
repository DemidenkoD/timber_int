"""CASE_ASSIGNED / APPROVAL_REQUEST hooks: recipients, dedup, mode (ADR-0014 §5).

The approval request is emitted on entry into ``IN_TRANSPORT`` (ADR-0020 §3.2),
not on a compliance-review submission.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session
from workflow_support import (
    NOW,
    VALID_ITEMS,
    make_case,
    make_communication,
    make_contractor,
    make_region,
    make_review,
    make_user,
    notification_rows,
    reload_case,
    transition,
)

from app.models.enums import Mode, OpportunityStatus
from app.workflow import service


def _approval_fixture(session: Session):
    region = make_region(session)
    other_region = make_region(session, "LAT-GULF")
    owner = make_user(session, roles=["specialist"], region_ids=[region.id])
    actor = make_user(session, roles=["manager"], region_ids=[region.id])
    colleague = make_user(session, roles=["manager"], region_ids=[region.id])
    remote = make_user(session, roles=["manager"], region_ids=[other_region.id])
    inactive = make_user(session, roles=["manager"], region_ids=[region.id], active=False)
    bystander = make_user(session, roles=["specialist"], region_ids=[region.id])
    global_manager = make_user(session, roles=["manager"], region_ids=["*"])
    contractor = make_contractor(session, region=region)

    case = make_case(
        session,
        region=region,
        status=OpportunityStatus.IN_PROGRESS,
        owner=owner,
    )
    make_communication(session, case, created_by=owner, contractor=contractor)
    make_review(session, case, items=list(VALID_ITEMS))
    session.commit()
    return {
        "region": region,
        "case": case,
        "owner": owner,
        "actor": actor,
        "colleague": colleague,
        "remote": remote,
        "inactive": inactive,
        "bystander": bystander,
        "global_manager": global_manager,
    }


def _confirm(client, data: dict):
    return transition(
        client,
        data["case"],
        data["actor"],
        "IN_TRANSPORT",
        reason="Acquisition confirmed",
        confirmation_reference="PO-NOTIFY-0001",
        confirmed_at="2026-06-01",
    )


def test_approval_request_goes_to_managers_in_region_except_the_owner(
    client, db_session: Session, replay_clock
) -> None:
    data = _approval_fixture(db_session)

    before = datetime.now(UTC)
    response = _confirm(client, data)
    after = datetime.now(UTC)
    assert response.status_code == 200, response.text

    rows = notification_rows(db_session, entity_id=data["case"].id)
    assert {row.type for row in rows} == {"APPROVAL_REQUEST"}
    recipients = {row.user_id for row in rows}
    # Every manager in the region except the case owner (a specialist here):
    # the confirming manager and the colleague manager.
    assert recipients == {data["actor"].id, data["colleague"].id, data["global_manager"].id}
    assert data["owner"].id not in recipients
    assert data["bystander"].id not in recipients
    assert data["remote"].id not in recipients
    assert data["inactive"].id not in recipients
    from app.notifications.service import notification_dedup_key

    assert all(
        row.dedup_key
        == notification_dedup_key(
            row.user_id, "APPROVAL_REQUEST", "ACQUISITION_OPPORTUNITY", data["case"].id, "2"
        )
        for row in rows
    )
    assert {row.entity_type for row in rows} == {"ACQUISITION_OPPORTUNITY"}
    assert {row.mode for row in rows} == {Mode.LIVE}
    for row in rows:
        assert before <= row.created_at <= after
        assert row.created_at != replay_clock


def test_approval_request_dedup_is_per_version(db_session: Session) -> None:
    data = _approval_fixture(db_session)
    case = data["case"]

    first = service.emit_approval_request(db_session, case=case, version=2, now=NOW)
    duplicate = service.emit_approval_request(db_session, case=case, version=2, now=NOW)
    next_version = service.emit_approval_request(db_session, case=case, version=3, now=NOW)
    db_session.commit()

    # Three eligible managers: actor, colleague and global manager. The owner is
    # a specialist, so they are eligible as a *manager* only if they hold the
    # role (they do not).
    assert first == 3
    assert duplicate == 0
    assert next_version == 3
    rows = notification_rows(db_session, entity_id=case.id)
    assert len(rows) == 6
    assert len({row.dedup_key for row in rows}) == 6


def test_approval_notification_is_emitted_only_on_transport(client, db_session: Session) -> None:
    region = make_region(db_session)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    contractor = make_contractor(db_session, region=region)
    case = make_case(db_session, region=region)
    make_communication(db_session, case, created_by=specialist, contractor=contractor)
    db_session.commit()

    started = transition(client, case, specialist, "IN_PROGRESS")
    assert started.status_code == 200, started.text
    # Only CASE_ASSIGNED so far: no approval prompt on OPEN -> IN_PROGRESS.
    assert {row.type for row in notification_rows(db_session, entity_id=case.id)} == {
        "CASE_ASSIGNED"
    }

    make_review(db_session, case, items=list(VALID_ITEMS))
    db_session.commit()
    confirmed = transition(
        client,
        case,
        manager,
        "IN_TRANSPORT",
        reason="Confirmed",
        version=reload_case(db_session, case.id).version,
        confirmation_reference="PO-ONLY-ONCE",
        confirmed_at="2026-06-01",
    )
    assert confirmed.status_code == 200, confirmed.text
    rows = notification_rows(db_session, entity_id=case.id)
    assert [row.type for row in rows].count("APPROVAL_REQUEST") == 1
    approval = next(row for row in rows if row.type == "APPROVAL_REQUEST")
    assert approval.user_id == manager.id


def test_case_assigned_notifies_only_the_new_owner(client, db_session: Session) -> None:
    region = make_region(db_session)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    other_manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    contractor = make_contractor(db_session, region=region)
    case = make_case(db_session, region=region)
    make_communication(db_session, case, created_by=other_manager, contractor=contractor)
    db_session.commit()

    response = transition(client, case, other_manager, "IN_PROGRESS", owner_id=str(specialist.id))
    assert response.status_code == 200, response.text
    rows = notification_rows(db_session, entity_id=case.id)
    assert [(row.type, row.user_id) for row in rows] == [("CASE_ASSIGNED", specialist.id)]


def test_notifications_follow_the_case_mode(client, db_session: Session, replay_clock) -> None:
    region = make_region(db_session, mode=Mode.REPLAY)
    owner = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    actor = make_user(db_session, roles=["manager"], region_ids=[region.id])
    colleague = make_user(db_session, roles=["manager"], region_ids=[region.id])
    contractor = make_contractor(db_session, region=region)
    case = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.IN_PROGRESS,
        owner=owner,
        mode=Mode.REPLAY,
    )
    make_communication(db_session, case, created_by=owner, contractor=contractor)
    make_review(db_session, case, items=list(VALID_ITEMS))
    db_session.commit()

    response = transition(
        client,
        case,
        actor,
        "IN_TRANSPORT",
        reason="Replay confirmation",
        confirmation_reference="PO-REPLAY-0001",
        confirmed_at="2026-06-01",
    )
    assert response.status_code == 200, response.text
    rows = notification_rows(db_session, entity_id=case.id)
    assert {row.user_id for row in rows} == {actor.id, colleague.id}
    assert {row.mode for row in rows} == {Mode.REPLAY}
    assert {row.created_at for row in rows} == {replay_clock}
    assert notification_rows(db_session, entity_id=case.id, mode=Mode.LIVE) == []


def test_case_assigned_replay_uses_the_scenario_clock(
    client, db_session: Session, replay_clock
) -> None:
    region = make_region(db_session, mode=Mode.REPLAY)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    contractor = make_contractor(db_session, region=region)
    case = make_case(db_session, region=region, mode=Mode.REPLAY)
    make_communication(db_session, case, created_by=specialist, contractor=contractor)
    db_session.commit()

    response = transition(client, case, specialist, "IN_PROGRESS")
    assert response.status_code == 200, response.text

    rows = notification_rows(db_session, entity_id=case.id)
    assert [(row.type, row.user_id) for row in rows] == [("CASE_ASSIGNED", specialist.id)]
    assert rows[0].mode is Mode.REPLAY
    assert rows[0].created_at == replay_clock


def test_approval_request_expands_a_live_stored_manager_scope(client, db_session: Session) -> None:
    """A Manager stored with only the LIVE id still receives the REPLAY prompt."""

    live_region = make_region(db_session, "SEA-ISL", mode=Mode.LIVE)
    replay_region = make_region(db_session, "SEA-ISL", mode=Mode.REPLAY)
    other_region = make_region(db_session, "CHN-YUN", mode=Mode.LIVE)
    owner = make_user(db_session, roles=["specialist"], region_ids=[live_region.id])
    actor = make_user(db_session, roles=["manager"], region_ids=[live_region.id])
    colleague = make_user(db_session, roles=["manager"], region_ids=[live_region.id])
    remote = make_user(db_session, roles=["manager"], region_ids=[other_region.id])
    empty = make_user(db_session, roles=["manager"], region_ids=[])
    contractor = make_contractor(db_session, region=replay_region)
    case = make_case(
        db_session,
        region=replay_region,
        status=OpportunityStatus.IN_PROGRESS,
        owner=owner,
        mode=Mode.REPLAY,
    )
    make_communication(db_session, case, created_by=owner, contractor=contractor)
    make_review(db_session, case, items=list(VALID_ITEMS))
    db_session.commit()

    response = transition(
        client,
        case,
        actor,
        "IN_TRANSPORT",
        reason="Scope expansion",
        confirmation_reference="PO-SCOPE-0001",
        confirmed_at="2026-06-01",
    )
    assert response.status_code == 200, response.text

    recipients = {row.user_id for row in notification_rows(db_session, entity_id=case.id)}
    assert colleague.id in recipients
    assert owner.id not in recipients
    assert remote.id not in recipients
    assert empty.id not in recipients
