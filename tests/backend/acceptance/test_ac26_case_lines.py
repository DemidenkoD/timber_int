"""AC-26 — Multi-species case, derived outcome and close (D-63/D-64).

The acceptance criterion in ``specs/10``, test by test:

* create with one line and with three lines;
* over-ordering is a non-blocking warning on create and on edit, never a 4xx;
* a stale case ``version`` is ``409``;
* close requires ``Σ acquired line volumes == case total`` when lines exist
  (a mismatch is ``422 SPECIES_LINE_TOTAL_MISMATCH`` and writes nothing);
* the outcome is derived by the server as ``ONGOING``/``SUCCESS``/``FAILED``
  and can never be supplied by the client;
* the compliance hard gate still blocks approval;
* no line can be added after the case is terminal;
* D-71: a line may cite an ``UNCERTAIN``/``UNKNOWN`` presence row, and only a
  missing presence row is ``422 SPECIES_NOT_PRESENT_IN_REGION``;
* the export row, total and lead time keep their frozen shape (one row per
  case, case-level volume authoritative).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from acceptance_support import (
    API,
    auth_headers,
    make_case,
    make_demand,
    make_distribution,
    make_line,
    make_region,
    make_species,
    make_user,
    reload_case,
    transition,
)
from sqlalchemy.orm import Session

from app.correlation.species_lines import (
    OVER_TARGET,
    SPECIES_LINE_TOTAL_MISMATCH,
    SPECIES_NOT_PRESENT_IN_REGION,
)
from app.export.schemas import CASE_METRIC_COLUMNS
from app.models.enums import OpportunityStatus, PresenceStatus

REASON = "Operator observed a lawful multi-species salvage lead"


def _payload(region, lines, **extra) -> dict:
    payload = {
        "region_id": str(region.id),
        "reason": REASON,
        "species_lines": lines,
    }
    payload.update(extra)
    return payload


def _line(species, *, demand=None, expected=None) -> dict:
    line: dict = {"species_id": str(species.id)}
    if demand is not None:
        line["demand_id"] = str(demand.id)
    if expected is not None:
        line["expected_volume_m3"] = expected
    return line


def _scene(session: Session):
    region = make_region(session, "SAM-AC26")
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    admin = make_user(session, roles=["admin"], region_ids=["*"])
    species = [
        make_species(session, name)
        for name in (
            "Swietenia macrophylla",
            "Cedrela odorata",
            "Hymenaea courbaril",
        )
    ]
    for item in species:
        make_distribution(session, item, region)
    session.commit()
    return region, specialist, manager, admin, species


def _create(client, user, region, lines, **extra):
    return client.post(
        f"{API}/cases",
        json=_payload(region, lines, **extra),
        headers=auth_headers(user),
    )


# ---------------------------------------------------------------------------
# Create and edit
# ---------------------------------------------------------------------------


def test_create_with_one_line(client, db_session: Session) -> None:
    region, specialist, _manager, _admin, species = _scene(db_session)

    response = _create(client, specialist, region, [_line(species[0], expected=40)])
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "DETECTED"
    assert body["outcome"] == "ONGOING"
    assert len(body["species_lines"]) == 1
    assert body["species_lines"][0]["species"]["scientific_name"] == species[0].scientific_name


def test_create_with_three_lines(client, db_session: Session) -> None:
    region, specialist, _manager, _admin, species = _scene(db_session)
    lines = [
        _line(species[0], expected=40),
        _line(species[1], expected=30),
        _line(species[2], expected=20),
    ]

    response = _create(client, specialist, region, lines)
    assert response.status_code == 201, response.text
    body = response.json()
    assert len(body["species_lines"]) == 3
    assert {line["species"]["scientific_name"] for line in body["species_lines"]} == {
        item.scientific_name for item in species
    }
    assert body["over_target"] is False
    assert body["warnings"] == []


def test_over_order_is_flagged_non_blocking(client, db_session: Session) -> None:
    region, specialist, _manager, _admin, species = _scene(db_session)
    order = make_demand(db_session, species=species[0], region=region, quantity=100, unit="m³")
    db_session.commit()

    created = _create(client, specialist, region, [_line(species[0], demand=order, expected=150)])
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["over_target"] is True
    assert any(warning["code"] == OVER_TARGET for warning in body["warnings"])
    assert body["species_lines"][0]["over_target"] is True

    # The same rule applies to an edit: a warning, never a rejection.
    replaced = client.put(
        f"{API}/cases/{body['id']}/species-lines",
        json={
            "version": body["version"],
            "lines": [_line(species[0], demand=order, expected=200)],
        },
        headers=auth_headers(specialist),
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["over_target"] is True
    assert any(warning["code"] == OVER_TARGET for warning in replaced.json()["warnings"])

    # Filling the target exactly is not an over-order (no false positive).
    exact = client.put(
        f"{API}/cases/{body['id']}/species-lines",
        json={
            "version": replaced.json()["version"],
            "lines": [_line(species[0], demand=order, expected=100)],
        },
        headers=auth_headers(specialist),
    )
    assert exact.status_code == 200, exact.text
    assert exact.json()["over_target"] is False
    assert exact.json()["warnings"] == []


def test_stale_version_is_409(client, db_session: Session) -> None:
    region, specialist, _manager, _admin, species = _scene(db_session)
    created = _create(client, specialist, region, [_line(species[0], expected=10)])
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    stale = client.put(
        f"{API}/cases/{case_id}/species-lines",
        json={"version": 999, "lines": [_line(species[1], expected=10)]},
        headers=auth_headers(specialist),
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["code"] == "STALE_VERSION"


# ---------------------------------------------------------------------------
# Close invariant
# ---------------------------------------------------------------------------


def _approved_case_with_lines(session: Session, region, manager, species):
    case = make_case(session, region=region, status=OpportunityStatus.APPROVED)
    first = make_line(session, case, species=species[0], expected_volume_m3=250)
    second = make_line(session, case, species=species[1], expected_volume_m3=350)
    session.commit()
    return case, first, second


def test_close_requires_line_sum_to_equal_case_total(client, db_session: Session) -> None:
    region, _specialist, manager, _admin, species = _scene(db_session)
    case, first, second = _approved_case_with_lines(db_session, region, manager, species)

    mismatch = transition(
        client,
        case,
        manager,
        OpportunityStatus.CLOSED,
        reason="Salvage completed",
        acquired_volume_m3=600,
        effort_hours=12,
        species_lines=[
            {"id": str(first.id), "acquired_volume_m3": 250},
            {"id": str(second.id), "acquired_volume_m3": 200},
        ],
    )
    assert mismatch.status_code == 422, mismatch.text
    assert mismatch.json()["code"] == SPECIES_LINE_TOTAL_MISMATCH
    # Nothing is written by the rejected close.
    stored = reload_case(db_session, case.id)
    assert stored.status == OpportunityStatus.APPROVED
    assert stored.acquired_volume_m3 is None

    # A one-off retry with the correct sum succeeds.
    corrected = transition(
        client,
        stored,
        manager,
        OpportunityStatus.CLOSED,
        reason="Salvage completed",
        acquired_volume_m3=600,
        effort_hours=12,
        species_lines=[
            {"id": str(first.id), "acquired_volume_m3": 250},
            {"id": str(second.id), "acquired_volume_m3": 350},
        ],
    )
    assert corrected.status_code == 200, corrected.text
    body = corrected.json()
    assert body["status"] == "CLOSED"
    assert body["outcome"] == "SUCCESS"
    assert body["acquired_volume_m3"] == 600.0
    assert {line["acquired_volume_m3"] for line in body["species_lines"]} == {
        250.0,
        350.0,
    }


def test_close_uses_the_case_level_total_as_authority(client, db_session: Session) -> None:
    region, _specialist, manager, _admin, species = _scene(db_session)
    case, _first, _second = _approved_case_with_lines(db_session, region, manager, species)

    incomplete = transition(
        client,
        case,
        manager,
        OpportunityStatus.CLOSED,
        reason="Salvage completed",
        acquired_volume_m3=600,
        effort_hours=12,
    )
    assert incomplete.status_code == 422, incomplete.text
    assert incomplete.json()["code"] == SPECIES_LINE_TOTAL_MISMATCH


def test_case_without_lines_closes_without_the_line_invariant(client, db_session: Session) -> None:
    region, _specialist, manager, _admin, _species = _scene(db_session)
    case = make_case(db_session, region=region, status=OpportunityStatus.APPROVED)
    db_session.commit()

    closed = transition(
        client,
        case,
        manager,
        OpportunityStatus.CLOSED,
        reason="Salvage completed",
        acquired_volume_m3=50,
        effort_hours=2,
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "CLOSED"
    assert closed.json()["acquired_volume_m3"] == 50.0


# ---------------------------------------------------------------------------
# Derived outcome
# ---------------------------------------------------------------------------


def test_outcome_is_derived_by_the_server(client, db_session: Session) -> None:
    region, specialist, manager, _admin, species = _scene(db_session)

    created = _create(client, specialist, region, [_line(species[0], expected=40)])
    assert created.status_code == 201, created.text
    assert created.json()["outcome"] == "ONGOING"
    case = reload_case(db_session, uuid.UUID(created.json()["id"]))

    dismissed = transition(
        client,
        case,
        manager,
        OpportunityStatus.DISMISSED,
        reason="Lead did not survive verification",
    )
    assert dismissed.status_code == 200, dismissed.text
    assert dismissed.json()["outcome"] == "FAILED"

    # CLOSED with 0 acquired volume is FAILED, never SUCCESS.
    zero_case = make_case(db_session, region=region, status=OpportunityStatus.APPROVED)
    db_session.commit()
    zero_closed = transition(
        client,
        zero_case,
        manager,
        OpportunityStatus.CLOSED,
        reason="No volume was acquired",
        acquired_volume_m3=0,
        effort_hours=1,
    )
    assert zero_closed.status_code == 200, zero_closed.text
    assert zero_closed.json()["status"] == "CLOSED"
    assert zero_closed.json()["outcome"] == "FAILED"


def test_outcome_cannot_be_supplied_by_the_client(client, db_session: Session) -> None:
    region, specialist, manager, _admin, species = _scene(db_session)

    created = _create(
        client,
        specialist,
        region,
        [_line(species[0], expected=40)],
        outcome="SUCCESS",
    )
    assert created.status_code == 422, "outcome is a derived label, not an input"

    ok = _create(client, specialist, region, [_line(species[0], expected=40)])
    assert ok.status_code == 201, ok.text
    case = reload_case(db_session, uuid.UUID(ok.json()["id"]))
    tampered = client.post(
        f"{API}/cases/{case.id}/transition",
        json={
            "to": "DISMISSED",
            "version": case.version,
            "reason": "Lead did not survive verification",
            "outcome": "SUCCESS",
        },
        headers=auth_headers(manager),
    )
    assert tampered.status_code == 422


# ---------------------------------------------------------------------------
# Compliance gate and terminal guard
# ---------------------------------------------------------------------------


def test_compliance_gate_still_blocks_approval(client, db_session: Session) -> None:
    region, _specialist, manager, _admin, _species = _scene(db_session)
    case = make_case(db_session, region=region, status=OpportunityStatus.COMPLIANCE_REVIEW)
    db_session.commit()

    response = transition(
        client,
        case,
        manager,
        OpportunityStatus.APPROVED,
        reason="Evidence reviewed and accepted",
    )
    assert response.status_code == 409, response.text
    assert reload_case(db_session, case.id).status is OpportunityStatus.COMPLIANCE_REVIEW


def test_no_line_can_be_added_after_the_case_is_terminal(client, db_session: Session) -> None:
    region, specialist, manager, _admin, species = _scene(db_session)
    case, first, second = _approved_case_with_lines(db_session, region, manager, species)

    closed = transition(
        client,
        case,
        manager,
        OpportunityStatus.CLOSED,
        reason="Salvage completed",
        acquired_volume_m3=600,
        effort_hours=12,
        species_lines=[
            {"id": str(first.id), "acquired_volume_m3": 250},
            {"id": str(second.id), "acquired_volume_m3": 350},
        ],
    )
    assert closed.status_code == 200, closed.text

    rejected = client.put(
        f"{API}/cases/{case.id}/species-lines",
        json={
            "version": closed.json()["version"],
            "lines": [_line(species[2], expected=10)],
        },
        headers=auth_headers(specialist),
    )
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["code"] == "CASE_TERMINAL"


# ---------------------------------------------------------------------------
# D-71: unknown presence is not absent
# ---------------------------------------------------------------------------


def test_uncertain_presence_line_is_accepted(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AC26-B")
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    uncertain = make_species(db_session, "Uncertainus specimen")
    unknown = make_species(db_session, "Unknownus specimen")
    absent = make_species(db_session, "Absentus specimen")
    make_distribution(db_session, uncertain, region, presence=PresenceStatus.UNCERTAIN)
    make_distribution(db_session, unknown, region, presence=PresenceStatus.UNKNOWN)
    db_session.commit()

    for item in (uncertain, unknown):
        response = _create(client, specialist, region, [_line(item, expected=5)])
        assert response.status_code == 201, (
            f"{item.scientific_name}: unknown presence is not absent (D-71)"
        )
        assert response.json()["species_lines"][0]["species"]["id"] == str(item.id)

    missing = _create(client, specialist, region, [_line(absent, expected=5)])
    assert missing.status_code == 422, missing.text
    assert missing.json()["code"] == SPECIES_NOT_PRESENT_IN_REGION


# ---------------------------------------------------------------------------
# Export shape is unchanged
# ---------------------------------------------------------------------------


def test_export_keeps_one_row_per_case_and_the_case_total(client, db_session: Session) -> None:
    region, _specialist, manager, admin, species = _scene(db_session)
    case, first, second = _approved_case_with_lines(db_session, region, manager, species)
    closed = transition(
        client,
        case,
        manager,
        OpportunityStatus.CLOSED,
        reason="Salvage completed",
        acquired_volume_m3=600,
        effort_hours=12,
        species_lines=[
            {"id": str(first.id), "acquired_volume_m3": 250},
            {"id": str(second.id), "acquired_volume_m3": 350},
        ],
    )
    assert closed.status_code == 200, closed.text

    simple = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=25,
        effort_hours=3,
        closed_at=datetime(2026, 5, 20, 9, 0, tzinfo=UTC),
    )
    db_session.commit()

    response = client.get(
        f"{API}/export/cases",
        headers=auth_headers(admin),
        params={"region_id": str(region.id), "mode": "LIVE"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    rows = {row["case_id"]: row for row in body["items"]}

    assert str(case.id) in rows
    assert str(simple.id) in rows
    assert len(rows) == 2, "the export has one row per case, never one per line"
    multi = rows[str(case.id)]
    assert set(multi) == set(CASE_METRIC_COLUMNS), "the frozen export shape is unchanged"
    assert multi["acquired_volume_m3"] == 600.0, "the case-level total is authoritative"
    assert multi["closed_at"] is not None
    assert multi["lead_time_basis"] in {
        "TRIGGER_ALERT_FETCHED_AT",
        "NO_TRIGGER_ALERT",
    }
    assert body["aggregate"]["acquired_volume_m3_total"] == 625.0
