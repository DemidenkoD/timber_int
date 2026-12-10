"""Global case list: derived outcome groups, filters and row shape (D-60, D-64)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from overview_support import (
    API,
    auth_headers,
    make_case,
    make_contractor,
    make_line,
    make_region,
    make_species,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import OpportunityStatus


def _setup(db_session: Session):
    region = make_region(db_session, "AAA")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    species = make_species(db_session, "Alpha beta")
    return region, admin, species


def _get(client, admin, **params):
    response = client.get(f"{API}/overview/cases", params=params, headers=auth_headers(admin))
    assert response.status_code == 200, response.text
    return response.json()


def test_default_outcome_group_is_ongoing(client, db_session: Session) -> None:
    region, admin, _species = _setup(db_session)
    open_case = make_case(db_session, region=region, status=OpportunityStatus.IN_PROGRESS)
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(5),
    )
    make_case(db_session, region=region, status=OpportunityStatus.FAILED)
    db_session.commit()

    body = _get(client, admin)
    assert body["outcome_group"] == "ongoing"
    assert body["total"] == 1
    assert [row["case_id"] for row in body["items"]] == [str(open_case.id)]
    assert body["items"][0]["outcome"] == "ONGOING"
    assert body["items"][0]["region_id"] == str(region.id)
    assert body["items"][0]["awarded_contractor"] is None


def test_success_group_uses_derived_outcome(client, db_session: Session) -> None:
    region, admin, _species = _setup(db_session)
    won = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal("12.5"),
        closed_at=datetime(2026, 5, 10, tzinfo=UTC),
    )
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(0),
    )
    db_session.commit()

    body = _get(client, admin, outcome_group="success")
    assert body["total"] == 1
    assert body["items"][0]["case_id"] == str(won.id)
    assert body["items"][0]["outcome"] == "SUCCESS"
    assert body["items"][0]["acquired_volume_m3"] == 12.5
    assert body["items"][0]["closed_at"] is not None


def test_failed_group_includes_loss_and_zero_close(client, db_session: Session) -> None:
    region, admin, _species = _setup(db_session)
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(0),
    )
    make_case(db_session, region=region, status=OpportunityStatus.FAILED)
    make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(3),
    )
    db_session.commit()

    body = _get(client, admin, outcome_group="failed")
    assert body["total"] == 2
    assert {row["outcome"] for row in body["items"]} == {"FAILED"}


def test_awarded_contractor_and_species_ids_are_reported(client, db_session: Session) -> None:
    region, admin, species = _setup(db_session)
    contractor = make_contractor(db_session, "Fictional Timber Ltd")
    case = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.IN_PROGRESS,
        awarded_contractor_id=contractor.id,
    )
    make_line(db_session, case=case, species=species)
    db_session.commit()

    body = _get(client, admin)
    row = body["items"][0]
    assert row["awarded_contractor"] == {
        "id": str(contractor.id),
        "name": "Fictional Timber Ltd",
    }
    assert row["species_ids"] == [str(species.id)]


def test_species_filter_matches_case_lines(client, db_session: Session) -> None:
    region, admin, species = _setup(db_session)
    other = make_species(db_session, "Gamma delta")
    matching = make_case(db_session, region=region)
    non_matching = make_case(db_session, region=region)
    make_line(db_session, case=matching, species=species)
    make_line(db_session, case=non_matching, species=other)
    db_session.commit()

    body = _get(client, admin, species_id=str(species.id))
    assert body["total"] == 1
    assert body["items"][0]["case_id"] == str(matching.id)


def test_cases_are_paged(client, db_session: Session) -> None:
    region, admin, _species = _setup(db_session)
    for _ in range(3):
        make_case(db_session, region=region)
    db_session.commit()

    body = _get(client, admin, page=2, page_size=2)
    assert body["total"] == 3
    assert body["page"] == 2
    assert body["page_size"] == 2
    assert body["count"] == 1
