"""Compliance review submissions and the C-05 transport gate (BR-06, D-49).

The checklist lives in :mod:`app.workflow.checklist`: three **core** codes block
``IN_PROGRESS -> IN_TRANSPORT`` (``OWNERSHIP``, ``ORIGIN_TRACEABILITY``,
``SPECIES_IDENTIFICATION``) and four **advisory** codes are warnings. ``decision``
is computed at submission (``PASSED``/``PENDING``); the transport transition reads
the latest ``v1`` review group and returns ``409 COMPLIANCE_INCOMPLETE`` when any
core item is missing, expired or ``UNKNOWN``.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from workflow_support import (
    API,
    LATER,
    NOW,
    VALID_ITEMS,
    audit_rows,
    auth_headers,
    case_detail_url,
    compliance_url,
    count_rows,
    make_case,
    make_document,
    make_region,
    make_review,
    make_user,
    reload_case,
    transition,
)

from app.models.cases import ComplianceReview
from app.models.enums import ComplianceDecision, Mode, OpportunityStatus

CORE = [
    {"item": "OWNERSHIP", "status": "VALID"},
    {"item": "ORIGIN_TRACEABILITY", "status": "VALID"},
    {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
]

ITEMS = [
    *CORE,
    {"item": "HARVEST_PERMIT", "status": "MISSING"},
]

EVIDENCE_OPEN_STATUSES = [OpportunityStatus.OPEN, OpportunityStatus.IN_PROGRESS]
COMPLIANCE_CLOSED_STATUSES = [
    OpportunityStatus.IN_TRANSPORT,
    OpportunityStatus.FAILED,
    OpportunityStatus.CLOSED,
]

REFERENCE = "PO-COMP-0001"
CONFIRMED_AT = "2026-06-01"


def _confirm(**extra) -> dict:
    return {
        "confirmation_reference": REFERENCE,
        "confirmed_at": CONFIRMED_AT,
        **extra,
    }


def _setup(
    session: Session,
    *,
    status: OpportunityStatus = OpportunityStatus.IN_PROGRESS,
    mode: Mode = Mode.LIVE,
    code: str = "SAM-AMZ",
):
    region = make_region(session, code, mode=mode)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    case = make_case(session, region=region, status=status, owner=specialist, mode=mode)
    session.commit()
    return region, specialist, manager, case


def _body(items: list[dict[str, object]] | None = None, *, version: int = 1, **extra):
    payload: dict[str, object] = {
        "checklist_version": "v1",
        "items": items if items is not None else [dict(item) for item in ITEMS],
        "version": version,
    }
    payload.update(extra)
    return payload


def _post(client, case, user, payload=None):
    return client.post(
        compliance_url(case),
        json=payload if payload is not None else _body(),
        headers=auth_headers(user),
    )


def _submit_valid(client, session: Session, case, specialist, **extra):
    """Submit an approvable review and return the refreshed case row."""

    current = reload_case(session, case.id)
    response = client.post(
        compliance_url(case),
        json={
            "checklist_version": "v1",
            "items": [dict(item) for item in VALID_ITEMS],
            "version": current.version,
            **extra,
        },
        headers=auth_headers(specialist),
    )
    assert response.status_code == 201, response.text
    return reload_case(session, case.id)


def _to_transport(client, case, manager, *, version=None, reason="All core valid", **extra):
    return transition(
        client,
        case,
        manager,
        "IN_TRANSPORT",
        version=version,
        reason=reason,
        **_confirm(**extra),
    )


def test_review_is_append_only_pending_and_audited(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    document = make_document(db_session, case, uploaded_by=specialist)
    db_session.commit()
    original_version = case.version

    payload = _body(
        [
            {
                "item": "OWNERSHIP",
                "status": "VALID",
                "evidence_document_id": str(document.id),
                "note": "  Deed matches the seller  ",
            },
            {"item": "HARVEST_PERMIT", "status": "MISSING", "note": "Not received"},
        ],
        version=original_version,
    )
    response = _post(client, case, specialist, payload)
    assert response.status_code == 201, response.text
    body = response.json()

    assert body["opportunity_id"] == str(case.id)
    assert body["checklist_version"] == "v1"
    # Two of the three core codes are absent, so the computed decision is
    # PENDING even though the one submitted item is VALID.
    assert body["decision"] == "PENDING"
    assert body["core_missing"] == ["ORIGIN_TRACEABILITY", "SPECIES_IDENTIFICATION"]
    assert body["advisory_warnings"] == [{"code": "HARVEST_PERMIT", "status": "MISSING"}]
    assert body["reviewer_id"] == str(specialist.id)
    assert body["created_at"]
    assert "version" not in body
    assert [item["item"] for item in body["items"]] == ["OWNERSHIP", "HARVEST_PERMIT"]
    assert body["items"][0]["status"] == "VALID"
    assert body["items"][0]["evidence_document_id"] == str(document.id)
    assert body["items"][0]["note"] == "Deed matches the seller"
    assert body["items"][1]["status"] == "MISSING"

    review = db_session.scalar(
        select(ComplianceReview).where(ComplianceReview.opportunity_id == case.id)
    )
    db_session.expire_all()
    assert review is not None
    assert review.decision is ComplianceDecision.PENDING
    assert review.decided_at is None
    assert review.notes is None
    assert review.mode is Mode.LIVE
    # D-48: the evidence write bumps the case concurrency token.
    assert reload_case(db_session, case.id).version == original_version + 1

    audits = audit_rows(db_session, case.id)
    assert [row.action for row in audits] == ["case.compliance_reviewed"]
    row = audits[0]
    assert row.entity_type == "case"
    assert row.entity_id == case.id
    assert set(row.after) == {
        "review_id",
        "checklist_version",
        "decision",
        "items",
        "version",
    }
    assert row.after["decision"] == "PENDING"
    assert row.after["version"] == original_version + 1
    assert row.after["items"] == [
        {"item": "OWNERSHIP", "status": "VALID"},
        {"item": "HARVEST_PERMIT", "status": "MISSING"},
    ]
    serialised = json.dumps(row.after)
    assert "Deed matches the seller" not in serialised
    assert "Not received" not in serialised


def test_decision_is_computed_at_submission(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)

    response = _post(client, case, specialist)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["decision"] == "PASSED"
    assert body["core_missing"] == []
    assert body["advisory_warnings"] == [{"code": "HARVEST_PERMIT", "status": "MISSING"}]

    stored = db_session.scalar(
        select(ComplianceReview).where(ComplianceReview.opportunity_id == case.id)
    )
    db_session.expire_all()
    assert stored is not None
    assert stored.decision is ComplianceDecision.PASSED
    assert stored.decided_at is not None


def test_every_core_code_is_required_for_the_transport_gate(client, db_session: Session) -> None:
    _region, specialist, manager, case = _setup(db_session)

    # ORIGIN_TRACEABILITY is simply absent, not UNKNOWN (C-05/C-09).
    response = _post(
        client,
        case,
        specialist,
        _body(
            [
                {"item": "OWNERSHIP", "status": "VALID"},
                {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
            ]
        ),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["decision"] == "PENDING"
    assert body["core_missing"] == ["ORIGIN_TRACEABILITY"]

    current = reload_case(db_session, case.id)
    blocked = _to_transport(client, case, manager, version=current.version, reason="Looks fine")
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "COMPLIANCE_INCOMPLETE"
    assert "ORIGIN_TRACEABILITY (MISSING)" in blocked.json()["message"]

    stored = reload_case(db_session, case.id)
    assert stored.status is OpportunityStatus.IN_PROGRESS
    assert stored.version == current.version
    assert [row.action for row in audit_rows(db_session, case.id)] == ["case.compliance_reviewed"]


def test_a_passed_decision_allows_transport(client, db_session: Session) -> None:
    _region, specialist, manager, case = _setup(db_session)
    current = _submit_valid(client, db_session, case, specialist)

    confirmed = _to_transport(client, case, manager, version=current.version)
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["status"] == "IN_TRANSPORT"
    stored = reload_case(db_session, case.id)
    assert stored.confirmation_reference == REFERENCE
    assert stored.confirmed_at.isoformat() == CONFIRMED_AT


def test_advisory_missing_never_blocks_transport(client, db_session: Session) -> None:
    _region, specialist, manager, case = _setup(db_session)

    submitted = _post(
        client,
        case,
        specialist,
        _body(
            [
                *[dict(item) for item in CORE],
                {"item": "HARVEST_PERMIT", "status": "MISSING"},
                {"item": "SITE_ACCESS", "status": "UNKNOWN"},
            ]
        ),
    )
    assert submitted.status_code == 201, submitted.text
    body = submitted.json()
    assert body["decision"] == "PASSED"
    assert body["core_missing"] == []
    assert body["advisory_warnings"] == [
        {"code": "HARVEST_PERMIT", "status": "MISSING"},
        {"code": "SITE_ACCESS", "status": "UNKNOWN"},
    ]

    current = reload_case(db_session, case.id)
    confirmed = _to_transport(
        client,
        case,
        manager,
        version=current.version,
        reason="Core evidence valid; permit not applicable",
    )
    assert confirmed.status_code == 200, confirmed.text


def test_unknown_checklist_item_is_422(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    before = count_rows(db_session, ComplianceReview)

    for items in (
        [{"item": "PERMIT", "status": "VALID"}],
        [*[dict(item) for item in CORE], {"item": "BRIBERY_CERTIFICATE", "status": "VALID"}],
    ):
        response = _post(client, case, specialist, _body(items))
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "UNKNOWN_CHECKLIST_ITEM"
        named = "PERMIT" if items[0]["item"] == "PERMIT" else "BRIBERY_CERTIFICATE"
        assert named in response.json()["message"]

    assert count_rows(db_session, ComplianceReview) == before
    assert audit_rows(db_session, case.id) == []
    assert reload_case(db_session, case.id).version == case.version


def test_unknown_checklist_version_is_422(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    before = count_rows(db_session, ComplianceReview)

    for version in ("v0", "v2", "V1", "1"):
        response = _post(client, case, specialist, _body(checklist_version=version))
        assert response.status_code == 422, (version, response.text)
        assert response.json()["code"] == "UNKNOWN_CHECKLIST_VERSION"

    assert count_rows(db_session, ComplianceReview) == before
    assert audit_rows(db_session, case.id) == []
    assert reload_case(db_session, case.id).version == case.version


def test_wrong_checklist_version_cannot_confirm(client, db_session: Session) -> None:
    _region, _specialist, manager, case = _setup(db_session)
    make_review(
        db_session,
        case,
        items=[dict(item) for item in VALID_ITEMS],
        checklist_version="v0",
        decision=ComplianceDecision.PASSED,
    )
    db_session.commit()

    blocked = _to_transport(client, case, manager, reason="All core valid")
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "COMPLIANCE_INCOMPLETE"
    assert "checklist version 'v0'" in blocked.json()["message"]
    assert reload_case(db_session, case.id).status is OpportunityStatus.IN_PROGRESS


def test_a_stored_pending_decision_blocks_even_with_valid_items(
    client, db_session: Session
) -> None:
    """The stored decision is part of the gate, not only the item statuses."""

    _region, _specialist, manager, case = _setup(db_session)
    make_review(
        db_session,
        case,
        items=[dict(item) for item in VALID_ITEMS],
        decision=ComplianceDecision.PENDING,
    )
    db_session.commit()

    blocked = _to_transport(client, case, manager, reason="Looks complete")
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "COMPLIANCE_INCOMPLETE"
    assert "decision is PENDING, not PASSED" in blocked.json()["message"]


def test_item_shape_bounds_and_duplicates_are_422(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    headers = auth_headers(specialist)

    invalid = [
        _body([]),
        _body([{"item": "OWNERSHIP", "status": "VALID"}] * 21),
        _body(
            [
                {"item": "OWNERSHIP", "status": "VALID"},
                {"item": "OWNERSHIP", "status": "MISSING"},
            ]
        ),
        _body(
            [
                {"item": "OWNERSHIP", "status": "VALID"},
                {"item": "ownership", "status": "MISSING"},
            ]
        ),
        _body([{"item": "   ", "status": "VALID"}]),
        _body([{"item": "x" * 65, "status": "VALID"}]),
        _body([{"item": "OWNERSHIP", "status": "CONFLICTING"}]),
        _body([{"item": "OWNERSHIP", "status": "VALID", "note": "n" * 501}]),
        _body([{"item": "OWNERSHIP", "status": "VALID", "other": 1}]),
        _body(checklist_version=""),
        _body(checklist_version="v" * 33),
        _body(reviewer_id=str(specialist.id)),
        _body(version=0),
        _body(version=2_147_483_648),
    ]
    before = count_rows(db_session, ComplianceReview)
    for payload in invalid:
        response = client.post(compliance_url(case), json=payload, headers=headers)
        assert response.status_code == 422, (payload, response.text)
        assert response.json()["code"] == "VALIDATION_ERROR"
    assert count_rows(db_session, ComplianceReview) == before
    assert audit_rows(db_session, case.id) == []


def test_evidence_document_must_belong_to_case_and_mode(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    original_version = case.version
    other_case = make_case(
        db_session,
        region=_region,
        status=OpportunityStatus.IN_PROGRESS,
        owner=specialist,
    )
    foreign_document = make_document(db_session, other_case, uploaded_by=specialist)
    replay_document = make_document(db_session, case, uploaded_by=specialist, mode=Mode.REPLAY)
    db_session.commit()

    for document_id in (uuid.uuid4(), foreign_document.id, replay_document.id):
        response = _post(
            client,
            case,
            specialist,
            _body(
                [
                    {
                        "item": "OWNERSHIP",
                        "status": "VALID",
                        "evidence_document_id": str(document_id),
                    }
                ]
            ),
        )
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "VALIDATION_ERROR"
    assert count_rows(db_session, ComplianceReview) == 0
    assert reload_case(db_session, case.id).version == original_version


@pytest.mark.parametrize("status", COMPLIANCE_CLOSED_STATUSES, ids=lambda value: value.value)
def test_closed_compliance_rejects_new_reviews_with_409(
    client, db_session: Session, status: OpportunityStatus
) -> None:
    _region, specialist, _manager, case = _setup(db_session, status=status)
    original_version = case.version

    # COMPLIANCE_CLOSED is checked before the D-48 token, so a stale token on a
    # closed case still yields COMPLIANCE_CLOSED (never a token error).
    response = _post(client, case, specialist, _body(version=999))
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "COMPLIANCE_CLOSED"
    assert "closed" in response.json()["message"].lower()
    assert count_rows(db_session, ComplianceReview) == 0
    assert audit_rows(db_session, case.id) == []
    assert reload_case(db_session, case.id).version == original_version


def test_stale_token_is_409_and_writes_nothing(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    original_version = case.version

    response = _post(client, case, specialist, _body(version=original_version + 1))
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "STALE_VERSION"
    assert count_rows(db_session, ComplianceReview) == 0
    assert audit_rows(db_session, case.id) == []
    assert reload_case(db_session, case.id).version == original_version


@pytest.mark.parametrize("status", EVIDENCE_OPEN_STATUSES, ids=lambda value: value.value)
def test_open_statuses_accept_a_review(
    client, db_session: Session, status: OpportunityStatus
) -> None:
    _region, specialist, _manager, case = _setup(db_session, status=status)

    response = _post(client, case, specialist)
    assert response.status_code == 201, response.text


def test_authorization_401_403_404(client, db_session: Session) -> None:
    _region, _specialist, _manager, case = _setup(db_session)
    other_region = make_region(db_session, "CHN-YUN")
    foreign = make_user(db_session, roles=["specialist"], region_ids=[other_region.id])
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()

    unauthenticated = client.post(compliance_url(case), json=_body())
    assert unauthenticated.status_code == 401

    out_of_scope = _post(client, case, foreign)
    assert out_of_scope.status_code == 403
    assert out_of_scope.json()["code"] == "FORBIDDEN"

    missing = client.post(
        f"{API}/cases/{uuid.uuid4()}/compliance",
        json=_body(),
        headers=auth_headers(foreign),
    )
    assert missing.status_code == 404

    allowed = _post(client, case, admin)
    assert allowed.status_code == 201, allowed.text


def test_append_only_surface_and_no_transition_side_effect(client, db_session: Session) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    original_version = case.version
    headers = auth_headers(specialist)
    created = client.post(compliance_url(case), json=_body(), headers=headers)
    assert created.status_code == 201

    for method in ("put", "delete", "patch"):
        response = getattr(client, method)(compliance_url(case), headers=headers)
        assert response.status_code == 405, (method, response.text)

    stored = db_session.scalar(
        select(ComplianceReview).where(ComplianceReview.opportunity_id == case.id)
    )
    db_session.expire_all()
    assert stored is not None
    assert stored.decision is ComplianceDecision.PASSED
    case_reloaded = reload_case(db_session, case.id)
    assert case_reloaded.status is OpportunityStatus.IN_PROGRESS
    assert case_reloaded.version == original_version + 1

    replay = client.post(compliance_url(case), json=_body(), headers=headers)
    assert replay.status_code == 409, replay.text
    assert replay.json()["code"] == "STALE_VERSION"
    assert count_rows(db_session, ComplianceReview) == 1

    second = client.post(
        compliance_url(case), json=_body(version=original_version + 1), headers=headers
    )
    assert second.status_code == 201, second.text
    assert count_rows(db_session, ComplianceReview) == 2
    assert reload_case(db_session, case.id).version == original_version + 2


def test_transition_token_taken_before_review_is_stale(client, db_session: Session) -> None:
    _region, specialist, manager, case = _setup(db_session)
    token = case.version
    headers = auth_headers(specialist)

    submitted = client.post(compliance_url(case), json=_body(), headers=headers)
    assert submitted.status_code == 201, submitted.text

    stale = _to_transport(client, case, manager, version=token, reason="All evidence valid")
    assert stale.status_code == 409, stale.text
    assert stale.json()["code"] == "STALE_VERSION"

    refreshed = reload_case(db_session, case.id)
    confirmed = _to_transport(
        client, case, manager, version=refreshed.version, reason="All evidence valid"
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "IN_TRANSPORT"
    assert confirmed.json()["version"] == token + 2


def test_newer_valid_review_unblocks_transport(client, db_session: Session) -> None:
    _region, specialist, manager, case = _setup(db_session)

    make_review(
        db_session,
        case,
        items=[
            {"item": "OWNERSHIP", "status": "VALID"},
            {"item": "ORIGIN_TRACEABILITY", "status": "MISSING"},
            {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
        ],
        reviewer=specialist,
        created_at=NOW,
    )
    db_session.commit()

    blocked = _to_transport(client, case, manager, reason="All mandatory evidence valid")
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "COMPLIANCE_INCOMPLETE"

    make_review(
        db_session,
        case,
        items=[dict(item) for item in VALID_ITEMS],
        reviewer=specialist,
        created_at=LATER,
    )
    db_session.commit()

    confirmed = _to_transport(client, case, manager, reason="All mandatory evidence valid")
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "IN_TRANSPORT"


def test_newer_missing_core_review_reblocks_transport(client, db_session: Session) -> None:
    _region, specialist, manager, case = _setup(db_session)

    make_review(
        db_session,
        case,
        items=[dict(item) for item in VALID_ITEMS],
        reviewer=specialist,
        created_at=NOW,
    )
    make_review(
        db_session,
        case,
        items=[
            {"item": "OWNERSHIP", "status": "VALID"},
            {"item": "ORIGIN_TRACEABILITY", "status": "EXPIRED"},
            {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
        ],
        reviewer=specialist,
        created_at=LATER,
    )
    db_session.commit()

    blocked = _to_transport(client, case, manager, reason="An older review passed")
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "COMPLIANCE_INCOMPLETE"
    assert "ORIGIN_TRACEABILITY (EXPIRED)" in blocked.json()["message"]
    assert reload_case(db_session, case.id).status is OpportunityStatus.IN_PROGRESS


def test_detail_publishes_the_checklist_and_derived_review_fields(
    client, db_session: Session
) -> None:
    _region, specialist, _manager, case = _setup(db_session)
    _post(client, case, specialist)
    db_session.expire_all()

    detail = client.get(case_detail_url(case), headers=auth_headers(specialist))
    assert detail.status_code == 200, detail.text
    body = detail.json()

    checklist = body["compliance_checklist"]
    assert checklist["version"] == "v1"
    assert [entry["code"] for entry in checklist["core"]] == [
        "OWNERSHIP",
        "ORIGIN_TRACEABILITY",
        "SPECIES_IDENTIFICATION",
    ]
    assert [entry["code"] for entry in checklist["advisory"]] == [
        "HARVEST_PERMIT",
        "TRADE_PERMISSION",
        "SITE_ACCESS",
        "CONTRACTOR_QUALIFICATION",
    ]
    assert all(entry["label"] for entry in checklist["core"] + checklist["advisory"])

    review = body["compliance_reviews"][0]
    assert review["decision"] == "PASSED"
    assert review["core_missing"] == []
    assert review["advisory_warnings"] == [{"code": "HARVEST_PERMIT", "status": "MISSING"}]


# ---------------------------------------------------------------------------
# REPLAY review ordering and the fail-closed tie group
# ---------------------------------------------------------------------------

CORE_VALID_ITEMS = [dict(item) for item in VALID_ITEMS]

OWNERSHIP_MISSING_ITEMS = [
    {"item": "OWNERSHIP", "status": "MISSING"},
    {"item": "ORIGIN_TRACEABILITY", "status": "VALID"},
    {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
]


def _submit_review(client, session: Session, case, user, items: list[dict]) -> dict:
    current = reload_case(session, case.id)
    response = client.post(
        compliance_url(case),
        json={
            "checklist_version": "v1",
            "items": items,
            "version": current.version,
        },
        headers=auth_headers(user),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _instant(value: str):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def test_replay_incomplete_then_corrected_review_confirms_without_reset(
    client, db_session: Session
) -> None:
    """The normal demo flow: submit incomplete -> 409 -> correct -> confirm."""

    _region, specialist, manager, case = _setup(
        db_session, mode=Mode.REPLAY, status=OpportunityStatus.IN_PROGRESS
    )

    failing = _submit_review(client, db_session, case, specialist, OWNERSHIP_MISSING_ITEMS)
    assert failing["decision"] == "PENDING"

    current = reload_case(db_session, case.id)
    blocked = _to_transport(
        client,
        case,
        manager,
        version=current.version,
        reason="First attempt, evidence incomplete",
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "COMPLIANCE_INCOMPLETE"
    assert "OWNERSHIP (MISSING)" in blocked.json()["message"]

    corrected = _submit_review(client, db_session, case, specialist, CORE_VALID_ITEMS)
    assert corrected["decision"] == "PASSED"
    assert _instant(corrected["created_at"]) > _instant(failing["created_at"])

    current = reload_case(db_session, case.id)
    confirmed = _to_transport(
        client, case, manager, version=current.version, reason="Corrected evidence is complete"
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "IN_TRANSPORT"

    detail = client.get(case_detail_url(case), headers=auth_headers(specialist))
    assert detail.status_code == 200, detail.text
    reviews = detail.json()["compliance_reviews"]
    assert [review["decision"] for review in reviews] == ["PASSED", "PENDING"]
    assert _instant(reviews[0]["created_at"]) > _instant(reviews[1]["created_at"])


def test_replay_resubmission_outcomes_are_reproducible_across_cases(
    client, db_session: Session
) -> None:
    region, specialist, manager, first = _setup(
        db_session, mode=Mode.REPLAY, status=OpportunityStatus.IN_PROGRESS
    )
    second = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.IN_PROGRESS,
        owner=specialist,
        mode=Mode.REPLAY,
    )
    db_session.commit()

    outcomes = []
    for case in (first, second):
        _submit_review(client, db_session, case, specialist, OWNERSHIP_MISSING_ITEMS)
        current = reload_case(db_session, case.id)
        blocked = _to_transport(client, case, manager, version=current.version, reason="Tie")

        _submit_review(client, db_session, case, specialist, CORE_VALID_ITEMS)
        current = reload_case(db_session, case.id)
        confirmed = _to_transport(client, case, manager, version=current.version, reason="Complete")

        detail = client.get(case_detail_url(case), headers=auth_headers(specialist))
        assert detail.status_code == 200, detail.text
        reviews = detail.json()["compliance_reviews"]
        outcomes.append(
            (
                blocked.status_code,
                confirmed.status_code,
                [review["decision"] for review in reviews],
                [review["core_missing"] for review in reviews],
                [review["created_at"] for review in reviews],
            )
        )

    assert outcomes[0] == outcomes[1]
    assert outcomes[0][0] == 409
    assert outcomes[0][1] == 200
    assert outcomes[0][2] == ["PASSED", "PENDING"]
    assert outcomes[0][3] == [[], ["OWNERSHIP"]]


def test_replay_resubmitted_passed_reviews_remain_confirmable(client, db_session: Session) -> None:
    _region, specialist, manager, case = _setup(
        db_session, mode=Mode.REPLAY, status=OpportunityStatus.IN_PROGRESS
    )

    first = _submit_review(client, db_session, case, specialist, CORE_VALID_ITEMS)
    second = _submit_review(client, db_session, case, specialist, CORE_VALID_ITEMS)
    assert first["decision"] == second["decision"] == "PASSED"
    assert _instant(second["created_at"]) > _instant(first["created_at"])

    current = reload_case(db_session, case.id)
    confirmed = _to_transport(client, case, manager, version=current.version, reason="All pass")
    assert confirmed.status_code == 200, confirmed.text


def test_tied_latest_reviews_fail_closed_with_pinned_ids(client, db_session: Session) -> None:
    _region, _specialist, manager, case = _setup(
        db_session, mode=Mode.REPLAY, status=OpportunityStatus.IN_PROGRESS
    )
    tied_at = LATER
    make_review(
        db_session,
        case,
        items=CORE_VALID_ITEMS,
        created_at=tied_at,
        review_id=uuid.UUID(int=1),
    )
    make_review(
        db_session,
        case,
        items=OWNERSHIP_MISSING_ITEMS,
        created_at=tied_at,
        review_id=uuid.UUID(int=2),
    )
    db_session.commit()

    blocked = _to_transport(client, case, manager, reason="Only the tied PASSED row counts")
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "COMPLIANCE_INCOMPLETE"
    assert "OWNERSHIP (MISSING)" in blocked.json()["message"]
    assert "tied review" in blocked.json()["message"]
    assert reload_case(db_session, case.id).status is OpportunityStatus.IN_PROGRESS

    detail = client.get(case_detail_url(case), headers=auth_headers(manager))
    assert detail.status_code == 200, detail.text
    reviews = detail.json()["compliance_reviews"]
    assert [review["decision"] for review in reviews] == ["PENDING", "PASSED"]


def test_tied_reviews_differing_only_by_status_keep_stable_labels(
    client, db_session: Session
) -> None:
    _region, _specialist, manager, case = _setup(
        db_session, mode=Mode.REPLAY, status=OpportunityStatus.IN_PROGRESS
    )
    tied_at = LATER
    missing = [dict(item) for item in OWNERSHIP_MISSING_ITEMS]
    expired = [
        dict(item) if item["item"] != "OWNERSHIP" else {"item": "OWNERSHIP", "status": "EXPIRED"}
        for item in OWNERSHIP_MISSING_ITEMS
    ]
    make_review(
        db_session,
        case,
        items=missing,
        created_at=tied_at,
        review_id=uuid.UUID(int=1),
    )
    make_review(
        db_session,
        case,
        items=expired,
        created_at=tied_at,
        review_id=uuid.UUID(int=2),
    )
    db_session.commit()

    blocked = _to_transport(client, case, manager, reason="Both tied fail")
    assert blocked.status_code == 409, blocked.text
    message = blocked.json()["message"]
    assert "tied review 1" in message
    assert "tied review 2" in message
    assert "OWNERSHIP (EXPIRED)" in message
    assert "OWNERSHIP (MISSING)" in message
    # Content ordering, never UUID order: EXPIRED sorts before MISSING.
    assert message.index("OWNERSHIP (EXPIRED)") < message.index("OWNERSHIP (MISSING)")


def test_tied_v0_and_v1_reviews_fail_closed(client, db_session: Session) -> None:
    _region, _specialist, manager, case = _setup(
        db_session, mode=Mode.REPLAY, status=OpportunityStatus.IN_PROGRESS
    )
    tied_at = LATER
    make_review(
        db_session,
        case,
        items=CORE_VALID_ITEMS,
        created_at=tied_at,
        checklist_version="v1",
        review_id=uuid.UUID(int=1),
    )
    make_review(
        db_session,
        case,
        items=CORE_VALID_ITEMS,
        created_at=tied_at,
        checklist_version="v0",
        decision=ComplianceDecision.PASSED,
        review_id=uuid.UUID(int=2),
    )
    db_session.commit()

    blocked = _to_transport(client, case, manager, reason="Mixed versions")
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "COMPLIANCE_INCOMPLETE"
    assert "checklist version 'v0'" in blocked.json()["message"]
    assert "tied review 1" in blocked.json()["message"]


@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"item": "HARVEST_PERMIT", "status": "VALID"}],
    ],
    ids=["empty", "advisory-only"],
)
def test_tied_reviews_with_empty_or_absent_items_fail_closed(
    client, db_session: Session, items: list[dict]
) -> None:
    _region, _specialist, manager, case = _setup(
        db_session, mode=Mode.REPLAY, status=OpportunityStatus.IN_PROGRESS
    )
    tied_at = LATER
    make_review(
        db_session,
        case,
        items=items,
        created_at=tied_at,
        review_id=uuid.UUID(int=2),
    )
    make_review(
        db_session,
        case,
        items=CORE_VALID_ITEMS,
        created_at=tied_at,
        review_id=uuid.UUID(int=1),
    )
    db_session.commit()

    blocked = _to_transport(client, case, manager, reason="Absent core items")
    assert blocked.status_code == 409, blocked.text
    message = blocked.json()["message"]
    for code in ("OWNERSHIP", "ORIGIN_TRACEABILITY", "SPECIES_IDENTIFICATION"):
        assert f"{code} (MISSING)" in message


def test_tied_group_message_merges_the_blocking_codes(client, db_session: Session) -> None:
    """A tied group with two failing rows names both blocking core statuses."""

    _region, _specialist, manager, case = _setup(db_session, status=OpportunityStatus.IN_PROGRESS)
    tied_at = LATER
    make_review(
        db_session,
        case,
        items=[
            {"item": "OWNERSHIP", "status": "MISSING"},
            {"item": "ORIGIN_TRACEABILITY", "status": "VALID"},
            {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
        ],
        created_at=tied_at,
        review_id=uuid.UUID(int=1),
    )
    make_review(
        db_session,
        case,
        items=[
            {"item": "OWNERSHIP", "status": "UNKNOWN"},
            {"item": "ORIGIN_TRACEABILITY", "status": "VALID"},
            {"item": "SPECIES_IDENTIFICATION", "status": "VALID"},
        ],
        created_at=tied_at,
        review_id=uuid.UUID(int=2),
    )
    db_session.commit()

    blocked = _to_transport(client, case, manager, reason="Missing mandatory evidence")
    assert blocked.status_code == 409, blocked.text
    message = blocked.json()["message"]
    assert "OWNERSHIP (MISSING)" in message
    assert "OWNERSHIP (UNKNOWN)" in message


def test_a_replay_review_cannot_satisfy_a_live_case_gate(client, db_session: Session) -> None:
    """The reviews query is mode-scoped: cross-mode evidence is invisible."""

    _region, _specialist, manager, case = _setup(
        db_session, status=OpportunityStatus.IN_PROGRESS, mode=Mode.LIVE
    )
    make_review(
        db_session,
        case,
        items=[dict(item) for item in VALID_ITEMS],
        mode=Mode.REPLAY,
    )
    db_session.commit()

    blocked = _to_transport(client, case, manager, reason="Wrong namespace")
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "COMPLIANCE_INCOMPLETE"
    assert "none exists for this case" in blocked.json()["message"]
    assert reload_case(db_session, case.id).status is OpportunityStatus.IN_PROGRESS


def test_stored_passed_decision_with_invalid_items_is_still_refused(
    client, db_session: Session
) -> None:
    """The items are re-derived: a stored PASSED decision cannot mask a failure."""

    _region, _specialist, manager, case = _setup(db_session, status=OpportunityStatus.IN_PROGRESS)
    make_review(
        db_session,
        case,
        items=OWNERSHIP_MISSING_ITEMS,
        decision=ComplianceDecision.PASSED,
    )
    db_session.commit()

    blocked = _to_transport(client, case, manager, reason="Stored PASSED")
    assert blocked.status_code == 409, blocked.text
    assert "OWNERSHIP (MISSING)" in blocked.json()["message"]
    assert reload_case(db_session, case.id).status is OpportunityStatus.IN_PROGRESS
