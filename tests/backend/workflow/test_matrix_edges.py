"""The five-state ADR-0020 §3.1 matrix: edges, guards, roles and audit (T1-70).

Every legal edge has a positive case, and every negative family is covered:
unknown id (404), out-of-scope case (403), ADMIN alone (403), wrong role,
``forbid_owner``, terminal case (409), illegal pair (409), stale version (409),
missing contractor communication (409), missing confirmation (422), confirmation
on the wrong edge (422), and the C-05 ``COMPLIANCE_INCOMPLETE`` gate.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy.orm import Session
from workflow_support import (
    API,
    NOW,
    VALID_ITEMS,
    actions_for,
    audit_rows,
    auth_headers,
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

from app.cases.status import (
    COMPLIANCE_CLOSED_STATUSES,
    EVIDENCE_OPEN_STATUSES,
    STATUS_VALUES,
    TERMINAL_STATUSES,
    count_awaiting_approval,
    derive_outcome,
)
from app.models.enums import ComplianceDecision, Mode, OpportunityStatus

CONFIRMED_AT = "2026-06-01"
REFERENCE = "PO-SAM-2026-0001"


def _ops(session: Session, *, mode: Mode = Mode.LIVE):
    region = make_region(session, mode=mode)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    contractor = make_contractor(session, region=region)
    session.commit()
    return region, specialist, manager, contractor


def _open_case(session: Session, region, **kwargs):
    case = make_case(session, region=region, status=OpportunityStatus.OPEN, **kwargs)
    session.commit()
    return case


def _in_progress_case(
    session: Session,
    region,
    specialist,
    contractor,
    *,
    review: str | None = "valid",
    status: OpportunityStatus = OpportunityStatus.IN_PROGRESS,
    **kwargs,
):
    """A case with an owner and (optionally) a latest v1 review group."""

    case = make_case(
        session,
        region=region,
        status=OpportunityStatus.IN_PROGRESS,
        owner=specialist,
        **kwargs,
    )
    make_communication(session, case, created_by=specialist, contractor=contractor)
    if review == "valid":
        make_review(session, case, items=[dict(item) for item in VALID_ITEMS])
    elif review == "missing-core":
        make_review(
            session,
            case,
            items=[
                {"item": "OWNERSHIP", "status": "VALID"},
                {"item": "ORIGIN_TRACEABILITY", "status": "MISSING"},
                {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
            ],
        )
    elif review == "expired":
        make_review(
            session,
            case,
            items=[
                {"item": "OWNERSHIP", "status": "VALID"},
                {"item": "ORIGIN_TRACEABILITY", "status": "EXPIRED"},
                {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
            ],
        )
    elif review == "unknown":
        make_review(
            session,
            case,
            items=[
                {"item": "OWNERSHIP", "status": "VALID"},
                {"item": "ORIGIN_TRACEABILITY", "status": "UNKNOWN"},
                {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
            ],
        )
    elif review == "pending-store":
        make_review(
            session,
            case,
            items=[dict(item) for item in VALID_ITEMS],
            decision=ComplianceDecision.PENDING,
        )
    session.commit()
    if status is not OpportunityStatus.IN_PROGRESS:
        case.status = status
        session.commit()
    return case


def _transport_case(session: Session, region, specialist, contractor, **kwargs):
    case = make_case(
        session,
        region=region,
        status=OpportunityStatus.IN_TRANSPORT,
        owner=specialist,
        confirmation_reference=REFERENCE,
        confirmed_at=date.fromisoformat(CONFIRMED_AT),
        **kwargs,
    )
    make_communication(session, case, created_by=specialist, contractor=contractor)
    make_review(session, case, items=[dict(item) for item in VALID_ITEMS])
    session.commit()
    return case


def _confirm_body(**extra) -> dict:
    return {
        "confirmation_reference": REFERENCE,
        "confirmed_at": CONFIRMED_AT,
        **extra,
    }


# ---------------------------------------------------------------------------
# Positive matrix
# ---------------------------------------------------------------------------


def test_open_to_in_progress_assigns_and_audits(client, db_session: Session) -> None:
    region, specialist, _manager, contractor = _ops(db_session)
    case = _open_case(db_session, region)
    make_communication(db_session, case, created_by=specialist, contractor=contractor)
    db_session.commit()

    response = transition(client, case, specialist, "IN_PROGRESS")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "IN_PROGRESS"
    assert body["owner_id"] == str(specialist.id)
    assert body["version"] == 2
    assert body["closed_at"] is None

    rows = audit_rows(db_session, case.id)
    assert sorted(row.action for row in rows) == ["case.assigned", "case.transitioned"]
    transitioned = next(row for row in rows if row.action == "case.transitioned")
    assert transitioned.before["status"] == "OPEN"
    assert transitioned.after["status"] == "IN_PROGRESS"
    assert transitioned.after["version"] == 2
    assigned = next(row for row in rows if row.action == "case.assigned")
    assert assigned.before == {"owner_id": None, "version": 1}
    assert assigned.after == {"owner_id": str(specialist.id), "version": 2}
    assert [item.type for item in notification_rows(db_session, entity_id=case.id)] == [
        "CASE_ASSIGNED"
    ]


def test_in_progress_to_transport_records_confirmation_and_notifies(
    client, db_session: Session
) -> None:
    region, specialist, manager, contractor = _ops(db_session)
    case = _in_progress_case(db_session, region, specialist, contractor)

    response = transition(
        client,
        case,
        manager,
        "IN_TRANSPORT",
        reason="Acquisition confirmed against the signed lot",
        **_confirm_body(),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "IN_TRANSPORT"
    assert body["version"] == 2
    # IN_TRANSPORT is not terminal: no closed_at and no closure_reason.
    assert body["closed_at"] is None
    assert body["closure_reason"] is None
    assert reload_case(db_session, case.id).confirmation_reference == REFERENCE

    detail = client.get(f"{API}/cases/{case.id}", headers=auth_headers(specialist))
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert payload["confirmation_reference"] == REFERENCE
    assert payload["confirmed_at"] == CONFIRMED_AT

    row = next(
        item for item in audit_rows(db_session, case.id) if item.action == "case.transitioned"
    )
    assert row.before["confirmation_reference"] is None
    assert row.after["confirmation_reference"] == REFERENCE
    assert row.after["confirmed_at"] == CONFIRMED_AT
    assert row.after["reason"] == "Acquisition confirmed against the signed lot"

    notifications = notification_rows(db_session, entity_id=case.id)
    assert {item.type for item in notifications} == {"APPROVAL_REQUEST"}
    assert manager.id in {item.user_id for item in notifications}
    assert specialist.id not in {item.user_id for item in notifications}


def test_in_progress_to_failed_is_terminal_with_reason(client, db_session: Session) -> None:
    region, specialist, _manager, contractor = _ops(db_session)
    case = _in_progress_case(db_session, region, specialist, contractor)

    response = transition(
        client, case, specialist, "FAILED", reason="Contractor withdrew before transport"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "FAILED"
    assert body["outcome"] == "FAILED"
    assert body["closure_reason"] == "Contractor withdrew before transport"
    assert body["closed_at"] is not None
    assert body["acquired_volume_m3"] is None
    assert body["effort_hours"] is None

    stored = reload_case(db_session, case.id)
    assert stored.status is OpportunityStatus.FAILED
    row = next(
        item for item in audit_rows(db_session, case.id) if item.action == "case.transitioned"
    )
    assert row.after["closure_reason"] == "Contractor withdrew before transport"
    assert row.after["reason"] == "Contractor withdrew before transport"


def test_transport_to_closed_writes_the_close_once(client, db_session: Session) -> None:
    region, specialist, manager, contractor = _ops(db_session)
    case = _transport_case(db_session, region, specialist, contractor)

    response = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Wood delivered and measured",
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
    assert body["closure_reason"] == "Wood delivered and measured"
    # Confirmation is immutable: the close does not rewrite it (checked on the
    # case row and the detail contract, which is where D-98 fields are published).
    assert reload_case(db_session, case.id).confirmation_reference == REFERENCE

    second = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Second close",
        acquired_volume_m3=1,
        effort_hours=1,
    )
    assert second.status_code == 409
    assert second.json()["code"] == "TERMINAL_CASE"


# ---------------------------------------------------------------------------
# Authorization and routing
# ---------------------------------------------------------------------------


def test_admin_alone_is_forbidden_on_every_operational_edge(client, db_session: Session) -> None:
    region, specialist, _manager, contractor = _ops(db_session)
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()
    open_case = _open_case(db_session, region)
    make_communication(db_session, open_case, created_by=specialist, contractor=contractor)
    db_session.commit()
    progress = _in_progress_case(db_session, region, specialist, contractor)
    transport = _transport_case(db_session, region, specialist, contractor)

    attempts = (
        (open_case, "IN_PROGRESS", {}),
        (progress, "IN_TRANSPORT", _confirm_body(reason="Confirm")),
        (progress, "FAILED", {"reason": "Stop"}),
        (transport, "CLOSED", {"reason": "Close", "acquired_volume_m3": 1, "effort_hours": 1}),
    )
    for case, target, body in attempts:
        response = transition(client, case, admin, target, **body)
        assert response.status_code == 403, (target, response.text)
        assert response.json()["code"] == "FORBIDDEN"


def test_specialist_cannot_confirm_or_close(client, db_session: Session) -> None:
    region, specialist, _manager, contractor = _ops(db_session)
    progress = _in_progress_case(db_session, region, specialist, contractor)
    transport = _transport_case(db_session, region, specialist, contractor)
    specialist2 = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    confirmed = transition(
        client, progress, specialist2, "IN_TRANSPORT", reason="Nope", **_confirm_body()
    )
    assert confirmed.status_code == 403
    closed = transition(
        client,
        transport,
        specialist2,
        "CLOSED",
        reason="Nope",
        acquired_volume_m3=1,
        effort_hours=1,
    )
    assert closed.status_code == 403


def test_multi_role_admin_may_act_as_manager(client, db_session: Session) -> None:
    region, specialist, _manager, contractor = _ops(db_session)
    operator = make_user(db_session, roles=["admin", "manager"], region_ids=[region.id])
    case = _in_progress_case(db_session, region, specialist, contractor)
    db_session.commit()

    response = transition(
        client,
        case,
        operator,
        "IN_TRANSPORT",
        reason="Confirmed by a multi-role manager",
        **_confirm_body(),
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "IN_TRANSPORT"


def test_forbid_owner_on_the_confirmation_edge(client, db_session: Session) -> None:
    region, specialist, manager, contractor = _ops(db_session)
    owner_is_manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    db_session.commit()
    case = _in_progress_case(db_session, region, owner_is_manager, contractor)
    make_communication(db_session, case, created_by=owner_is_manager, contractor=contractor)
    db_session.commit()

    blocked = transition(
        client, case, owner_is_manager, "IN_TRANSPORT", reason="Self confirm", **_confirm_body()
    )
    assert blocked.status_code == 403, blocked.text
    assert blocked.json()["code"] == "FORBIDDEN"
    assert actions_for(db_session, case.id) == []

    allowed = transition(
        client, case, manager, "IN_TRANSPORT", reason="Independent confirm", **_confirm_body()
    )
    assert allowed.status_code == 200, allowed.text
    assert specialist is not None


def test_out_of_region_caller_is_403_for_every_edge(client, db_session: Session) -> None:
    region, specialist, _manager, contractor = _ops(db_session)
    other_region = make_region(db_session, "IND-DEO")
    outsider = make_user(db_session, roles=["manager"], region_ids=[other_region.id])
    db_session.commit()
    cases = (
        (_open_case(db_session, region), "IN_PROGRESS"),
        (_in_progress_case(db_session, region, specialist, contractor), "IN_TRANSPORT"),
        (_in_progress_case(db_session, region, specialist, contractor), "FAILED"),
        (_transport_case(db_session, region, specialist, contractor), "CLOSED"),
    )
    for case, target in cases:
        body: dict = {}
        if target == "IN_TRANSPORT":
            body = _confirm_body(reason="Confirm")
        elif target == "FAILED":
            body = {"reason": "Stop"}
        elif target == "CLOSED":
            body = {"reason": "Close", "acquired_volume_m3": 1, "effort_hours": 1}
        response = transition(client, case, outsider, target, **body)
        assert response.status_code == 403, (target, response.text)
        assert response.json()["code"] == "FORBIDDEN"


def test_unknown_case_is_404(client, db_session: Session) -> None:
    _region, _specialist, manager, _contractor = _ops(db_session)
    db_session.commit()
    response = client.post(
        f"{API}/cases/{uuid.uuid4()}/transition",
        json={"to": "IN_PROGRESS", "version": 1},
        headers=auth_headers(manager),
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    "source,target",
    [
        ("OPEN", "IN_TRANSPORT"),
        ("OPEN", "FAILED"),
        ("OPEN", "CLOSED"),
        ("IN_PROGRESS", "OPEN"),
        ("IN_PROGRESS", "CLOSED"),
        ("IN_TRANSPORT", "IN_PROGRESS"),
        ("IN_TRANSPORT", "FAILED"),
    ],
)
def test_illegal_transition_is_conflict(
    client, db_session: Session, source: str, target: str
) -> None:
    region, specialist, manager, _contractor = _ops(db_session)
    case = make_case(
        db_session,
        region=region,
        status=OpportunityStatus(source),
        owner=specialist,
    )
    db_session.commit()
    response = transition(client, case, manager, target)
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "ILLEGAL_TRANSITION"
    assert actions_for(db_session, case.id) == []


@pytest.mark.parametrize("status", sorted(TERMINAL_STATUSES, key=lambda item: item.value))
def test_terminal_case_rejects_every_transition(
    client, db_session: Session, status: OpportunityStatus
) -> None:
    region, specialist, manager, _contractor = _ops(db_session)
    case = make_case(db_session, region=region, status=status, owner=specialist)
    db_session.commit()

    response = transition(client, case, manager, "IN_PROGRESS")
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "TERMINAL_CASE"


def test_stale_version_is_conflict(client, db_session: Session) -> None:
    region, specialist, _manager, contractor = _ops(db_session)
    case = _in_progress_case(db_session, region, specialist, contractor, version=3)

    response = transition(client, case, specialist, "FAILED", version=2, reason="Stale attempt")
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "STALE_VERSION"

    stored = reload_case(db_session, case.id)
    assert stored.status is OpportunityStatus.IN_PROGRESS
    assert stored.version == 3
    assert actions_for(db_session, case.id) == []


def test_guarded_update_detects_a_concurrent_bump(client, db_session: Session) -> None:
    region, specialist, _manager, contractor = _ops(db_session)
    case = _in_progress_case(db_session, region, specialist, contractor)

    from sqlalchemy import update

    from app.models.cases import AcquisitionOpportunity

    db_session.execute(
        update(AcquisitionOpportunity).where(AcquisitionOpportunity.id == case.id).values(version=2)
    )
    db_session.commit()

    response = transition(client, case, specialist, "FAILED", version=1, reason="Lost race")
    assert response.status_code == 409
    assert response.json()["code"] == "STALE_VERSION"


def test_communication_guard_is_required_for_in_progress(client, db_session: Session) -> None:
    region, specialist, _manager, _contractor = _ops(db_session)
    case = _open_case(db_session, region)
    make_communication(db_session, case, created_by=specialist)  # no contractor
    db_session.commit()

    response = transition(client, case, specialist, "IN_PROGRESS")
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "ILLEGAL_TRANSITION"
    assert "communication" in response.json()["message"]
    assert reload_case(db_session, case.id).status is OpportunityStatus.OPEN


# ---------------------------------------------------------------------------
# D-98 confirmation field rules
# ---------------------------------------------------------------------------


def test_transport_requires_both_confirmation_fields(client, db_session: Session) -> None:
    region, specialist, manager, contractor = _ops(db_session)
    case = _in_progress_case(db_session, region, specialist, contractor)
    version = case.version

    missing_both = transition(
        client, case, manager, "IN_TRANSPORT", reason="Confirm", version=version
    )
    assert missing_both.status_code == 422, missing_both.text
    assert missing_both.json()["code"] == "VALIDATION_ERROR"

    missing_reference = transition(
        client,
        case,
        manager,
        "IN_TRANSPORT",
        reason="Confirm",
        version=version,
        confirmed_at=CONFIRMED_AT,
    )
    assert missing_reference.status_code == 422, missing_reference.text

    missing_date = transition(
        client,
        case,
        manager,
        "IN_TRANSPORT",
        reason="Confirm",
        version=version,
        confirmation_reference=REFERENCE,
    )
    assert missing_date.status_code == 422, missing_date.text

    blank_reference = transition(
        client,
        case,
        manager,
        "IN_TRANSPORT",
        reason="Confirm",
        version=version,
        confirmation_reference="   ",
        confirmed_at=CONFIRMED_AT,
    )
    assert blank_reference.status_code == 422, blank_reference.text

    assert reload_case(db_session, case.id).confirmation_reference is None
    assert actions_for(db_session, case.id) == []


@pytest.mark.parametrize("source,target", [("OPEN", "IN_PROGRESS"), ("IN_PROGRESS", "FAILED")])
def test_confirmation_is_forbidden_on_other_edges(
    client, db_session: Session, source: str, target: str
) -> None:
    region, specialist, _manager, contractor = _ops(db_session)
    if source == "OPEN":
        case = _open_case(db_session, region)
        make_communication(db_session, case, created_by=specialist, contractor=contractor)
        db_session.commit()
        body = {"reason": "Start"}
    else:
        case = _in_progress_case(db_session, region, specialist, contractor)
        body = {"reason": "Stop"}
    body.update(_confirm_body())
    response = transition(client, case, specialist, target, **body)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert "confirmation_reference" in response.json()["message"]


def test_confirmation_is_forbidden_on_close_but_preserved(client, db_session: Session) -> None:
    region, specialist, manager, contractor = _ops(db_session)
    case = _transport_case(db_session, region, specialist, contractor)
    response = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Close",
        acquired_volume_m3=1,
        effort_hours=1,
        confirmation_reference="OTHER-REF",
        confirmed_at=CONFIRMED_AT,
    )
    assert response.status_code == 422, response.text
    assert reload_case(db_session, case.id).status is OpportunityStatus.IN_TRANSPORT
    assert reload_case(db_session, case.id).confirmation_reference == REFERENCE


# ---------------------------------------------------------------------------
# C-05 compliance gate (moved to the transport edge)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "review,expected_codes",
    [
        (None, ["OWNERSHIP", "ORIGIN_TRACEABILITY", "SPECIES_IDENTIFICATION"]),
        ("missing-core", ["ORIGIN_TRACEABILITY"]),
        ("expired", ["ORIGIN_TRACEABILITY"]),
        ("unknown", ["ORIGIN_TRACEABILITY"]),
    ],
)
def test_compliance_gate_blocks_missing_expired_or_unknown(
    client, db_session: Session, review: str | None, expected_codes: list[str]
) -> None:
    region, specialist, manager, contractor = _ops(db_session)
    case = _in_progress_case(db_session, region, specialist, contractor, review=review)
    version = case.version

    response = transition(
        client,
        case,
        manager,
        "IN_TRANSPORT",
        reason="Confirm too early",
        version=version,
        **_confirm_body(),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "COMPLIANCE_INCOMPLETE"
    for code in expected_codes:
        assert code in response.json()["message"]
    assert reload_case(db_session, case.id).status is OpportunityStatus.IN_PROGRESS
    assert reload_case(db_session, case.id).confirmation_reference is None
    assert actions_for(db_session, case.id) == []


def test_compliance_gate_rejects_a_wrong_checklist_version(client, db_session: Session) -> None:
    region, specialist, manager, contractor = _ops(db_session)
    case = _in_progress_case(db_session, region, specialist, contractor, review=None)
    make_review(
        db_session,
        case,
        items=[dict(item) for item in VALID_ITEMS],
        checklist_version="v0",
        decision=ComplianceDecision.PASSED,
    )
    db_session.commit()

    response = transition(
        client, case, manager, "IN_TRANSPORT", reason="Wrong version", **_confirm_body()
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "COMPLIANCE_INCOMPLETE"
    assert "checklist version 'v0'" in response.json()["message"]


def test_compliance_gate_reads_the_latest_group_not_an_older_pass(
    client, db_session: Session
) -> None:
    from workflow_support import LATER, NOW

    region, specialist, manager, contractor = _ops(db_session)
    case = _in_progress_case(db_session, region, specialist, contractor, review=None)
    make_review(db_session, case, items=[dict(item) for item in VALID_ITEMS], created_at=NOW)
    make_review(
        db_session,
        case,
        items=[
            {"item": "OWNERSHIP", "status": "VALID"},
            {"item": "ORIGIN_TRACEABILITY", "status": "EXPIRED"},
            {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
        ],
        created_at=LATER,
    )
    db_session.commit()

    response = transition(
        client, case, manager, "IN_TRANSPORT", reason="Older pass", **_confirm_body()
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "COMPLIANCE_INCOMPLETE"
    assert "ORIGIN_TRACEABILITY (EXPIRED)" in response.json()["message"]


def test_compliance_gate_tied_group_fails_closed(client, db_session: Session) -> None:
    from workflow_support import LATER

    region, specialist, manager, contractor = _ops(db_session)
    case = _in_progress_case(db_session, region, specialist, contractor, review=None)
    make_review(
        db_session,
        case,
        items=[dict(item) for item in VALID_ITEMS],
        created_at=LATER,
        review_id=uuid.UUID(int=1),
    )
    make_review(
        db_session,
        case,
        items=[{"item": "OWNERSHIP", "status": "MISSING"}],
        created_at=LATER,
        review_id=uuid.UUID(int=2),
    )
    db_session.commit()

    response = transition(
        client, case, manager, "IN_TRANSPORT", reason="Tied group", **_confirm_body()
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "COMPLIANCE_INCOMPLETE"
    assert "tied review" in response.json()["message"]
    assert "OWNERSHIP (MISSING)" in response.json()["message"]


def test_compliance_gate_accepts_a_passed_review(client, db_session: Session) -> None:
    region, specialist, manager, contractor = _ops(db_session)
    case = _in_progress_case(db_session, region, specialist, contractor)

    response = transition(
        client, case, manager, "IN_TRANSPORT", reason="Complete", **_confirm_body()
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "IN_TRANSPORT"


# ---------------------------------------------------------------------------
# Status vocabulary, derived outcome and awaiting-approval
# ---------------------------------------------------------------------------


def test_status_vocabulary_is_exactly_five_values() -> None:
    assert [status.value for status in STATUS_VALUES] == [
        "OPEN",
        "IN_PROGRESS",
        "IN_TRANSPORT",
        "FAILED",
        "CLOSED",
    ]
    assert {OpportunityStatus.FAILED, OpportunityStatus.CLOSED} == TERMINAL_STATUSES
    assert {
        OpportunityStatus.OPEN,
        OpportunityStatus.IN_PROGRESS,
    } == EVIDENCE_OPEN_STATUSES
    assert {
        OpportunityStatus.IN_TRANSPORT,
        OpportunityStatus.FAILED,
        OpportunityStatus.CLOSED,
    } == COMPLIANCE_CLOSED_STATUSES


@pytest.mark.parametrize(
    "status,acquired,expected",
    [
        (OpportunityStatus.OPEN, None, "ONGOING"),
        (OpportunityStatus.IN_PROGRESS, None, "ONGOING"),
        (OpportunityStatus.IN_TRANSPORT, None, "ONGOING"),
        (OpportunityStatus.CLOSED, 120.5, "SUCCESS"),
        (OpportunityStatus.CLOSED, 0, "FAILED"),
        (OpportunityStatus.CLOSED, None, "FAILED"),
        (OpportunityStatus.FAILED, None, "FAILED"),
    ],
)
def test_derive_outcome(status, acquired, expected: str) -> None:
    from types import SimpleNamespace

    case = SimpleNamespace(status=status, acquired_volume_m3=acquired)
    assert derive_outcome(case) == expected


def _review_group_case(session: Session, region, *, decisions: list[str]):
    case = make_case(
        session,
        region=region,
        status=OpportunityStatus.IN_PROGRESS,
        owner=make_user(session, roles=["specialist"], region_ids=[region.id]),
    )
    for decision in decisions:
        make_review(
            session,
            case,
            items=[dict(item) for item in VALID_ITEMS]
            if decision == "PASSED"
            else [{"item": "OWNERSHIP", "status": "MISSING"}],
            decision=ComplianceDecision(decision),
        )
    session.commit()
    return case


@pytest.mark.parametrize(
    "decisions,expected",
    [
        (["PENDING"], 1),
        ([], 0),
        (["PASSED"], 0),
        (["BLOCKED"], 0),
        (["REJECTED"], 0),
        (["PASSED", "PENDING"], 1),
    ],
    ids=["pending", "no-review", "passed", "blocked", "rejected", "group-with-pending"],
)
def test_awaiting_approval_counts_a_pending_latest_group(
    db_session: Session, decisions: list[str], expected: int
) -> None:
    region = make_region(db_session)
    cases = [_review_group_case(db_session, region, decisions=decisions)]

    assert count_awaiting_approval(db_session, cases, mode=Mode.LIVE) == expected


def test_awaiting_approval_ignores_terminal_and_other_mode_cases(db_session: Session) -> None:
    region = make_region(db_session)
    pending = _review_group_case(db_session, region, decisions=["PENDING"])
    closed = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=1,
    )
    make_review(
        db_session,
        closed,
        items=[{"item": "OWNERSHIP", "status": "MISSING"}],
        decision=ComplianceDecision.PENDING,
    )
    replay_region = make_region(db_session, "SAM-AMZ", mode=Mode.REPLAY)
    replay_case = make_case(
        db_session,
        region=replay_region,
        status=OpportunityStatus.IN_PROGRESS,
        mode=Mode.REPLAY,
    )
    make_review(
        db_session,
        replay_case,
        items=[{"item": "OWNERSHIP", "status": "MISSING"}],
        decision=ComplianceDecision.PENDING,
    )
    db_session.commit()

    assert count_awaiting_approval(db_session, [pending, closed], mode=Mode.LIVE) == 1
    assert count_awaiting_approval(db_session, [replay_case], mode=Mode.LIVE) == 0
    assert count_awaiting_approval(db_session, [replay_case], mode=Mode.REPLAY) == 1


def test_workspace_awaiting_approval_uses_the_review_group(client, db_session: Session) -> None:
    """The region workspace calls the shared helper, not a status-only count."""

    from app.alerts.workspace import build_workspace

    region, specialist, _manager, contractor = _ops(db_session)
    _in_progress_case(db_session, region, specialist, contractor, review="missing-core")
    _in_progress_case(db_session, region, specialist, contractor, review="valid")
    _in_progress_case(db_session, region, specialist, contractor, review=None)

    workspace = build_workspace(
        db_session,
        region,
        mode=Mode.LIVE,
        window="all",
        tier="ALL",
        as_of=NOW,
    )
    assert workspace.awaiting_approval == 1
    assert len(workspace.open_cases) == 3
