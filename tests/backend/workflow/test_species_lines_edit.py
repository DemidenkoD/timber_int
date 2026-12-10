"""``PUT /cases/{id}/species-lines``: replace, version token and RBAC (D-63).

The replacement is atomic: a stale token, a terminal case or an invalid line
writes nothing, and the stored set is deleted/re-created explicitly (the FK is
``ON DELETE RESTRICT`` everywhere, so no cascade may be relied on).
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from workflow_support import (
    NOW,
    actions_for,
    audit_rows,
    auth_headers,
    make_case,
    make_distribution,
    make_region,
    make_species,
    make_species_line,
    make_user,
    reload_case,
    species_lines_url,
)

from app.models.cases import CaseSpeciesLine
from app.models.enums import OpportunityStatus


def _context(session: Session, *, status: OpportunityStatus = OpportunityStatus.OPEN):
    region = make_region(session)
    first = make_species(session, "Swietenia macrophylla")
    second = make_species(session, "Cedrela odorata")
    make_distribution(session, first, region)
    make_distribution(session, second, region)
    user = make_user(session, roles=["specialist"], region_ids=[region.id])
    case = make_case(session, region=region, status=status, owner=user)
    line = make_species_line(
        session,
        case,
        species=first,
        expected_volume_m3=40,
        created_at=NOW,
    )
    session.commit()
    return region, first, second, user, case, line


def _rows(session: Session, case) -> list[CaseSpeciesLine]:
    # Writes from the API happen in another session; drop this cache first.
    session.expire_all()
    return list(
        session.scalars(
            select(CaseSpeciesLine)
            .where(CaseSpeciesLine.opportunity_id == case.id)
            .order_by(CaseSpeciesLine.created_at, CaseSpeciesLine.id)
        )
    )


def _payload(version: int, *lines: dict) -> dict:
    return {"version": version, "lines": list(lines)}


def test_replace_deletes_and_recreates_and_bumps_the_case_version(
    client, db_session: Session
) -> None:
    _region, _first, second, user, case, line = _context(db_session)
    old_line_id = line.id

    response = client.put(
        species_lines_url(case),
        json=_payload(
            1,
            {"species_id": str(second.id), "expected_volume_m3": 25},
        ),
        headers=auth_headers(user),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["version"] == 2
    assert [item["species"]["scientific_name"] for item in body["species_lines"]] == [
        "Cedrela odorata"
    ]
    assert body["species_lines"][0]["expected_volume_m3"] == 25.0

    stored = _rows(db_session, case)
    assert [row.species_id for row in stored] == [second.id]
    assert old_line_id not in {row.id for row in stored}
    assert reload_case(db_session, case.id).version == 2

    assert "case.species_lines_updated" in actions_for(db_session, case.id)
    update_row = next(
        row for row in audit_rows(db_session, case.id) if row.action == "case.species_lines_updated"
    )
    assert len(update_row.before["species_lines"]) == 1
    assert len(update_row.after["species_lines"]) == 1
    assert update_row.after["version"] == 2


def test_a_supplied_line_id_keeps_the_identity(client, db_session: Session) -> None:
    _region, _first, _second, user, case, line = _context(db_session)

    response = client.put(
        species_lines_url(case),
        json=_payload(
            1,
            {
                "id": str(line.id),
                "species_id": str(line.species_id),
                "expected_volume_m3": 55,
            },
        ),
        headers=auth_headers(user),
    )
    assert response.status_code == 200, response.text
    stored = _rows(db_session, case)
    assert len(stored) == 1
    assert stored[0].id == line.id
    assert float(stored[0].expected_volume_m3) == 55.0


def test_an_empty_replacement_clears_the_set(client, db_session: Session) -> None:
    _region, _first, _second, user, case, _line = _context(db_session)

    response = client.put(
        species_lines_url(case),
        json=_payload(1),
        headers=auth_headers(user),
    )
    assert response.status_code == 200, response.text
    assert response.json()["species_lines"] == []
    assert _rows(db_session, case) == []
    # No orphan: the row is gone, not detached from the case.
    assert int(db_session.scalar(select(func.count()).select_from(CaseSpeciesLine)) or 0) == 0


def test_a_stale_version_is_409_and_writes_nothing(client, db_session: Session) -> None:
    _region, _first, second, user, case, line = _context(db_session)

    response = client.put(
        species_lines_url(case),
        json=_payload(
            99,
            {"species_id": str(second.id)},
        ),
        headers=auth_headers(user),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "STALE_VERSION"
    stored = _rows(db_session, case)
    assert [row.id for row in stored] == [line.id]
    assert reload_case(db_session, case.id).version == 1


def test_a_terminal_case_is_409_case_terminal(client, db_session: Session) -> None:
    _region, _first, second, user, case, _line = _context(
        db_session, status=OpportunityStatus.CLOSED
    )

    response = client.put(
        species_lines_url(case),
        json=_payload(1, {"species_id": str(second.id)}),
        headers=auth_headers(user),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "CASE_TERMINAL"


def test_a_species_without_presence_is_422_and_writes_nothing(client, db_session: Session) -> None:
    _region, _first, _second, user, case, line = _context(db_session)
    absent = make_species(db_session, "Tectona grandis")
    db_session.commit()

    response = client.put(
        species_lines_url(case),
        json=_payload(1, {"species_id": str(absent.id)}),
        headers=auth_headers(user),
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "SPECIES_NOT_PRESENT_IN_REGION"
    assert [row.id for row in _rows(db_session, case)] == [line.id]


def test_a_duplicate_pair_is_422(client, db_session: Session) -> None:
    _region, first, _second, user, case, line = _context(db_session)

    response = client.put(
        species_lines_url(case),
        json=_payload(
            1,
            {"species_id": str(first.id)},
            {"species_id": str(first.id)},
        ),
        headers=auth_headers(user),
    )
    assert response.status_code == 422, response.text
    assert [row.id for row in _rows(db_session, case)] == [line.id]


def test_a_line_id_from_another_case_is_422(client, db_session: Session) -> None:
    region, _first, second, user, case, _line = _context(db_session)
    other_case = make_case(db_session, region=region, status=OpportunityStatus.OPEN, owner=user)
    foreign_line = make_species_line(db_session, other_case, species=second, expected_volume_m3=5)
    db_session.commit()

    response = client.put(
        species_lines_url(case),
        json=_payload(
            1,
            {
                "id": str(foreign_line.id),
                "species_id": str(second.id),
            },
        ),
        headers=auth_headers(user),
    )
    assert response.status_code == 422, response.text
    assert foreign_line.id in {row.id for row in _rows(db_session, other_case)}
    assert {row.id for row in _rows(db_session, case)} == {_line.id}


def test_an_id_that_is_no_line_of_this_case_is_422(client, db_session: Session) -> None:
    """N4: ``id`` keeps an existing identity; it is never a client-chosen PK."""

    _region, first, _second, user, case, line = _context(db_session)

    response = client.put(
        species_lines_url(case),
        json=_payload(
            1,
            {
                "id": str(uuid.uuid4()),
                "species_id": str(first.id),
                "expected_volume_m3": 10,
            },
        ),
        headers=auth_headers(user),
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert {row.id for row in _rows(db_session, case)} == {line.id}
    assert reload_case(db_session, case.id).version == 1


def test_a_retained_id_keeps_its_created_at(client, db_session: Session) -> None:
    _region, first, _second, user, case, line = _context(db_session)

    response = client.put(
        species_lines_url(case),
        json=_payload(
            1,
            {
                "id": str(line.id),
                "species_id": str(first.id),
                "expected_volume_m3": 77,
            },
        ),
        headers=auth_headers(user),
    )
    assert response.status_code == 200, response.text
    stored = _rows(db_session, case)
    assert len(stored) == 1
    assert stored[0].id == line.id
    assert stored[0].created_at == NOW
    assert float(stored[0].expected_volume_m3) == 77.0


def test_out_of_scope_caller_is_403(client, db_session: Session) -> None:
    _region, _first, second, _user, case, _line = _context(db_session)
    other_region = make_region(db_session, "CHN-YUN")
    outsider = make_user(db_session, roles=["specialist"], region_ids=[other_region.id])
    db_session.commit()

    response = client.put(
        species_lines_url(case),
        json=_payload(1, {"species_id": str(second.id)}),
        headers=auth_headers(outsider),
    )
    assert response.status_code == 403, response.text


def test_admin_may_edit_lines_in_scope(client, db_session: Session) -> None:
    _region, _first, second, _user, case, _line = _context(db_session)
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()

    response = client.put(
        species_lines_url(case),
        json=_payload(1, {"species_id": str(second.id)}),
        headers=auth_headers(admin),
    )
    assert response.status_code == 200, response.text


def test_unknown_case_is_404(client, db_session: Session) -> None:
    _region, _first, _second, user, _case, _line = _context(db_session)

    response = client.put(
        f"/api/v1/cases/{uuid.uuid4()}/species-lines",
        json=_payload(1),
        headers=auth_headers(user),
    )
    assert response.status_code == 404, response.text
