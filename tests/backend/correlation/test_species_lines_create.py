"""Case creation with multi-species lines (D-63, P1-10, ADR-0019 §5.2).

Covers the create payload (with/without lines), the presence-row rule, the
duplicate line guard and the D-65 ``CASE_OPEN`` grant. v0.3 removed the per-line
order reference and the over-order warning (D-93).
"""

from __future__ import annotations

import uuid

from correlation_support import (
    API,
    audit_rows,
    auth_headers,
    cases_for,
    make_case,
    make_case_line,
    make_distribution,
    make_region,
    make_species,
    make_stockpile,
    make_user,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.correlation.species_lines import case_line_reads
from app.models.cases import CaseSpeciesLine
from app.models.enums import Mode, OpportunityStatus, PresenceStatus

REASON = "Operator observed a lawful multi-species salvage lead"


def _context(session: Session):
    region = make_region(session, "SAM-AMZ")
    mahogany = make_species(session, "Swietenia macrophylla")
    cedar = make_species(session, "Cedrela odorata")
    make_distribution(session, mahogany, region)
    # A presence row is required for every line; UNKNOWN is still a presence row
    # (unknown is not absent, C-09), so this exercises the accepted case too.
    make_distribution(session, cedar, region, PresenceStatus.UNKNOWN)
    make_stockpile(session, species=mahogany, desired_m3=100)
    user = make_user(session, roles=["specialist"], region_ids=[region.id])
    session.commit()
    return region, mahogany, cedar, user


def _payload(region, lines) -> dict:
    return {
        "region_id": str(region.id),
        "reason": REASON,
        "species_lines": lines,
    }


def _line(species, *, expected=None) -> dict:
    line: dict = {"species_id": str(species.id)}
    if expected is not None:
        line["expected_volume_m3"] = expected
    return line


def _line_count(session: Session) -> int:
    return int(session.scalar(select(func.count()).select_from(CaseSpeciesLine)) or 0)


def test_create_with_species_lines_serialises_and_audits_them(client, db_session: Session) -> None:
    region, mahogany, cedar, user = _context(db_session)

    response = client.post(
        f"{API}/cases",
        json=_payload(
            region,
            [
                _line(mahogany, expected=80),
                _line(cedar, expected=20),
            ],
        ),
        headers=auth_headers(user),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "OPEN"
    assert body["outcome"] == "ONGOING"
    assert body["awarded_contractor"] is None
    assert len(body["species_lines"]) == 2
    rendered = {line["species"]["scientific_name"]: line for line in body["species_lines"]}
    assert rendered["Swietenia macrophylla"]["expected_volume_m3"] == 80.0
    assert rendered["Swietenia macrophylla"]["acquired_volume_m3"] is None
    assert rendered["Cedrela odorata"]["unit"] == "m³"
    assert rendered["Cedrela odorata"]["mode"] == "LIVE"
    assert "demand_id" not in rendered["Cedrela odorata"]

    assert _line_count(db_session) == 2
    case = cases_for(db_session, region)[0]
    created = audit_rows(db_session, case.id)[0]
    assert created.action == "case.created"
    assert len(created.after["species_lines"]) == 2


def test_create_without_lines_returns_an_empty_list(client, db_session: Session) -> None:
    region, _mahogany, _cedar, user = _context(db_session)

    response = client.post(
        f"{API}/cases",
        json={"region_id": str(region.id), "reason": REASON},
        headers=auth_headers(user),
    )
    assert response.status_code == 201, response.text
    assert response.json()["species_lines"] == []
    assert _line_count(db_session) == 0


def test_species_without_a_presence_row_is_422_and_writes_nothing(
    client, db_session: Session
) -> None:
    region, _mahogany, _cedar, user = _context(db_session)
    absent = make_species(db_session, "Tectona grandis")
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(region, [_line(absent)]),
        headers=auth_headers(user),
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "SPECIES_NOT_PRESENT_IN_REGION"
    assert cases_for(db_session, region) == []
    assert _line_count(db_session) == 0


def test_unknown_species_is_422(client, db_session: Session) -> None:
    region, _mahogany, _cedar, user = _context(db_session)

    response = client.post(
        f"{API}/cases",
        json=_payload(region, [{"species_id": str(uuid.uuid4())}]),
        headers=auth_headers(user),
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_duplicate_species_line_is_rejected(client, db_session: Session) -> None:
    region, mahogany, _cedar, user = _context(db_session)

    response = client.post(
        f"{API}/cases",
        json=_payload(region, [_line(mahogany), _line(mahogany)]),
        headers=auth_headers(user),
    )
    assert response.status_code == 422, response.text
    assert cases_for(db_session, region) == []


def test_presence_with_unknown_or_uncertain_status_is_accepted(client, db_session: Session) -> None:
    """D-71: only a *missing* presence row is absence; unknown is not absent.

    ``specs/03`` §11 previously required a positive presence status; the frozen
    contract, ADR-0019 §5.2 and D-71 accept any presence row (C-09).
    """

    region = make_region(db_session, "SAM-AMZ")
    unknown = make_species(db_session, "Swietenia macrophylla")
    uncertain = make_species(db_session, "Cedrela odorata")
    make_distribution(db_session, unknown, region, PresenceStatus.UNKNOWN)
    make_distribution(db_session, uncertain, region, PresenceStatus.UNCERTAIN)
    user = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(region, [_line(unknown), _line(uncertain)]),
        headers=auth_headers(user),
    )
    assert response.status_code == 201, response.text
    assert len(response.json()["species_lines"]) == 2


def test_create_requires_the_case_open_grant(client, db_session: Session) -> None:
    region, mahogany, _cedar, _user = _context(db_session)
    read_only = make_user(
        db_session,
        roles=["specialist"],
        region_ids=[region.id],
        permissions=[],
    )
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(region, [_line(mahogany)]),
        headers=auth_headers(read_only),
    )
    assert response.status_code == 403, response.text
    assert cases_for(db_session, region) == []
    assert _line_count(db_session) == 0


def test_role_without_operational_role_is_forbidden(client, db_session: Session) -> None:
    region, _mahogany, _cedar, _user = _context(db_session)
    viewer = make_user(db_session, roles=[], region_ids=[region.id])
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json={"region_id": str(region.id), "reason": REASON},
        headers=auth_headers(viewer),
    )
    assert response.status_code == 403, response.text


