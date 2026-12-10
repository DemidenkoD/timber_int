"""AC-26 — Five-state case lifecycle, confirmation and close (D-91/D-97/D-98).

The acceptance criterion in ``specs/10``, test by test:

* the only status vocabulary is ``OPEN``, ``IN_PROGRESS``, ``IN_TRANSPORT``,
  ``CLOSED`` and ``FAILED``;
* ``OPEN → IN_PROGRESS`` needs an owner with region access and a logged
  contractor contact;
* ``IN_PROGRESS → IN_TRANSPORT`` needs a Manager who is not the owner, a
  reason, the D-98 ``confirmation_reference``/``confirmed_at`` and a passing
  C-05 review with every core item ``VALID`` (a missing item is ``409``);
* ``IN_PROGRESS → FAILED`` needs a reason, carries no acquired volume and is
  allowed for a Specialist or a Manager;
* ``IN_TRANSPORT → CLOSED`` needs acquired volume and effort, with Σ line
  acquired volumes equal to the case total when lines exist;
* ``FAILED``/``CLOSED`` are terminal and reject transitions, awards and line
  edits; the derived outcome is read-only; a stale version is ``409``;
* evidence submission closes at ``IN_TRANSPORT``;
* the export row, total and lead time keep their frozen shape.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from acceptance_support import (
    API,
    auth_headers,
    cover_contractor,
    make_case,
    make_communication,
    make_contractor,
    make_distribution,
    make_line,
    make_region,
    make_review,
    make_species,
    make_user,
    reload_case,
    transition,
)
from sqlalchemy.orm import Session

from app.correlation.species_lines import SPECIES_LINE_TOTAL_MISMATCH, SPECIES_NOT_PRESENT_IN_REGION
from app.export.schemas import CASE_METRIC_COLUMNS
from app.models.enums import OpportunityStatus, PresenceStatus

REASON = "Operator observed a lawful multi-species salvage lead"
CONFIRMED_AT = datetime(2026, 5, 20, tzinfo=UTC).date()


def _payload(region, lines, **extra) -> dict:
    payload = {
        "region_id": str(region.id),
        "reason": REASON,
        "species_lines": lines,
    }
    payload.update(extra)
    return payload


def _line(species, *, expected=None) -> dict:
    line: dict = {"species_id": str(species.id)}
    if expected is not None:
        line["expected_volume_m3"] = expected
    return line


def _create(client, user, region, lines, **extra):
    return client.post(
        f"{API}/cases",
        json=_payload(region, lines, **extra),
        headers=auth_headers(user),
    )


def _scene(session: Session):
    region = make_region(session, "SAM-AC26")
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=[region.id])
    admin = make_user(session, roles=["admin"], region_ids=["*"])
    outsider = make_user(session, roles=["specialist"], region_ids=[])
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
    return region, specialist, manager, admin, outsider, species


def _log_contractor_contact(session: Session, case, user, region):
    """One contractor contact row: the ``OPEN → IN_PROGRESS`` evidence."""

    contractor = make_contractor(session, f"Fictional Contacted Co {uuid.uuid4().hex[:6]}")
    cover_contractor(session, contractor, region)
    make_communication(
        session,
        case,
        created_by=user,
        contractor_id=contractor.id,
        summary="Fictional reconnaissance call with the contractor",
    )
    session.commit()
    return contractor


def _open_case(session: Session, region, specialist, species, *, expected=40):
    """A case at ``OPEN`` with one species line, ready for the first edge."""

    case = make_case(session, region=region, status=OpportunityStatus.OPEN)
    make_line(session, case, species=species, expected_volume_m3=expected)
    session.commit()
    return case


def _transport_ready(session: Session, region, specialist, manager, species, *, expected=40):
    """A case at ``IN_PROGRESS`` with owner, contact and a passing review.

    Inserted directly (the ``OPEN → IN_PROGRESS`` edge is proven by its own
    test) so each transport/close test starts from a lawful pre-state.
    """

    case = _open_case(session, region, specialist, species, expected=expected)
    case.status = OpportunityStatus.IN_PROGRESS
    case.owner_id = specialist.id
    _log_contractor_contact(session, case, specialist, region)
    make_review(session, case, reviewer=specialist)
    session.commit()
    return case


# ---------------------------------------------------------------------------
# The five-state vocabulary and the happy path
# ---------------------------------------------------------------------------


def test_five_states_are_the_only_vocabulary(client, db_session: Session) -> None:
    region, specialist, _manager, _admin, _outsider, species = _scene(db_session)

    created = _create(client, specialist, region, [_line(species[0], expected=40)])
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "OPEN", "OPEN is the only initial state (D-91)"
    assert body["outcome"] == "ONGOING"

    # Every legacy v0.2 status name is rejected by the schema, not coerced.
    case = reload_case(db_session, uuid.UUID(body["id"]))
    for legacy in ("DETECTED", "UNDER_REVIEW", "APPROVED", "DISMISSED", "UNAVAILABLE"):
        refused = transition(client, case, specialist, legacy, reason=REASON)
        assert refused.status_code == 422, f"{legacy} is not a status anymore"


def test_full_lifecycle_moves_open_to_closed(client, db_session: Session) -> None:
    region, specialist, manager, _admin, _outsider, species = _scene(db_session)
    case = _open_case(db_session, region, specialist, species[0])

    # OPEN -> IN_PROGRESS: owner with region access + one logged contact.
    # The contact is evidence the gate reads, so it must already exist.
    _log_contractor_contact(db_session, case, specialist, region)
    started = transition(
        client,
        case,
        specialist,
        OpportunityStatus.IN_PROGRESS,
        owner_id=str(specialist.id),
        reason=REASON,
    )
    assert started.status_code == 200, started.text
    assert started.json()["status"] == "IN_PROGRESS"
    assert started.json()["owner_id"] == str(specialist.id)
    case = reload_case(db_session, case.id)
    make_review(db_session, case, reviewer=specialist)
    db_session.commit()

    # IN_PROGRESS -> IN_TRANSPORT: manager, not the owner, with D-98 fields.
    confirmed = transition(
        client,
        case,
        manager,
        OpportunityStatus.IN_TRANSPORT,
        reason="Acquisition confirmed against the recorded PO",
        confirmation_reference="PO-FICTIONAL-2026-05",
        confirmed_at=CONFIRMED_AT.isoformat(),
    )
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["status"] == "IN_TRANSPORT"
    assert body["outcome"] == "ONGOING"

    # D-98: the confirmation is persisted and readable on the case detail —
    # both fields present and exactly what was sent, never invented.
    detail = client.get(f"{API}/cases/{case.id}", headers=auth_headers(manager))
    assert detail.status_code == 200, detail.text
    stored = detail.json()
    assert "confirmation_reference" in stored and "confirmed_at" in stored
    assert stored["confirmation_reference"] == "PO-FICTIONAL-2026-05"
    assert stored["confirmed_at"] == CONFIRMED_AT.isoformat()
    assert stored["status"] == "IN_TRANSPORT"

    # IN_TRANSPORT -> CLOSED: volume, effort and Σ lines == case total.
    case = reload_case(db_session, case.id)
    line_id = body["species_lines"][0]["id"]
    closed = transition(
        client,
        case,
        manager,
        OpportunityStatus.CLOSED,
        reason="Salvage completed and volumes acquired",
        acquired_volume_m3=40,
        effort_hours=6,
        species_lines=[{"id": line_id, "acquired_volume_m3": 40}],
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "CLOSED"
    assert closed.json()["outcome"] == "SUCCESS"
    assert closed.json()["acquired_volume_m3"] == 40.0
    assert closed.json()["effort_hours"] == 6.0
    assert closed.json()["species_lines"][0]["acquired_volume_m3"] == 40.0


# ---------------------------------------------------------------------------
# Guards on the edges
# ---------------------------------------------------------------------------


def test_owner_and_contact_are_required_for_in_progress(client, db_session: Session) -> None:
    region, specialist, _manager, _admin, _outsider, species = _scene(db_session)
    case = _open_case(db_session, region, specialist, species[0])

    # No owner named and no contact logged: refused, nothing written.
    missing = transition(client, case, specialist, OpportunityStatus.IN_PROGRESS, reason=REASON)
    assert missing.status_code in {409, 422}, missing.text
    assert reload_case(db_session, case.id).status is OpportunityStatus.OPEN

    # A caller outside the region scope cannot take the case.
    outsider = transition(
        client,
        case,
        _outsider,
        OpportunityStatus.IN_PROGRESS,
        owner_id=str(specialist.id),
        reason=REASON,
    )
    assert outsider.status_code in {403, 404}, outsider.text


def test_transport_edge_needs_a_manager_a_confirmation_and_a_passing_review(
    client, db_session: Session
) -> None:
    region, specialist, manager, _admin, _outsider, species = _scene(db_session)
    case = _transport_ready(db_session, region, specialist, manager, species[0])

    # A Specialist may not confirm transport.
    specialist_edge = transition(
        client,
        case,
        specialist,
        OpportunityStatus.IN_TRANSPORT,
        reason="Acquisition confirmed",
        confirmation_reference="PO-FICTIONAL-1",
        confirmed_at=CONFIRMED_AT.isoformat(),
    )
    assert specialist_edge.status_code == 403, specialist_edge.text

    # The case owner (a manager here) may not approve their own transport.
    owner_manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    case.owner_id = owner_manager.id
    db_session.commit()
    owner_edge = transition(
        client,
        case,
        owner_manager,
        OpportunityStatus.IN_TRANSPORT,
        reason="Acquisition confirmed",
        confirmation_reference="PO-FICTIONAL-1",
        confirmed_at=CONFIRMED_AT.isoformat(),
    )
    assert owner_edge.status_code == 403, owner_edge.text
    case.owner_id = specialist.id
    db_session.commit()

    # The confirmation pair is mandatory on this edge only.
    missing_confirmation = transition(
        client,
        case,
        manager,
        OpportunityStatus.IN_TRANSPORT,
        reason="Acquisition confirmed",
    )
    assert missing_confirmation.status_code == 422, missing_confirmation.text

    # A blocked review group stops the edge with the C-05 code.
    case_id = case.id
    db_session.execute(
        __import__("sqlalchemy").text(
            "UPDATE compliance_reviews SET decision = 'BLOCKED' WHERE opportunity_id = :case_id"
        ),
        {"case_id": case_id},
    )
    db_session.commit()
    blocked = transition(
        client,
        case,
        manager,
        OpportunityStatus.IN_TRANSPORT,
        reason="Acquisition confirmed",
        confirmation_reference="PO-FICTIONAL-1",
        confirmed_at=CONFIRMED_AT.isoformat(),
    )
    assert blocked.status_code == 409, blocked.text
    assert reload_case(db_session, case.id).status is OpportunityStatus.IN_PROGRESS


def test_failed_is_a_reason_only_terminal_state(client, db_session: Session) -> None:
    region, specialist, manager, _admin, _outsider, species = _scene(db_session)
    case = _transport_ready(db_session, region, specialist, manager, species[0])

    # A Specialist may record a failed acquisition (D-97).
    failed = transition(
        client,
        case,
        specialist,
        OpportunityStatus.FAILED,
        reason="Contractor withdrew before transport",
    )
    assert failed.status_code == 200, failed.text
    body = failed.json()
    assert body["status"] == "FAILED"
    assert body["outcome"] == "FAILED"
    assert body["acquired_volume_m3"] is None, "FAILED carries no acquired volume"

    # FAILED is terminal: no transition, no award, no line edit.
    again = transition(
        client,
        case,
        manager,
        OpportunityStatus.CLOSED,
        reason="Retry the close",
        version=body["version"],
    )
    assert again.status_code == 409, again.text
    assert again.json()["code"] == "TERMINAL_CASE"

    award = client.put(
        f"{API}/cases/{case.id}/awarded-contractor",
        json={"contractor_id": None, "version": body["version"]},
        headers=auth_headers(manager),
    )
    assert award.status_code == 409, "a terminal case rejects the award"

    lines = client.put(
        f"{API}/cases/{case.id}/species-lines",
        json={"version": body["version"], "lines": [_line(species[1], expected=5)]},
        headers=auth_headers(manager),
    )
    assert lines.status_code == 409, "a terminal case rejects a line edit"


# ---------------------------------------------------------------------------
# Close invariant, stale version, derived outcome, evidence
# ---------------------------------------------------------------------------


def _transport_case_with_lines(session: Session, region, specialist, manager, species):
    case = make_case(
        session,
        region=region,
        status=OpportunityStatus.IN_TRANSPORT,
        owner_id=specialist.id,
        confirmation_reference="PO-FICTIONAL-2",
        confirmed_at=CONFIRMED_AT,
    )
    first = make_line(session, case, species=species[0], expected_volume_m3=250)
    second = make_line(session, case, species=species[1], expected_volume_m3=350)
    session.commit()
    return case, first, second


def test_close_requires_line_sum_to_equal_case_total(client, db_session: Session) -> None:
    region, specialist, manager, _admin, _outsider, species = _scene(db_session)
    case, first, second = _transport_case_with_lines(
        db_session, region, specialist, manager, species
    )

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
    stored = reload_case(db_session, case.id)
    assert stored.status is OpportunityStatus.IN_TRANSPORT
    assert stored.acquired_volume_m3 is None, "the rejected close writes nothing"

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
    assert corrected.json()["outcome"] == "SUCCESS"

    # Evidence submission closes at IN_TRANSPORT and beyond.
    evidence = client.post(
        f"{API}/cases/{case.id}/compliance",
        json={
            "checklist_version": "v1",
            "version": corrected.json()["version"],
            "items": [{"item": "OWNERSHIP", "status": "VALID"}],
        },
        headers=auth_headers(manager),
    )
    assert evidence.status_code == 409, evidence.text
    assert evidence.json()["code"] == "COMPLIANCE_CLOSED"


def test_stale_version_and_derived_outcome(client, db_session: Session) -> None:
    region, specialist, manager, _admin, _outsider, species = _scene(db_session)
    case = _transport_ready(db_session, region, specialist, manager, species[0])

    stale = transition(
        client,
        case,
        manager,
        OpportunityStatus.IN_TRANSPORT,
        version=999,
        reason="Acquisition confirmed",
        confirmation_reference="PO-FICTIONAL-1",
        confirmed_at=CONFIRMED_AT.isoformat(),
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["code"] == "STALE_VERSION"

    # The outcome is derived, never an input.
    tampered = client.post(
        f"{API}/cases/{case.id}/transition",
        json={
            "to": "FAILED",
            "version": case.version,
            "reason": "Lead did not survive verification",
            "outcome": "SUCCESS",
        },
        headers=auth_headers(manager),
    )
    assert tampered.status_code == 422, "outcome is a derived label, not an input"

    # CLOSED through the API requires a positive volume: a zero close is 422.
    empty = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.IN_TRANSPORT,
        owner_id=specialist.id,
        confirmation_reference="PO-FICTIONAL-3",
        confirmed_at=CONFIRMED_AT,
    )
    db_session.commit()
    zero_close = transition(
        client,
        empty,
        manager,
        OpportunityStatus.CLOSED,
        reason="Nothing was acquired",
        acquired_volume_m3=0,
        effort_hours=1,
    )
    assert zero_close.status_code == 422, zero_close.text
    assert reload_case(db_session, empty.id).status is OpportunityStatus.IN_TRANSPORT

    # D-99: a legacy CLOSED row with a null volume stays CLOSED and derives
    # FAILED; the stored status is never rewritten.
    legacy = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=None,
        closed_at=datetime(2026, 4, 1, 9, 0, tzinfo=UTC),
    )
    db_session.commit()
    legacy_detail = client.get(f"{API}/cases/{legacy.id}", headers=auth_headers(manager))
    assert legacy_detail.status_code == 200, legacy_detail.text
    assert legacy_detail.json()["status"] == "CLOSED"
    assert legacy_detail.json()["outcome"] == "FAILED"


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

    missing = _create(client, specialist, region, [_line(absent, expected=5)])
    assert missing.status_code == 422, missing.text
    assert missing.json()["code"] == SPECIES_NOT_PRESENT_IN_REGION


# ---------------------------------------------------------------------------
# Export shape is unchanged
# ---------------------------------------------------------------------------


def test_export_keeps_one_row_per_case_and_the_case_total(client, db_session: Session) -> None:
    region, specialist, manager, admin, _outsider, species = _scene(db_session)
    case, first, second = _transport_case_with_lines(
        db_session, region, specialist, manager, species
    )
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
    assert multi["lead_time_basis"] in {"TRIGGER_ALERT_FETCHED_AT", "NO_TRIGGER_ALERT"}
    assert body["aggregate"]["acquired_volume_m3_total"] == 625.0
