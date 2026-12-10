"""Derived case outcome and the awarded-contractor field action (D-64).

``outcome`` is a read model (never a status) and ``awarded_contractor_id`` is
set/cleared by an audited action, not a transition. The award changes no status,
priority, compliance or eligibility; a terminal case rejects it and ``NULL``
renders as an explicit null (UNKNOWN), never "no contractor needed".
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session
from workflow_support import (
    API,
    actions_for,
    audit_rows,
    auth_headers,
    award_url,
    case_detail_url,
    link_contractor_region,
    make_case,
    make_contractor,
    make_region,
    make_species,
    make_species_line,
    make_user,
    reload_case,
)

from app.models.enums import ApprovalStatus, Mode, OpportunityStatus


def _context(session: Session, **case_kwargs):
    region = make_region(session)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    case = make_case(session, region=region, owner=specialist, **case_kwargs)
    session.commit()
    return region, specialist, case


@pytest.mark.parametrize(
    "status,acquired,expected",
    [
        (OpportunityStatus.OPEN, None, "ONGOING"),
        (OpportunityStatus.IN_PROGRESS, None, "ONGOING"),
        (OpportunityStatus.IN_TRANSPORT, None, "ONGOING"),
        (OpportunityStatus.CLOSED, 120.5, "SUCCESS"),
        (OpportunityStatus.CLOSED, None, "FAILED"),
        (OpportunityStatus.CLOSED, 0, "FAILED"),
        (OpportunityStatus.FAILED, None, "FAILED"),
    ],
)
def test_case_detail_derives_the_outcome_group(
    client, db_session: Session, status, acquired, expected: str
) -> None:
    _region, specialist, case = _context(db_session, status=status, acquired_volume_m3=acquired)

    response = client.get(case_detail_url(case), headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == expected
    assert body["status"] == status.value


def test_case_detail_exposes_lines_and_a_null_award(client, db_session: Session) -> None:
    region, specialist, case = _context(db_session)
    species = make_species(db_session, "Swietenia macrophylla")
    make_species_line(db_session, case, species=species, expected_volume_m3=12)
    db_session.commit()

    response = client.get(case_detail_url(case), headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["species_lines"]) == 1
    assert body["species_lines"][0]["species"]["scientific_name"] == ("Swietenia macrophylla")
    assert body["awarded_contractor"] is None
    assert body["outcome"] == "ONGOING"
    # The award is additive: it did not change the status or priority.
    assert body["status"] == "OPEN"
    assert region is not None


def test_award_sets_and_clears_as_an_audited_field_action(client, db_session: Session) -> None:
    region, specialist, case = _context(db_session)
    contractor = make_contractor(db_session, region=region)
    link_contractor_region(db_session, contractor, region)
    db_session.commit()
    original_status = case.status
    original_priority = float(case.priority_score)

    set_response = client.put(
        award_url(case),
        json={"contractor_id": str(contractor.id), "version": 1},
        headers=auth_headers(specialist),
    )
    assert set_response.status_code == 200, set_response.text
    body = set_response.json()
    assert body["awarded_contractor"] == {
        "id": str(contractor.id),
        "name": contractor.name,
    }
    assert body["status"] == original_status.value
    assert body["priority_score"] == original_priority
    assert body["version"] == 2
    assert "case.awarded_contractor_set" in actions_for(db_session, case.id)
    set_audit = next(
        row
        for row in audit_rows(db_session, case.id)
        if row.action == "case.awarded_contractor_set"
    )
    assert set_audit.actor_type.value == "USER"
    assert set_audit.actor_id == specialist.id
    assert set_audit.before["awarded_contractor_id"] is None
    assert set_audit.after["awarded_contractor_id"] == str(contractor.id)

    clear_response = client.put(
        award_url(case),
        json={"contractor_id": None, "version": 2},
        headers=auth_headers(specialist),
    )
    assert clear_response.status_code == 200, clear_response.text
    cleared = clear_response.json()
    assert cleared["awarded_contractor"] is None
    assert cleared["version"] == 3
    assert "case.awarded_contractor_cleared" in actions_for(db_session, case.id)
    clear_audit = next(
        row
        for row in audit_rows(db_session, case.id)
        if row.action == "case.awarded_contractor_cleared"
    )
    assert clear_audit.before["awarded_contractor_id"] == str(contractor.id)
    assert clear_audit.after["awarded_contractor_id"] is None
    assert reload_case(db_session, case.id).awarded_contractor_id is None


def test_award_version_is_optional(client, db_session: Session) -> None:
    region, specialist, case = _context(db_session)
    contractor = make_contractor(db_session, region=region)
    link_contractor_region(db_session, contractor, region)
    db_session.commit()

    response = client.put(
        award_url(case),
        json={"contractor_id": str(contractor.id)},
        headers=auth_headers(specialist),
    )
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 2


def test_stale_award_version_is_409(client, db_session: Session) -> None:
    region, specialist, case = _context(db_session)
    contractor = make_contractor(db_session, region=region)
    link_contractor_region(db_session, contractor, region)
    db_session.commit()

    response = client.put(
        award_url(case),
        json={"contractor_id": str(contractor.id), "version": 9},
        headers=auth_headers(specialist),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "STALE_VERSION"
    assert reload_case(db_session, case.id).awarded_contractor_id is None


def test_admin_alone_is_forbidden(client, db_session: Session) -> None:
    region, _specialist, case = _context(db_session)
    contractor = make_contractor(db_session, region=region)
    link_contractor_region(db_session, contractor, region)
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()

    response = client.put(
        award_url(case),
        json={"contractor_id": str(contractor.id)},
        headers=auth_headers(admin),
    )
    assert response.status_code == 403, response.text


def test_a_multi_role_admin_may_award(client, db_session: Session) -> None:
    region, _specialist, case = _context(db_session)
    contractor = make_contractor(db_session, region=region)
    link_contractor_region(db_session, contractor, region)
    admin_manager = make_user(db_session, roles=["admin", "manager"], region_ids=[region.id])
    db_session.commit()

    response = client.put(
        award_url(case),
        json={"contractor_id": str(contractor.id)},
        headers=auth_headers(admin_manager),
    )
    assert response.status_code == 200, response.text


def test_out_of_scope_caller_is_403(client, db_session: Session) -> None:
    region, _specialist, case = _context(db_session)
    contractor = make_contractor(db_session, region=region)
    link_contractor_region(db_session, contractor, region)
    other = make_region(db_session, "CHN-YUN")
    outsider = make_user(db_session, roles=["manager"], region_ids=[other.id])
    db_session.commit()

    response = client.put(
        award_url(case),
        json={"contractor_id": str(contractor.id)},
        headers=auth_headers(outsider),
    )
    assert response.status_code == 403, response.text


def test_unknown_case_is_404(client, db_session: Session) -> None:
    region, specialist, _case = _context(db_session)
    contractor = make_contractor(db_session, region=region)
    link_contractor_region(db_session, contractor, region)
    db_session.commit()

    response = client.put(
        f"{API}/cases/{uuid.uuid4()}/awarded-contractor",
        json={"contractor_id": str(contractor.id)},
        headers=auth_headers(specialist),
    )
    assert response.status_code == 404, response.text


def test_terminal_case_is_409(client, db_session: Session) -> None:
    region, specialist, case = _context(
        db_session, status=OpportunityStatus.CLOSED, acquired_volume_m3=10
    )
    contractor = make_contractor(db_session, region=region)
    link_contractor_region(db_session, contractor, region)
    db_session.commit()

    response = client.put(
        award_url(case),
        json={"contractor_id": str(contractor.id), "version": case.version},
        headers=auth_headers(specialist),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "CASE_TERMINAL"


def test_unknown_contractor_is_422(client, db_session: Session) -> None:
    _region, specialist, case = _context(db_session)

    response = client.put(
        award_url(case),
        json={"contractor_id": str(uuid.uuid4())},
        headers=auth_headers(specialist),
    )
    assert response.status_code == 422, response.text


def test_other_mode_contractor_is_422(client, db_session: Session) -> None:
    region, specialist, case = _context(db_session)
    replay_region = make_region(db_session, "SAM-AMZ", mode=Mode.REPLAY)
    foreign = make_contractor(db_session, region=replay_region)
    link_contractor_region(db_session, foreign, replay_region)
    db_session.commit()

    response = client.put(
        award_url(case),
        json={"contractor_id": str(foreign.id)},
        headers=auth_headers(specialist),
    )
    assert response.status_code == 422, response.text
    assert region is not None


def test_contractor_outside_the_caller_regions_is_422(client, db_session: Session) -> None:
    region, specialist, case = _context(db_session)
    other_region = make_region(db_session, "LAT-GULF")
    invisible = make_contractor(db_session, region=other_region)
    link_contractor_region(db_session, invisible, other_region)
    db_session.commit()

    response = client.put(
        award_url(case),
        json={"contractor_id": str(invisible.id)},
        headers=auth_headers(specialist),
    )
    assert response.status_code == 422, response.text
    assert region is not None


def test_a_pending_contractor_is_not_gated_by_approval(client, db_session: Session) -> None:
    """Approval status is deliberately not a gate (the field records what happened)."""

    region, specialist, case = _context(db_session)
    pending = make_contractor(db_session, region=region)
    pending.approval_status = ApprovalStatus.PENDING
    link_contractor_region(db_session, pending, region)
    db_session.commit()

    response = client.put(
        award_url(case),
        json={"contractor_id": str(pending.id)},
        headers=auth_headers(specialist),
    )
    assert response.status_code == 200, response.text
