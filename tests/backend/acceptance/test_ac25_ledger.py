"""AC-25 — Order ledger progress and scope (D-62/D-67/D-68, BR-12).

Pins the acceptance wording: received counts only terminal case lines whose
``closed_at`` is inside ``[period_start, period_end)``; potential counts only
open lines; remaining is never clamped; a non-m³ row is ``UNKNOWN`` with null
figures and is excluded from every m³ aggregate; global and regional rows are
never summed; an empty period is explicit no-data; the ledger business key is
unique (``409``); an edit is audited and nothing deletes a row; and the seed
coverage report exits ``3`` when a D-67 floor is missed.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from acceptance_support import (
    API,
    AS_OF,
    PERIOD_START,
    audit_rows,
    auth_headers,
    make_case,
    make_demand,
    make_line,
    make_region,
    make_species,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import DemandScope, OpportunityStatus
from app.seed.coverage import (
    ACTIVE_ORDER_FLOOR,
    IMPACTFUL_RULE_FLOOR,
    OPEN_REPLAY_CASE_FLOOR,
    RESTRICTED_CONTRACTOR_FLOOR,
    SPECIES_FLOOR,
    CoverageReport,
    RegionCoverage,
    SeedCoverageError,
    collect_coverage,
    coverage_exit_code,
    ensure_coverage,
    format_coverage_report,
)


def _get_demand(client, user, demand):
    response = client.get(
        f"{API}/demands/{demand.id}",
        headers=auth_headers(user),
        params={"mode": "LIVE"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _orders(client, user, **filters):
    response = client.get(
        f"{API}/overview/orders",
        headers=auth_headers(user),
        params={"mode": "LIVE", **filters},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _overview(client, user, **params):
    response = client.get(
        f"{API}/overview/overview",
        headers=auth_headers(user),
        params={"mode": "LIVE", "as_of": AS_OF, **params},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _demand_payload(**overrides) -> dict:
    payload = {
        "scope": "REGIONAL",
        "period": "MONTH",
        "period_start": PERIOD_START.isoformat(),
        "intended_use": "Fictional acceptance-test procurement order",
        "priority": 3,
        "quantity": "100",
        "unit": "m³",
        "target_date": "2027-01-31",
    }
    payload.update(overrides)
    return payload


# ---------------------------------------------------------------------------
# Received / potential / remaining
# ---------------------------------------------------------------------------


def _ledger_scene(session: Session):
    region = make_region(session, "SAM-AC25")
    admin = make_user(session, roles=["admin"], region_ids=["*"])
    species = make_species(session, "Swietenia macrophylla")
    demand = make_demand(
        session,
        species=species,
        region=region,
        quantity=100,
        unit="m³",
        period_start=PERIOD_START,
    )

    def closed_case(closed_at: datetime, acquired: float, status=OpportunityStatus.CLOSED):
        case = make_case(session, region=region, status=status, closed_at=closed_at)
        make_line(session, case, species=species, demand=demand, acquired_volume_m3=acquired)

    closed_case(datetime(2026, 5, 10, 9, 0, tzinfo=UTC), 30)
    # Outside the period: a closed line that must not count as received.
    closed_case(datetime(2026, 6, 10, 9, 0, tzinfo=UTC), 40)
    # Terminal but not CLOSED: a dismissed line contributes no received volume.
    closed_case(
        datetime(2026, 5, 20, 9, 0, tzinfo=UTC),
        25,
        status=OpportunityStatus.DISMISSED,
    )

    for expected, status in (
        (20, OpportunityStatus.UNDER_REVIEW),
        (10, OpportunityStatus.DETECTED),
    ):
        open_case = make_case(session, region=region, status=status)
        make_line(session, open_case, species=species, demand=demand, expected_volume_m3=expected)

    session.commit()
    return region, admin, species, demand


def test_received_counts_only_closed_lines_inside_the_period(client, db_session: Session) -> None:
    _region, admin, _species, demand = _ledger_scene(db_session)

    body = _get_demand(client, admin, demand)
    assert body["unit"] == "m³"
    assert body["quantity"] == 100.0
    # Only the case closed on 2026-05-10 inside the May period with status
    # CLOSED contributes; the June close and the dismissed row do not.
    assert body["received"] == 30.0
    assert body["progress_state"] == "KNOWN"


def test_potential_counts_only_open_case_lines(client, db_session: Session) -> None:
    _region, admin, _species, demand = _ledger_scene(db_session)

    body = _get_demand(client, admin, demand)
    assert body["potential"] == 30.0  # 20 (UNDER_REVIEW) + 10 (DETECTED)
    assert body["remaining"] == 40.0  # 100 - 30 - 30


def test_remaining_is_never_clamped(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AC25-B")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    species = make_species(db_session, "Cedrela odorata")
    demand = make_demand(
        db_session,
        species=species,
        region=region,
        quantity=100,
        unit="m³",
        period_start=PERIOD_START,
    )
    open_case = make_case(db_session, region=region, status=OpportunityStatus.UNDER_REVIEW)
    make_line(
        db_session,
        open_case,
        species=species,
        demand=demand,
        expected_volume_m3=150,
    )
    db_session.commit()

    body = _get_demand(client, admin, demand)
    assert body["received"] == 0.0
    assert body["potential"] == 150.0
    assert body["remaining"] == -50.0, "over-order is negative, never clamped to zero"

    row = next(
        item
        for item in _orders(client, admin, period="MONTH", period_start=PERIOD_START.isoformat())[
            "items"
        ]
        if item["demand_id"] == str(demand.id)
    )
    assert row["remaining"] == -50.0
    assert row["over_order"] is True


# ---------------------------------------------------------------------------
# Non-m³ rows
# ---------------------------------------------------------------------------


def test_non_m3_row_is_unknown_and_excluded_from_every_m3_aggregate(
    client, db_session: Session
) -> None:
    region = make_region(db_session, "SAM-AC25-C")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    cubic = make_species(db_session, "Swietenia macrophylla")
    weighed = make_species(db_session, "Tectona grandis")
    make_demand(
        db_session,
        species=cubic,
        region=region,
        quantity=100,
        unit="m³",
        period_start=PERIOD_START,
    )
    non_m3 = make_demand(
        db_session,
        species=weighed,
        region=region,
        quantity=10,
        unit="tonnes",
        period_start=PERIOD_START,
    )
    # A line must not make a non-m³ row measurable either.
    case = make_case(db_session, region=region, status=OpportunityStatus.UNDER_REVIEW)
    make_line(db_session, case, species=weighed, demand=non_m3, expected_volume_m3=4)
    db_session.commit()

    detail = _get_demand(client, admin, non_m3)
    assert detail["progress_state"] == "UNKNOWN"
    assert detail["received"] is None
    assert detail["potential"] is None
    assert detail["remaining"] is None
    assert "not m³" in detail["progress_note"]

    # The row is listed but its figures are null, never zero.
    rows = {
        item["demand_id"]: item
        for item in _orders(client, admin, period="MONTH", period_start=PERIOD_START.isoformat())[
            "items"
        ]
    }
    row = rows[str(non_m3.id)]
    assert row["progress_state"] == "UNKNOWN"
    assert (row["received"], row["potential"], row["remaining"]) == (None, None, None)

    # The m³ total excludes the non-m³ target: 100, never 110.
    month = _overview(client, admin)["periods"]["month"]
    regional = month["regional"]
    assert regional["order_count"] == 2
    assert regional["m3_order_count"] == 1
    assert regional["excluded_non_m3_orders"] == 1
    assert regional["target_volume_m3"] == 100.0
    assert regional["progress_state"] == "KNOWN"
    assert regional["received_volume_m3"] == 0.0
    assert regional["remaining_volume_m3"] == 100.0


def test_only_non_m3_rows_still_report_unknown_totals(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AC25-D")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    species = make_species(db_session, "Tectona grandis")
    make_demand(
        db_session,
        species=species,
        region=region,
        quantity=10,
        unit="tonnes",
        period_start=PERIOD_START,
    )
    db_session.commit()

    regional = _overview(client, admin)["periods"]["month"]["regional"]
    assert regional["progress_state"] == "UNKNOWN"
    assert regional["target_volume_m3"] is None
    assert regional["received_volume_m3"] is None
    assert regional["remaining_volume_m3"] is None


# ---------------------------------------------------------------------------
# Global vs regional
# ---------------------------------------------------------------------------


def test_global_and_regional_rows_are_never_summed(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AC25-E")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    species = make_species(db_session, "Swietenia macrophylla")
    regional_order = make_demand(
        db_session,
        species=species,
        region=region,
        quantity=100,
        unit="m³",
        period_start=PERIOD_START,
    )
    global_order = make_demand(
        db_session,
        species=species,
        scope=DemandScope.GLOBAL,
        quantity=500,
        unit="m³",
        period_start=PERIOD_START,
    )
    db_session.commit()

    month = _overview(client, admin)["periods"]["month"]
    assert month["regional"]["target_volume_m3"] == 100.0
    assert month["global"]["target_volume_m3"] == 500.0
    assert month["regional"]["order_count"] == 1
    assert month["global"]["order_count"] == 1

    rows = {
        item["demand_id"]: item
        for item in _orders(client, admin, period="MONTH", period_start=PERIOD_START.isoformat())[
            "items"
        ]
    }
    assert rows[str(regional_order.id)]["scope"] == "REGIONAL"
    assert rows[str(regional_order.id)]["region_id"] == str(region.id)
    assert rows[str(regional_order.id)]["target_quantity"] == 100.0
    assert rows[str(global_order.id)]["scope"] == "GLOBAL"
    assert rows[str(global_order.id)]["region_id"] is None
    assert rows[str(global_order.id)]["target_quantity"] == 500.0


# ---------------------------------------------------------------------------
# Empty period
# ---------------------------------------------------------------------------


def test_empty_period_renders_explicit_no_data(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AC25-F")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    species = make_species(db_session, "Swietenia macrophylla")
    make_demand(
        db_session,
        species=species,
        region=region,
        quantity=100,
        unit="m³",
        period_start=PERIOD_START,
    )
    db_session.commit()

    month = _overview(client, admin, as_of="2026-07-15T00:00:00Z")["periods"]["month"]
    assert month["period_start"] == "2026-07-01"
    assert month["regional"]["order_count"] == 0
    assert month["regional"]["progress_state"] == "UNKNOWN"
    assert month["regional"]["target_volume_m3"] is None
    assert month["regional"]["received_volume_m3"] is None
    assert month["regional"]["potential_volume_m3"] is None
    assert month["regional"]["remaining_volume_m3"] is None

    empty = _orders(client, admin, period="MONTH", period_start="2026-07-01")
    assert empty["count"] == 0
    assert empty["total"] == 0
    assert empty["items"] == []


# ---------------------------------------------------------------------------
# Ledger key, edit audit, no delete
# ---------------------------------------------------------------------------


def test_duplicate_ledger_key_is_409(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AC25-G")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    species = make_species(db_session, "Swietenia macrophylla")
    db_session.commit()

    first = client.post(
        f"{API}/demands",
        json=_demand_payload(region_id=str(region.id), species_id=str(species.id)),
        headers=auth_headers(admin),
    )
    assert first.status_code == 201, first.text
    duplicate = client.post(
        f"{API}/demands",
        json=_demand_payload(region_id=str(region.id), species_id=str(species.id)),
        headers=auth_headers(admin),
    )
    assert duplicate.status_code == 409, duplicate.text

    global_first = client.post(
        f"{API}/demands",
        json=_demand_payload(scope="GLOBAL", region_id=None, species_id=str(species.id)),
        headers=auth_headers(admin),
    )
    assert global_first.status_code == 201, global_first.text
    global_duplicate = client.post(
        f"{API}/demands",
        json=_demand_payload(scope="GLOBAL", region_id=None, species_id=str(species.id)),
        headers=auth_headers(admin),
    )
    assert global_duplicate.status_code == 409, global_duplicate.text


def test_edit_is_audited_and_no_row_is_deleted(client, db_session: Session) -> None:
    region = make_region(db_session, "SAM-AC25-H")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    species = make_species(db_session, "Swietenia macrophylla")
    db_session.commit()

    created = client.post(
        f"{API}/demands",
        json=_demand_payload(region_id=str(region.id), species_id=str(species.id)),
        headers=auth_headers(admin),
    )
    assert created.status_code == 201, created.text
    demand_id = created.json()["id"]

    edited = client.patch(
        f"{API}/demands/{demand_id}",
        json={"quantity": "150"},
        headers=auth_headers(admin),
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["quantity"] == 150.0

    rows = audit_rows(db_session, entity_type="demand", entity_id=uuid.UUID(demand_id))
    assert "demand.updated" in {row.action for row in rows}
    assert rows[-1].after is not None

    cancelled = client.patch(
        f"{API}/demands/{demand_id}",
        json={"status": "CANCELLED"},
        headers=auth_headers(admin),
    )
    assert cancelled.status_code == 200, cancelled.text
    still_there = client.get(f"{API}/demands/{demand_id}", headers=auth_headers(admin))
    assert still_there.status_code == 200, "a ledger row is cancelled, never deleted"
    assert still_there.json()["status"] == "CANCELLED"

    delete = client.delete(f"{API}/demands/{demand_id}", headers=auth_headers(admin))
    assert delete.status_code == 405, "the ledger has no delete operation"


# ---------------------------------------------------------------------------
# Seed coverage (D-67)
# ---------------------------------------------------------------------------


def test_seed_coverage_floors_are_the_pinned_constants() -> None:
    assert SPECIES_FLOOR == 6
    assert ACTIVE_ORDER_FLOOR == 2
    assert IMPACTFUL_RULE_FLOOR == 1
    assert RESTRICTED_CONTRACTOR_FLOOR == 1
    assert OPEN_REPLAY_CASE_FLOOR == 1


def test_seed_coverage_exits_3_when_a_floor_is_missed(client, db_session: Session) -> None:
    # A LIVE region with no knowledge base misses every floor.
    make_region(db_session, "SAM-AC25-I")
    db_session.commit()

    report = collect_coverage(db_session)
    assert coverage_exit_code(report) == 3
    problems = report.problems
    assert any("species 0 < 6" in problem for problem in problems)
    rendered = format_coverage_report(report)
    assert "RESULT: FAIL" in rendered
    assert "Floors: species>=6" in rendered

    with pytest.raises(SeedCoverageError):
        ensure_coverage(db_session)


def test_seed_coverage_exits_0_when_every_floor_is_met() -> None:
    passing = CoverageReport(
        regions=(
            RegionCoverage(
                code="SAM-AC25-J",
                species_present=SPECIES_FLOOR,
                active_orders=ACTIVE_ORDER_FLOOR,
                active_order_volume_m3=Decimal("200"),
                impactful_rules=IMPACTFUL_RULE_FLOOR,
                restricted_contractors=RESTRICTED_CONTRACTOR_FLOOR,
                open_replay_cases=OPEN_REPLAY_CASE_FLOOR,
            ),
        )
    )
    assert passing.problems == ()
    assert coverage_exit_code(passing) == 0
