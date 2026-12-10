"""Overview KPIs and the global stockpile block (D-60, D-89)."""

from __future__ import annotations

from decimal import Decimal

from overview_support import (
    API,
    auth_headers,
    make_case,
    make_line,
    make_movement,
    make_region,
    make_review,
    make_species,
    make_stockpile,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import ComplianceDecision, OpportunityStatus


def _setup(db_session: Session):
    region = make_region(db_session, "AAA")
    species = make_species(db_session, "Alpha beta")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    return region, species, admin


def test_stock_block_is_global_and_sums_the_derived_quantities(client, db_session: Session) -> None:
    region, species, admin = _setup(db_session)
    other = make_species(db_session, "Beta gamma")
    stockpile = make_stockpile(db_session, species=species, desired_m3=Decimal(100))
    make_stockpile(db_session, species=other, desired_m3=Decimal(10))
    make_movement(db_session, stockpile=stockpile, actor_id=admin.id, quantity_m3="-5")

    closed = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(30),
    )
    make_line(
        db_session,
        case=closed,
        species=species,
        acquired_volume_m3=Decimal(30),
    )
    on_road = make_case(db_session, region=region, status=OpportunityStatus.IN_TRANSPORT)
    make_line(db_session, case=on_road, species=species, expected_volume_m3=Decimal(20))
    potential = make_case(db_session, region=region, status=OpportunityStatus.OPEN)
    make_line(db_session, case=potential, species=species, expected_volume_m3=Decimal(10))

    # A CLOSED case with a volume but no species is disclosed, never guessed.
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(7),
    )
    db_session.commit()

    response = client.get(f"{API}/overview/overview", headers=auth_headers(admin))
    assert response.status_code == 200, response.text
    body = response.json()
    stock = body["stock"]
    assert stock["species_count"] == 2
    assert stock["species_with_gap"] == 2
    assert stock["desired_m3"] == 110.0
    assert stock["in_stock_m3"] == 25.0  # 30 acquired - 5 consumed
    assert stock["on_the_road_m3"] == 20.0
    assert stock["potential_m3"] == 10.0
    assert stock["to_acquire_m3"] == 65.0  # 110 - 25 - 20
    assert stock["unattributed_closed_cases"] == 1
    assert stock["unattributed_acquired_m3"] == 7.0
    # The stock block is global: no period and no per-region quantity exists.
    assert "periods" not in body
    assert "region_id" not in stock
    assert body["kpis"]["stock_species_with_gap"] == stock["species_with_gap"]


def test_surplus_is_negative_and_never_clamped(client, db_session: Session) -> None:
    region, species, admin = _setup(db_session)
    make_stockpile(db_session, species=species, desired_m3=Decimal(10))
    closed = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(50),
    )
    make_line(db_session, case=closed, species=species, acquired_volume_m3=Decimal(50))
    db_session.commit()

    response = client.get(f"{API}/overview/overview", headers=auth_headers(admin))
    assert response.status_code == 200, response.text
    stock = response.json()["stock"]
    assert stock["in_stock_m3"] == 50.0
    assert stock["to_acquire_m3"] == -40.0
    assert stock["species_with_gap"] == 0


def test_kpis_count_cases_awaiting_approval_and_stock_gaps(client, db_session: Session) -> None:
    region, species, admin = _setup(db_session)
    make_stockpile(db_session, species=species, desired_m3=Decimal(10))

    pending = make_case(db_session, region=region, status=OpportunityStatus.IN_PROGRESS)
    make_review(db_session, case=pending, decision=ComplianceDecision.PENDING)
    make_case(db_session, region=region, status=OpportunityStatus.IN_PROGRESS)
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(10),
    )
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(0),
    )
    make_case(db_session, region=region, status=OpportunityStatus.FAILED)
    db_session.commit()

    response = client.get(f"{API}/overview/overview", headers=auth_headers(admin))
    assert response.status_code == 200, response.text
    kpis = response.json()["kpis"]
    assert kpis["regions_included"] == 1
    assert kpis["open_cases"] == 2
    assert kpis["awaiting_approval"] == 1
    assert kpis["closed_cases"] == 2
    assert kpis["successful_cases"] == 1
    assert kpis["failed_cases"] == 2
    assert kpis["stock_species_with_gap"] == 1
    assert "open_orders" not in kpis
    assert "orders_without_progress" not in kpis
    assert kpis["impactful_alerts"] == 0
    assert kpis["advisory_alerts"] == 0
    assert kpis["context_events"] == 0


def test_in_transport_is_ongoing_and_not_awaiting_approval(client, db_session: Session) -> None:
    """A confirmed acquisition is not in the manager's approval queue."""

    region, _species, admin = _setup(db_session)
    make_case(db_session, region=region, status=OpportunityStatus.IN_TRANSPORT)
    db_session.commit()

    response = client.get(f"{API}/overview/overview", headers=auth_headers(admin))
    assert response.status_code == 200, response.text
    kpis = response.json()["kpis"]
    assert kpis["open_cases"] == 1
    assert kpis["awaiting_approval"] == 0
