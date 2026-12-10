"""Close invariant for multi-species cases (D-63, ADR-0020 §3.1).

When a case has species lines, the sum of their acquired volumes must equal the
case-level ``acquired_volume_m3``; a mismatch is ``422
SPECIES_LINE_TOTAL_MISMATCH`` and nothing is written (case, version and lines).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session
from workflow_support import (
    VALID_ITEMS,
    auth_headers,
    make_case,
    make_communication,
    make_contractor,
    make_region,
    make_review,
    make_species,
    make_species_line,
    make_user,
    reload_case,
    transition,
)

from app.core.errors import AppError
from app.correlation.species_lines import reconcile_close_lines
from app.models.cases import CaseSpeciesLine
from app.models.enums import OpportunityStatus


def _context(session: Session, *, status=OpportunityStatus.IN_TRANSPORT):
    region = make_region(session)
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    contractor = make_contractor(session, region=region)
    first = make_species(session, "Swietenia macrophylla")
    second = make_species(session, "Cedrela odorata")
    case = make_case(
        session,
        region=region,
        status=status,
        owner=specialist,
        confirmation_reference="PO-CLOSE-0001",
    )
    make_communication(session, case, created_by=specialist, contractor=contractor)
    make_review(session, case, items=[dict(item) for item in VALID_ITEMS])
    line_one = make_species_line(session, case, species=first)
    line_two = make_species_line(session, case, species=second)
    session.commit()
    return region, manager, case, line_one, line_two


def _line_values(session: Session, case) -> dict:
    # The API write happened in another session; drop this session's cache first.
    session.expire_all()
    rows = session.query(CaseSpeciesLine).filter_by(opportunity_id=case.id).all()
    return {
        row.id: None if row.acquired_volume_m3 is None else float(row.acquired_volume_m3)
        for row in rows
    }


def test_close_with_matching_sums_writes_the_lines(client, db_session: Session) -> None:
    _region, manager, case, one, two = _context(db_session)

    response = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Salvage completed",
        acquired_volume_m3=600,
        effort_hours=12,
        species_lines=[
            {"id": str(one.id), "acquired_volume_m3": 250},
            {"id": str(two.id), "acquired_volume_m3": 350},
        ],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "CLOSED"
    assert body["acquired_volume_m3"] == 600.0
    assert body["outcome"] == "SUCCESS"
    assert {line["acquired_volume_m3"] for line in body["species_lines"]} == {
        250.0,
        350.0,
    }
    assert _line_values(db_session, case) == {one.id: 250.0, two.id: 350.0}


def test_close_with_a_mismatch_is_422_and_writes_nothing(client, db_session: Session) -> None:
    _region, manager, case, one, two = _context(db_session)
    original_version = case.version

    response = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Salvage completed",
        acquired_volume_m3=600,
        effort_hours=12,
        species_lines=[
            {"id": str(one.id), "acquired_volume_m3": 250},
            {"id": str(two.id), "acquired_volume_m3": 200},
        ],
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "SPECIES_LINE_TOTAL_MISMATCH"

    stored = reload_case(db_session, case.id)
    assert stored.status is OpportunityStatus.IN_TRANSPORT
    assert stored.version == original_version
    assert stored.acquired_volume_m3 is None
    assert _line_values(db_session, case) == {one.id: None, two.id: None}


def test_close_uses_previously_recorded_line_values(client, db_session: Session) -> None:
    _region, manager, case, one, two = _context(db_session)
    one.acquired_volume_m3 = 200
    two.acquired_volume_m3 = 400
    db_session.commit()

    response = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Salvage completed",
        acquired_volume_m3=600,
        effort_hours=3,
    )
    assert response.status_code == 200, response.text
    assert response.json()["outcome"] == "SUCCESS"


def test_close_without_line_values_is_422(client, db_session: Session) -> None:
    _region, manager, case, _one, _two = _context(db_session)

    response = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Salvage completed",
        acquired_volume_m3=600,
        effort_hours=3,
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "SPECIES_LINE_TOTAL_MISMATCH"
    assert reload_case(db_session, case.id).status is OpportunityStatus.IN_TRANSPORT


def test_close_with_an_unknown_line_id_is_422(client, db_session: Session) -> None:
    import uuid

    _region, manager, case, one, _two = _context(db_session)

    response = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Salvage completed",
        acquired_volume_m3=600,
        effort_hours=3,
        species_lines=[
            {"id": str(one.id), "acquired_volume_m3": 600},
            {"id": str(uuid.uuid4()), "acquired_volume_m3": 0},
        ],
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_line_inputs_are_rejected_on_a_non_close_transition(client, db_session: Session) -> None:
    region = make_region(db_session, "IND-DEO")
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    contractor = make_contractor(db_session, region=region)
    species = make_species(db_session, "Tectona grandis")
    case = make_case(db_session, region=region, status=OpportunityStatus.OPEN)
    line = make_species_line(db_session, case, species=species)
    make_communication(db_session, case, created_by=specialist, contractor=contractor)
    db_session.commit()

    response = transition(
        client,
        case,
        specialist,
        "IN_PROGRESS",
        species_lines=[{"id": str(line.id), "acquired_volume_m3": 1}],
        owner_id=None,
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert reload_case(db_session, case.id).status is OpportunityStatus.OPEN


def test_close_without_lines_keeps_the_plain_metric_rules(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AMZ")
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    contractor = make_contractor(db_session, region=region)
    case = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.IN_TRANSPORT,
        owner=specialist,
        confirmation_reference="PO-NO-LINES",
    )
    make_communication(db_session, case, created_by=specialist, contractor=contractor)
    make_review(db_session, case, items=[dict(item) for item in VALID_ITEMS])
    db_session.commit()

    response = transition(
        client,
        case,
        manager,
        "CLOSED",
        reason="Salvage completed",
        acquired_volume_m3=42,
        effort_hours=1,
    )
    assert response.status_code == 200, response.text
    assert response.json()["species_lines"] == []
    assert response.json()["outcome"] == "SUCCESS"


def test_a_none_line_volume_is_never_treated_as_zero(db_session: Session) -> None:
    """N5: "not recorded" is not 0, so it fails the invariant explicitly."""

    _region, _manager, case, one, _two = _context(db_session)

    with pytest.raises(AppError) as excinfo:
        reconcile_close_lines(
            db_session,
            case,
            [SimpleNamespace(id=one.id, acquired_volume_m3=None)],
            case_total=600,
        )
    assert excinfo.value.code == "SPECIES_LINE_TOTAL_MISMATCH"
    assert excinfo.value.status_code == 422


def test_authenticated_caller_without_manager_role_cannot_close(
    client, db_session: Session
) -> None:
    _region, _manager, case, _one, _two = _context(db_session)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[case.region_id])
    db_session.commit()

    response = transition(
        client,
        case,
        specialist,
        "CLOSED",
        reason="Salvage completed",
        acquired_volume_m3=600,
        effort_hours=1,
    )
    assert response.status_code == 403, response.text
    assert auth_headers(specialist)  # header fixture still valid
