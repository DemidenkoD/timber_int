"""Read-surface tests for the global stockpile (T1-69, BR-12, D-89)."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from tests.backend.stockpile.stockpile_support import (
    API,
    get,
    make_case,
    make_line,
    make_movement,
    make_region,
    make_species,
    make_stockpile,
    make_user,
)

from app.models.enums import Mode, OpportunityStatus


def _admin(session: Session):
    return make_user(session, roles=["admin"], region_ids=["*"])


def test_derivation_totals_ordering_and_movement_subtraction(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    alpha = make_species(db_session, "Alpha testus", common_names=["Alpha"])
    beta = make_species(db_session, "Beta testus")
    gamma = make_species(db_session, "Gamma testus")

    alpha_stockpile = make_stockpile(db_session, alpha, desired_m3=100)
    make_stockpile(db_session, beta, desired_m3=50)
    make_stockpile(db_session, gamma, desired_m3=0)

    # CLOSED lines are the volume authority.
    closed_line = make_case(db_session, region=region, status=OpportunityStatus.CLOSED)
    make_line(db_session, closed_line, alpha, acquired_volume_m3=30)

    # Single-species manual-close fallback: one line, no per-line acquired.
    closed_fallback = make_case(
        db_session, region=region, status=OpportunityStatus.CLOSED, acquired_volume_m3=12
    )
    make_line(db_session, closed_fallback, beta)

    # A line-less CLOSED case is disclosed, never guessed into a species.
    make_case(db_session, region=region, status=OpportunityStatus.CLOSED, acquired_volume_m3=7)

    transport = make_case(db_session, region=region, status=OpportunityStatus.IN_TRANSPORT)
    make_line(db_session, transport, alpha, expected_volume_m3=20)

    opened = make_case(db_session, region=region, status=OpportunityStatus.OPEN)
    make_line(db_session, opened, beta, expected_volume_m3=5)

    in_progress = make_case(db_session, region=region, status=OpportunityStatus.IN_PROGRESS)
    make_line(db_session, in_progress, alpha, expected_volume_m3=10)

    make_movement(db_session, alpha_stockpile, actor=admin, quantity_m3=-4)
    db_session.commit()

    response = get(client, admin, "/stockpiles")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["count"] == 3
    assert body["mode"] == "LIVE"
    assert [row["species"]["scientific_name"] for row in body["items"]] == [
        "Alpha testus",
        "Beta testus",
        "Gamma testus",
    ]

    rows = {row["species"]["scientific_name"]: row for row in body["items"]}
    assert rows["Alpha testus"]["desired_m3"] == 100.0
    assert rows["Alpha testus"]["in_stock_m3"] == 26.0  # 30 closed - 4 consumed
    assert rows["Alpha testus"]["on_the_road_m3"] == 20.0
    assert rows["Alpha testus"]["potential_m3"] == 10.0
    assert rows["Alpha testus"]["to_acquire_m3"] == 54.0  # 100 - 26 - 20

    assert rows["Beta testus"]["in_stock_m3"] == 12.0  # fallback case total
    assert rows["Beta testus"]["on_the_road_m3"] == 0.0
    assert rows["Beta testus"]["potential_m3"] == 5.0  # OPEN only
    assert rows["Beta testus"]["to_acquire_m3"] == 38.0

    assert rows["Gamma testus"]["in_stock_m3"] == 0.0
    assert rows["Gamma testus"]["to_acquire_m3"] == 0.0

    totals = body["totals"]
    assert totals == {
        "species_count": 3,
        "species_with_gap": 2,
        "desired_m3": 150.0,
        "in_stock_m3": 38.0,
        "on_the_road_m3": 20.0,
        "potential_m3": 15.0,
        "to_acquire_m3": 92.0,
        "unattributed_closed_cases": 1,
        "unattributed_acquired_m3": 7.0,
    }
    for row in body["items"]:
        assert row["mode"] == "LIVE"
        assert row["updated_at"]
    assert rows["Alpha testus"]["species"]["common_name"] == "Alpha"


def test_closed_lines_are_not_double_counted_and_unattributable_is_disclosed(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    line_species = make_species(db_session, "Line authority")
    fallback_species = make_species(db_session, "Fallback species")
    multi = make_species(db_session, "Multi line species")
    make_stockpile(db_session, line_species)
    make_stockpile(db_session, fallback_species)
    make_stockpile(db_session, multi)

    # One line carries 9 while the case total is 100: the line wins.
    case = make_case(
        db_session, region=region, status=OpportunityStatus.CLOSED, acquired_volume_m3=100
    )
    make_line(db_session, case, line_species, acquired_volume_m3=9)

    # One line with no acquired value: fallback attributes the case total.
    fallback_case = make_case(
        db_session, region=region, status=OpportunityStatus.CLOSED, acquired_volume_m3=12
    )
    make_line(db_session, fallback_case, fallback_species)

    # Several lines without per-line volumes: not attributable, so disclosed.
    multi_case = make_case(
        db_session, region=region, status=OpportunityStatus.CLOSED, acquired_volume_m3=8
    )
    make_line(db_session, multi_case, line_species)
    make_line(db_session, multi_case, multi)
    db_session.commit()

    response = get(client, admin, "/stockpiles")
    assert response.status_code == 200, response.text
    rows = {row["species"]["scientific_name"]: row for row in response.json()["items"]}

    assert rows["Line authority"]["in_stock_m3"] == 9.0
    assert rows["Fallback species"]["in_stock_m3"] == 12.0
    assert rows["Multi line species"]["in_stock_m3"] == 0.0
    totals = response.json()["totals"]
    assert totals["unattributed_closed_cases"] == 1
    assert totals["unattributed_acquired_m3"] == 8.0


def test_negative_to_acquire_is_a_surplus_summed_as_is(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    region = make_region(db_session)
    species = make_species(db_session, "Surplus species")
    make_stockpile(db_session, species, desired_m3=5)

    case = make_case(db_session, region=region, status=OpportunityStatus.CLOSED)
    make_line(db_session, case, species, acquired_volume_m3=12)
    db_session.commit()

    response = get(client, admin, "/stockpiles")
    assert response.status_code == 200, response.text
    row = response.json()["items"][0]
    assert row["to_acquire_m3"] == -7.0
    totals = response.json()["totals"]
    assert totals["to_acquire_m3"] == -7.0
    assert totals["species_with_gap"] == 0


def test_species_filter_narrows_items_but_totals_stay_global(
    client: TestClient, db_session: Session
) -> None:
    admin = _admin(db_session)
    first = make_species(db_session, "Filter one")
    second = make_species(db_session, "Filter two")
    make_stockpile(db_session, first, desired_m3=10)
    make_stockpile(db_session, second, desired_m3=20)
    db_session.commit()

    response = get(client, admin, "/stockpiles", species_id=str(first.id))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 1
    assert len(body["items"]) == 1
    assert body["items"][0]["species"]["id"] == str(first.id)
    # Contract: totals sum every row in the mode; only items is narrowed.
    assert body["totals"]["species_count"] == 2
    assert body["totals"]["desired_m3"] == 30.0

    empty = get(client, admin, "/stockpiles", species_id=str(uuid.uuid4()))
    assert empty.status_code == 200
    assert empty.json()["count"] == 0
    assert empty.json()["items"] == []


def test_live_and_replay_rows_never_mix(client: TestClient, db_session: Session) -> None:
    admin = _admin(db_session)
    live_region = make_region(db_session, mode=Mode.LIVE)
    replay_region = make_region(db_session, mode=Mode.REPLAY, code="R-REPLAY")
    species = make_species(db_session, "Two namespace species")

    live_stockpile = make_stockpile(db_session, species, desired_m3=10, mode=Mode.LIVE)
    replay_stockpile = make_stockpile(db_session, species, desired_m3=99, mode=Mode.REPLAY)

    live_case = make_case(db_session, region=live_region, status=OpportunityStatus.CLOSED)
    make_line(db_session, live_case, species, acquired_volume_m3=2)
    replay_case = make_case(
        db_session, region=replay_region, status=OpportunityStatus.CLOSED, mode=Mode.REPLAY
    )
    make_line(db_session, replay_case, species, acquired_volume_m3=5)
    make_movement(db_session, live_stockpile, actor=admin, quantity_m3=-0.5)
    make_movement(db_session, replay_stockpile, actor=admin, quantity_m3=-1)
    db_session.commit()

    live = get(client, admin, "/stockpiles")
    assert live.status_code == 200, live.text
    assert live.json()["mode"] == "LIVE"
    assert live.json()["count"] == 1
    assert live.json()["items"][0]["desired_m3"] == 10.0
    assert live.json()["items"][0]["in_stock_m3"] == 1.5

    replay = get(client, admin, "/stockpiles", mode="REPLAY")
    assert replay.status_code == 200, replay.text
    assert replay.json()["mode"] == "REPLAY"
    assert replay.json()["count"] == 1
    assert replay.json()["items"][0]["desired_m3"] == 99.0
    assert replay.json()["items"][0]["in_stock_m3"] == 4.0


def test_specialist_reads_full_global_rows_but_has_no_region_scope(
    client: TestClient, db_session: Session
) -> None:
    region_a = make_region(db_session, code="R-A")
    region_b = make_region(db_session, code="R-B")
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region_a.id])
    admin = _admin(db_session)
    manager = make_user(db_session, roles=["manager"], region_ids=[region_a.id, region_b.id])
    species = make_species(db_session, "Region visible species")
    make_stockpile(db_session, species, desired_m3=25)
    db_session.commit()

    global_response = get(client, specialist, "/stockpiles")
    assert global_response.status_code == 200, global_response.text
    row = global_response.json()["items"][0]
    assert row["desired_m3"] == 25.0
    for derived in ("in_stock_m3", "on_the_road_m3", "potential_m3", "to_acquire_m3"):
        assert derived in row

    allowed = get(client, specialist, f"/regions/{region_a.id}/stockpiles")
    assert allowed.status_code == 200, allowed.text
    body = allowed.json()
    assert body["region"] == {
        "id": str(region_a.id),
        "code": region_a.code,
        "name": region_a.name,
    }
    assert body["count"] == 1
    item = body["items"][0]
    assert set(item) == {"species", "desired_m3"}
    assert set(item["species"]) == {"id", "code", "scientific_name", "common_name"}
    assert item["desired_m3"] == 25.0

    forbidden = get(client, specialist, f"/regions/{region_b.id}/stockpiles")
    assert forbidden.status_code == 403, forbidden.text
    assert forbidden.json()["code"] == "FORBIDDEN"

    unknown = get(client, admin, f"/regions/{uuid.uuid4()}/stockpiles")
    assert unknown.status_code == 404, unknown.text
    assert unknown.json()["code"] == "NOT_FOUND"

    # The list is identical for every permitted region (no regional quantity).
    by_manager_a = get(client, manager, f"/regions/{region_a.id}/stockpiles")
    by_manager_b = get(client, manager, f"/regions/{region_b.id}/stockpiles")
    assert by_manager_a.status_code == by_manager_b.status_code == 200
    assert by_manager_a.json()["items"] == by_manager_b.json()["items"]


def test_reads_require_authentication(client: TestClient) -> None:
    assert client.get(f"{API}/stockpiles").status_code == 401
    assert client.get(f"{API}/stockpiles/{uuid.uuid4()}/movements").status_code == 401
    assert (
        client.patch(f"{API}/stockpiles/{uuid.uuid4()}", json={"desired_m3": 1}).status_code == 401
    )
