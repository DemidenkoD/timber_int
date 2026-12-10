"""Per-region activity, success rate and stock-gap counts (D-60, D-89)."""

from __future__ import annotations

import uuid
from decimal import Decimal

from overview_support import (
    API,
    auth_headers,
    make_case,
    make_region,
    make_species,
    make_stockpile,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import OpportunityStatus, PresenceStatus
from app.models.reference import SpeciesDistribution


def _present(db_session: Session, species, region, presence=PresenceStatus.NATIVE) -> None:
    db_session.add(
        SpeciesDistribution(
            id=uuid.uuid4(),
            species_id=species.id,
            region_id=region.id,
            presence_status=presence,
            provenance={"source": "fixture"},
        )
    )


def test_region_rows_carry_region_id_and_stock_gap_count(client, db_session: Session) -> None:
    a = make_region(db_session, "AAA")
    b = make_region(db_session, "BBB")
    species = make_species(db_session, "Alpha beta")
    gap_species = make_species(db_session, "Beta gamma")
    surplus_species = make_species(db_session, "Gamma delta")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])

    make_case(db_session, region=a, status=OpportunityStatus.IN_PROGRESS)
    make_case(
        db_session,
        region=a,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(10),
    )
    make_case(
        db_session,
        region=a,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(0),
    )
    make_case(db_session, region=b, status=OpportunityStatus.IN_PROGRESS)

    _present(db_session, species, a)
    _present(db_session, gap_species, a)
    _present(db_session, surplus_species, b)
    make_stockpile(db_session, species=species, desired_m3=Decimal(10))
    make_stockpile(db_session, species=gap_species, desired_m3=Decimal(10))
    make_stockpile(db_session, species=surplus_species, desired_m3=Decimal(0))
    db_session.commit()

    response = client.get(f"{API}/overview/regions", headers=auth_headers(admin))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 2
    assert "period" not in body
    assert "period_start" not in body
    assert "period_end" not in body
    assert body["as_of"]

    row_a, row_b = body["items"]
    assert row_a["region_code"] == "AAA"
    assert row_a["region_id"] == str(a.id)
    assert row_a["open_cases"] == 1
    assert row_a["closed_cases"] == 2
    assert row_a["successful_cases"] == 1
    assert row_a["failed_cases"] == 1
    assert row_a["success_rate"] == 0.5
    assert row_a["stockpile_species_with_gap"] == 2
    assert "orders" not in row_a
    assert "open_orders" not in row_a

    assert row_b["region_code"] == "BBB"
    assert row_b["region_id"] == str(b.id)
    # No closed case -> null, never 0 or 100%.
    assert row_b["success_rate"] is None
    assert row_b["stockpile_species_with_gap"] == 0


def test_region_filter_narrows_to_one_region(client, db_session: Session) -> None:
    a = make_region(db_session, "AAA")
    make_region(db_session, "BBB")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()

    response = client.get(
        f"{API}/overview/regions",
        params={"region_id": str(a.id)},
        headers=auth_headers(admin),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [row["region_code"] for row in body["items"]] == ["AAA"]
    assert body["scope"]["regions_included"] == [str(a.id)]