def test_lines_are_never_created_for_a_rejected_payload(client, db_session: Session) -> None:
    """One invalid line rejects the whole create (atomic, no partial lines)."""

    region, mahogany, _cedar, user = _context(db_session)
    absent = make_species(db_session, "Dalbergia nigra")
    db_session.commit()

    response = client.post(
        f"{API}/cases",
        json=_payload(
            region,
            [
                _line(mahogany, expected=10),
                _line(absent, expected=5),
            ],
        ),
        headers=auth_headers(user),
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "SPECIES_NOT_PRESENT_IN_REGION"
    assert _line_count(db_session) == 0


def test_a_cross_mode_line_is_never_projected(db_session: Session) -> None:
    """C-04: a REPLAY line is invisible to a LIVE case read."""

    from datetime import UTC, datetime

    region, mahogany, _cedar, _user = _context(db_session)
    live_case = make_case(
        db_session,
        region=region,
        dedup_key=f"dedup-{uuid.uuid4().hex}",
        case_key=f"CASE-{uuid.uuid4().hex[:8]}",
    )
    make_case_line(
        db_session,
        live_case,
        species=mahogany,
        expected_volume_m3=100,
    )

    replay_region = make_region(db_session, "SAM-AMZ", mode=Mode.REPLAY)
    replay_case = make_case(
        db_session,
        region=replay_region,
        dedup_key=f"dedup-{uuid.uuid4().hex}",
        case_key=f"CASE-{uuid.uuid4().hex[:8]}",
        status=OpportunityStatus.CLOSED,
    )
    replay_case.closed_at = datetime(2027, 3, 15, 12, 0, tzinfo=UTC)
    replay_case.acquired_volume_m3 = 500
    make_case_line(
        db_session,
        replay_case,
        species=mahogany,
        expected_volume_m3=300,
        acquired_volume_m3=500,
    )
    db_session.commit()

    reads = case_line_reads(db_session, [live_case])
    assert len(reads[live_case.id].lines) == 1
    assert reads[live_case.id].lines[0].expected_volume_m3 == 100.0
