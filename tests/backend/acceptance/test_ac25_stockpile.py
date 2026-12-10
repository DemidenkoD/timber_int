"""AC-25 — Global stockpile quantities, roles and movements (D-89/D-90, BR-12).

The acceptance wording, test by test:

* one global row per ``(mode, species)``, and the four derived quantities are
  ``in_stock`` = acquired volume on ``CLOSED`` cases minus movements,
  ``on_the_road`` = expected volume on ``IN_TRANSPORT``, ``potential`` =
  expected volume on ``OPEN`` + ``IN_PROGRESS``, and ``to_acquire`` =
  ``desired - in_stock - on_the_road``;
* a negative ``to_acquire`` is a surplus and is never clamped, and
  ``potential`` is never subtracted from the gap;
* the region surface projects species + ``desired_m3`` only, is identical for
  every permitted region and is ``403`` outside the caller's scope;
* ``PATCH`` and movement writes are ``ADMIN``/``MANAGER`` only, so a
  ``SPECIALIST`` receives ``403``;
* a movement that would drive in stock below zero is ``409
  INSUFFICIENT_STOCK`` and writes nothing; a row is reversible exactly once;
* every desired edit and movement is audited with actor and before→after;
* the seed coverage report fails loudly when a floor is short.

Nothing here reads a value back through the derivation module: the expected
figures come from the spec, and every assertion is made on the public payload.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from acceptance_support import (
    API,
    audit_rows,
    auth_headers,
    make_case,
    make_line,
    make_region,
    make_species,
    make_stockpile,
    make_user,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.cases import AcquisitionOpportunity
from app.models.enums import Mode, OpportunityStatus
from app.models.stockpile import StockpileMovementKind
from app.seed.coverage import SeedCoverageError, collect_coverage, ensure_coverage


def _stockpiles(client, user, **params):
    response = client.get(
        f"{API}/stockpiles",
        headers=auth_headers(user),
        params={"mode": "LIVE", **params},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _rows(client, user, **params) -> dict[str, dict]:
    return {row["species"]["id"]: row for row in _stockpiles(client, user, **params)["items"]}


# ---------------------------------------------------------------------------
# Derivation: the four quantities, surplus, potential
# ---------------------------------------------------------------------------


def _quantity_scene(session: Session):
    """One species with every bucket populated from its own case state."""

    region = make_region(session, "SAM-AC25")
    admin = make_user(session, roles=["admin"], region_ids=["*"])
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    species = make_species(session, "Swietenia macrophylla")
    stockpile = make_stockpile(session, species, desired_m3=100)

    # CLOSED with an acquired species line: counts as in stock.
    closed = make_case(
        session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=40,
        effort_hours=4,
        closed_at=datetime(2026, 5, 10, 9, 0, tzinfo=UTC),
    )
    make_line(session, closed, species=species, acquired_volume_m3=40)
    # IN_TRANSPORT: only the expected volume is on the road.
    transport = make_case(
        session,
        region=region,
        status=OpportunityStatus.IN_TRANSPORT,
        confirmation_reference="PO-FICTIONAL-1",
        confirmed_at=datetime(2026, 5, 12, tzinfo=UTC).date(),
    )
    make_line(session, transport, species=species, expected_volume_m3=25)
    # OPEN + IN_PROGRESS: potential, never part of the gap.
    for status, expected in (
        (OpportunityStatus.OPEN, 20),
        (OpportunityStatus.IN_PROGRESS, 15),
    ):
        case = make_case(session, region=region, status=status)
        make_line(session, case, species=species, expected_volume_m3=expected)
    # FAILED carries no acquisition and no expectation.
    failed = make_case(session, region=region, status=OpportunityStatus.FAILED)
    make_line(session, failed, species=species, expected_volume_m3=999)

    session.commit()
    return region, admin, specialist, species, stockpile


def test_four_quantities_are_derived_and_surplus_is_never_clamped(
    client, db_session: Session
) -> None:
    _region, admin, _specialist, species, stockpile = _quantity_scene(db_session)

    row = _rows(client, admin)[str(species.id)]
    assert row["id"] == str(stockpile.id)
    assert row["mode"] == "LIVE"
    assert row["species"]["scientific_name"] == species.scientific_name

    assert row["desired_m3"] == 100.0
    assert row["in_stock_m3"] == 40.0, "in stock = CLOSED acquired volume (no movements yet)"
    assert row["on_the_road_m3"] == 25.0, "on the road = IN_TRANSPORT expected volume"
    assert row["potential_m3"] == 35.0, "potential = OPEN + IN_PROGRESS expected volume"
    assert row["to_acquire_m3"] == 35.0, "100 - 40 - 25; potential is never subtracted"

    # A target below stock and transport is a surplus: negative, never clamped.
    surplus = client.patch(
        f"{API}/stockpiles/{stockpile.id}",
        json={"desired_m3": 10},
        headers=auth_headers(admin),
    )
    assert surplus.status_code == 200, surplus.text
    body = surplus.json()
    assert body["desired_m3"] == 10.0
    assert body["to_acquire_m3"] == -55.0, "10 - 40 - 25 is a surplus, shown signed"
    assert body["potential_m3"] == 35.0

    # A movement reduces in stock and therefore raises the gap again.
    consumed = client.post(
        f"{API}/stockpiles/{stockpile.id}/movements",
        json={
            "quantity_m3": -15,
            "kind": "PRODUCTION_USE",
            "reason": "Fictional mill trial batch",
        },
        headers=auth_headers(admin),
    )
    assert consumed.status_code == 201, consumed.text
    after = _rows(client, admin)[str(species.id)]
    assert after["in_stock_m3"] == 25.0, "in stock = CLOSED acquired minus movements"
    assert after["to_acquire_m3"] == -40.0, "10 - 25 - 25"


def test_one_row_per_mode_and_species(client, db_session: Session) -> None:
    _region, admin, _specialist, species, stockpile = _quantity_scene(db_session)
    # A second stockpile row for the same (LIVE, species) must be refused by the
    # database key, not silently merged into the list.
    with pytest.raises(IntegrityError):
        db_session.add(type(stockpile)(id=uuid.uuid4(), mode=stockpile.mode, species_id=species.id))
        db_session.commit()
    db_session.rollback()

    live_rows = [row for row in _stockpiles(client, admin)["items"] if row["mode"] == "LIVE"]
    assert [row["species"]["id"] for row in live_rows].count(str(species.id)) == 1

    # The other namespace is a separate row set with its own totals.
    replay = _stockpiles(client, admin, mode="REPLAY")
    assert replay["mode"] == "REPLAY"
    assert all(row["mode"] == "REPLAY" for row in replay["items"])
    assert str(species.id) not in {row["species"]["id"] for row in replay["items"]}


# ---------------------------------------------------------------------------
# Region projection and scope
# ---------------------------------------------------------------------------


def test_region_projection_is_desired_only_and_scope_checked(client, db_session: Session) -> None:
    region, admin, specialist, species, _stockpile = _quantity_scene(db_session)
    other = make_region(db_session, "SAM-AC25-OTHER")
    db_session.commit()

    for user, region_id in ((specialist, region.id), (admin, region.id)):
        response = client.get(
            f"{API}/regions/{region_id}/stockpiles",
            headers=auth_headers(user),
            params={"mode": "LIVE"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["region"]["id"] == str(region_id)
        row = next(item for item in body["items"] if item["species"]["id"] == str(species.id))
        assert set(row) == {"species", "desired_m3"}, (
            "a region reader sees species + desired_m3 only, no derived quantity"
        )
        assert row["desired_m3"] == 100.0

    # Every permitted region projects the same global list (no regional stock).
    second = client.get(
        f"{API}/regions/{region.id}/stockpiles",
        headers=auth_headers(specialist),
        params={"mode": "LIVE"},
    ).json()
    assert second["items"] == body["items"]

    # A region outside the caller's scope is 403, before any row resolves.
    denied = client.get(
        f"{API}/regions/{other.id}/stockpiles",
        headers=auth_headers(specialist),
        params={"mode": "LIVE"},
    )
    assert denied.status_code == 403, denied.text


# ---------------------------------------------------------------------------
# Role gate on the writers
# ---------------------------------------------------------------------------


def test_specialist_cannot_edit_or_move_stock(client, db_session: Session) -> None:
    _region, _admin, specialist, _species, stockpile = _quantity_scene(db_session)

    patch = client.patch(
        f"{API}/stockpiles/{stockpile.id}",
        json={"desired_m3": 500},
        headers=auth_headers(specialist),
    )
    assert patch.status_code == 403, patch.text

    movement = client.post(
        f"{API}/stockpiles/{stockpile.id}/movements",
        json={"quantity_m3": -1, "kind": "PRODUCTION_USE", "reason": "Fictional consumption"},
        headers=auth_headers(specialist),
    )
    assert movement.status_code == 403, movement.text

    history = client.get(
        f"{API}/stockpiles/{stockpile.id}/movements",
        headers=auth_headers(specialist),
        params={"mode": "LIVE"},
    )
    assert history.status_code == 403, "movement history is ADMIN/MANAGER only"

    # Nothing was written by the refused calls.
    assert stockpile.desired_m3 == 100
    assert _stockpiles(client, specialist)["totals"]["species_count"] >= 1


# ---------------------------------------------------------------------------
# Floor, reversal, append-only
# ---------------------------------------------------------------------------


def test_insufficient_stock_floor_and_single_reversal(client, db_session: Session) -> None:
    _region, admin, _specialist, species, stockpile = _quantity_scene(db_session)

    # in stock is 40; consuming 40.001 would cross zero.
    over = client.post(
        f"{API}/stockpiles/{stockpile.id}/movements",
        json={"quantity_m3": -40.001, "kind": "PRODUCTION_USE", "reason": "Fictional overdraw"},
        headers=auth_headers(admin),
    )
    assert over.status_code == 409, over.text
    assert over.json()["code"] == "INSUFFICIENT_STOCK"
    assert _rows(client, admin)[str(species.id)]["in_stock_m3"] == 40.0, (
        "the rejected write wrote nothing"
    )

    # Exactly zero succeeds and is the floor, never below it.
    exact = client.post(
        f"{API}/stockpiles/{stockpile.id}/movements",
        json={"quantity_m3": -40, "kind": "PRODUCTION_USE", "reason": "Fictional exact draw"},
        headers=auth_headers(admin),
    )
    assert exact.status_code == 201, exact.text
    assert _rows(client, admin)[str(species.id)]["in_stock_m3"] == 0.0

    # One exact-opposite correction restores the stock...
    correction = client.post(
        f"{API}/stockpiles/{stockpile.id}/movements",
        json={
            "quantity_m3": 40,
            "kind": "CORRECTION",
            "reason": "Fictional mis-keyed draw, reversed",
            "reversal_of_id": exact.json()["id"],
        },
        headers=auth_headers(admin),
    )
    assert correction.status_code == 201, correction.text
    assert _rows(client, admin)[str(species.id)]["in_stock_m3"] == 40.0

    # ...and a second correction of the same movement is refused.
    again = client.post(
        f"{API}/stockpiles/{stockpile.id}/movements",
        json={
            "quantity_m3": 40,
            "kind": "CORRECTION",
            "reason": "Fictional duplicate reversal",
            "reversal_of_id": exact.json()["id"],
        },
        headers=auth_headers(admin),
    )
    assert again.status_code == 409, again.text
    assert again.json()["code"] == "MOVEMENT_ALREADY_REVERSED"

    # A correction can never itself be corrected (the sign rule still applies:
    # a CORRECTION must be positive).
    chain = client.post(
        f"{API}/stockpiles/{stockpile.id}/movements",
        json={
            "quantity_m3": 40,
            "kind": "CORRECTION",
            "reason": "Fictional correction of a correction",
            "reversal_of_id": correction.json()["id"],
        },
        headers=auth_headers(admin),
    )
    assert chain.status_code == 409, chain.text
    assert chain.json()["code"] == "CORRECTION_OF_CORRECTION"

    # The history is append-only and newest first.
    history = client.get(
        f"{API}/stockpiles/{stockpile.id}/movements",
        headers=auth_headers(admin),
        params={"mode": "LIVE"},
    )
    assert history.status_code == 200, history.text
    assert history.json()["count"] == 2
    newest, oldest = history.json()["items"]
    assert newest["kind"] == "CORRECTION"
    assert newest["reversal_of_id"] == oldest["id"]
    assert oldest["quantity_m3"] == -40.0

    # No edit or delete route exists for a movement.
    for method in ("put", "patch", "delete"):
        response = getattr(client, method)(
            f"{API}/stockpiles/{stockpile.id}/movements/{oldest['id']}",
            headers=auth_headers(admin),
        )
        assert response.status_code in {404, 405}, response.text


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


def test_desired_edit_and_movements_are_audited_with_before_after(
    client, db_session: Session
) -> None:
    _region, admin, _specialist, _species, stockpile = _quantity_scene(db_session)

    edited = client.patch(
        f"{API}/stockpiles/{stockpile.id}",
        json={"desired_m3": 250},
        headers=auth_headers(admin),
    )
    assert edited.status_code == 200, edited.text

    movement = client.post(
        f"{API}/stockpiles/{stockpile.id}/movements",
        json={"quantity_m3": -5, "kind": "PRODUCTION_USE", "reason": "Fictional trial"},
        headers=auth_headers(admin),
    )
    assert movement.status_code == 201, movement.text

    rows = audit_rows(db_session, entity_type="stockpile", entity_id=stockpile.id)
    by_action = {row.action: row for row in rows}
    assert set(by_action) == {"stock.desired_updated", "stock.consumed"}

    desired_row = by_action["stock.desired_updated"]
    assert desired_row.actor_id == admin.id
    assert desired_row.before == {"desired_m3": 100.0}
    assert desired_row.after == {"desired_m3": 250.0}
    assert desired_row.mode.value == "LIVE"

    consumed_row = by_action["stock.consumed"]
    assert consumed_row.actor_id == admin.id
    assert consumed_row.before == {"in_stock_m3": 40.0}
    assert consumed_row.after["in_stock_m3"] == 35.0
    assert consumed_row.after["quantity_m3"] == -5.0
    assert consumed_row.after["kind"] == "PRODUCTION_USE"
    assert consumed_row.after["reason"] == "Fictional trial"


# ---------------------------------------------------------------------------
# Seed coverage (D-92): the report must fail loudly, never pass quietly
# ---------------------------------------------------------------------------


def test_seed_coverage_fails_loudly_when_a_floor_is_short(client, db_session: Session) -> None:
    # A LIVE region with no species, cases, stock or knowledge base misses the
    # floors; the report must say FAIL and the guard must raise.
    make_region(db_session, "SAM-AC25-SHORT")
    db_session.commit()

    report = collect_coverage(db_session)
    assert report.passed is False
    assert report.problems, "a short seed reports named problems, not an empty pass"
    with pytest.raises(SeedCoverageError):
        ensure_coverage(db_session)


def test_seed_has_the_d92_buckets_stock_rows_and_a_consumption(client, db_session: Session) -> None:
    """D-92/D-95: 8 LIVE cases in 2/2/2/2 buckets, one stock row per species.

    Read through the existing seed service (never a duplicated fixture) and
    then back through the public read surfaces, so the assertion is about the
    shipped demo data, not about a helper's return value.
    """

    from app.seed.demo import seed_demo

    seeded = seed_demo(db_session)
    db_session.commit()
    assert seeded.coverage.passed is True, "the shipped seed meets every floor"

    # The bucket facts are read from the rows the seed service wrote, in the
    # ``LIVE`` namespace only. (The overview projection of these rows is
    # asserted elsewhere; AC-25's claim here is the seeded coverage itself.)
    db_session.expire_all()
    cases = list(
        db_session.scalars(
            select(AcquisitionOpportunity).where(AcquisitionOpportunity.mode == Mode.LIVE)
        )
    )
    buckets = {
        status: [case for case in cases if case.status == status]
        for status in (
            OpportunityStatus.CLOSED,
            OpportunityStatus.IN_TRANSPORT,
            OpportunityStatus.IN_PROGRESS,
            OpportunityStatus.OPEN,
        )
    }
    assert {status.value: len(rows) for status, rows in buckets.items()} == {
        "CLOSED": 2,
        "IN_TRANSPORT": 2,
        "IN_PROGRESS": 2,
        "OPEN": 2,
    }, "D-92: 8 LIVE cases, two per bucket"
    assert len({case.region_id for case in cases}) >= 2, "spread across regions"

    # Read the stock back through the public read surface.
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()

    stock = client.get(
        f"{API}/stockpiles", headers=auth_headers(admin), params={"mode": "LIVE"}
    ).json()
    keys = [(row["mode"], row["species"]["id"]) for row in stock["items"]]
    assert len(keys) == len(set(keys)), "one global row per (mode, species)"
    assert stock["totals"]["species_count"] == stock["count"]
    assert any(row["desired_m3"] > 0 for row in stock["items"])

    # At least one seeded consumption movement is readable as append-only history.
    with_consumption = [
        row
        for row in stock["items"]
        if client.get(
            f"{API}/stockpiles/{row['id']}/movements",
            headers=auth_headers(admin),
            params={"mode": "LIVE"},
        ).json()["count"]
        > 0
    ]
    assert with_consumption, "the demo seed records at least one stock consumption"
    assert any(
        item["kind"] == StockpileMovementKind.PRODUCTION_USE.value
        for row in with_consumption
        for item in client.get(
            f"{API}/stockpiles/{row['id']}/movements",
            headers=auth_headers(admin),
            params={"mode": "LIVE"},
        ).json()["items"]
    )
