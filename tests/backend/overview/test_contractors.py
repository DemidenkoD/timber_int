"""Contractor coverage and derived performance (D-60, D-64, D-70)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from overview_support import (
    API,
    auth_headers,
    cover_contractor,
    make_case,
    make_contractor,
    make_region,
    make_species,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import ApprovalStatus, OpportunityStatus


def _setup(db_session: Session):
    a = make_region(db_session, "AAA")
    b = make_region(db_session, "BBB")
    species = make_species(db_session, "Alpha beta")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])

    c1 = make_contractor(db_session, "Fictional Timber Ltd")
    c2 = make_contractor(db_session, "Other Supplier Co")
    c3 = make_contractor(db_session, "Beta Forestry", approval_status=ApprovalStatus.PENDING)
    cover_contractor(db_session, c1, a)
    cover_contractor(db_session, c2, a)
    cover_contractor(db_session, c3, b)

    make_case(
        db_session,
        region=a,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(10),
        closed_at=datetime(2026, 5, 10, tzinfo=UTC),
        awarded_contractor_id=c1.id,
    )
    make_case(
        db_session,
        region=a,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(0),
        closed_at=datetime(2026, 5, 11, tzinfo=UTC),
        awarded_contractor_id=c1.id,
    )
    db_session.commit()
    return a, b, admin, c1, c2, c3, species


def _list(client, user, **params):
    response = client.get(f"{API}/overview/contractors", params=params, headers=auth_headers(user))
    assert response.status_code == 200, response.text
    return response.json()


def test_contractor_rows_carry_coverage_and_derived_performance(
    client, db_session: Session
) -> None:
    _a, _b, admin, c1, c2, c3, _species = _setup(db_session)

    body = _list(client, admin)
    assert body["total"] == 3
    rows = {row["contractor_id"]: row for row in body["items"]}

    won = rows[str(c1.id)]
    assert won["closed_cases"] == 2
    assert won["successful_cases"] == 1
    assert won["failed_cases"] == 1
    assert won["success_rate"] == 0.5
    assert won["acquired_volume_m3_total"] == 10.0
    assert won["last_acquisition_at"] is not None
    assert [region["code"] for region in won["coverage_regions"]] == ["AAA"]
    # Contractor summary rows use coverage_regions[] rather than region_id.
    assert "region_id" not in won

    none = rows[str(c2.id)]
    assert none["closed_cases"] == 0
    assert none["success_rate"] is None
    assert none["acquired_volume_m3_total"] is None
    assert none["last_acquisition_at"] is None
    assert [region["code"] for region in none["coverage_regions"]] == ["AAA"]

    assert rows[str(c3.id)]["coverage_regions"][0]["code"] == "BBB"


def test_specialist_sees_only_contractors_covering_included_regions(
    client, db_session: Session
) -> None:
    a, _b, _admin, c1, c2, c3, _species = _setup(db_session)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[a.id])
    db_session.commit()

    body = _list(client, specialist)
    visible = {row["contractor_id"] for row in body["items"]}
    assert visible == {str(c1.id), str(c2.id)}
    assert str(c3.id) not in visible
    assert body["scope"]["scope_complete"] is False


def test_region_filter_restricts_coverage(client, db_session: Session) -> None:
    a, b, admin, c1, c2, c3, _species = _setup(db_session)

    only_b = _list(client, admin, region_id=str(b.id))
    assert [row["contractor_id"] for row in only_b["items"]] == [str(c3.id)]

    only_a = _list(client, admin, region_id=str(a.id))
    assert {row["contractor_id"] for row in only_a["items"]} == {
        str(c1.id),
        str(c2.id),
    }


def test_approval_and_name_filters(client, db_session: Session) -> None:
    _a, _b, admin, c1, c2, _c3, _species = _setup(db_session)

    approved = _list(client, admin, approval_status="APPROVED")
    assert {row["contractor_id"] for row in approved["items"]} == {
        str(c1.id),
        str(c2.id),
    }

    searched = _list(client, admin, q="Timber")
    assert [row["contractor_id"] for row in searched["items"]] == [str(c1.id)]


def test_contractors_are_paged(client, db_session: Session) -> None:
    _a, _b, admin, _c1, _c2, _c3, _species = _setup(db_session)

    body = _list(client, admin, page=2, page_size=2)
    assert body["total"] == 3
    assert body["page"] == 2
    assert body["page_size"] == 2
    assert body["count"] == 1


def test_contractor_detail_reports_history_and_recent_cases(client, db_session: Session) -> None:
    _a, _b, admin, c1, _c2, _c3, _species = _setup(db_session)

    response = client.get(f"{API}/overview/contractors/{c1.id}", headers=auth_headers(admin))
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["contractor"]["contractor_id"] == str(c1.id)
    assert body["contractor"]["closed_cases"] == 2
    assert len(body["regions"]) == 1
    region_row = body["regions"][0]
    assert region_row["region_id"] is not None
    assert region_row["region_code"] == "AAA"
    assert region_row["closed_cases"] == 2
    assert region_row["successful_cases"] == 1
    assert region_row["acquired_volume_m3_total"] == 10.0
    assert body["count"] == 2
    assert len(body["recent_cases"]) == 2
    assert all(row["awarded_contractor"]["id"] == str(c1.id) for row in body["recent_cases"])


def test_contractor_without_closed_awarded_case_is_unknown_not_zero(
    client, db_session: Session
) -> None:
    _a, _b, admin, _c1, c2, _c3, _species = _setup(db_session)

    response = client.get(f"{API}/overview/contractors/{c2.id}", headers=auth_headers(admin))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["contractor"]["closed_cases"] == 0
    assert body["contractor"]["success_rate"] is None
    assert body["contractor"]["acquired_volume_m3_total"] is None
    assert body["recent_cases"] == []
    assert body["regions"][0]["closed_cases"] == 0


def test_contractor_detail_is_404_outside_included_regions(client, db_session: Session) -> None:
    a, _b, _admin, _c1, _c2, c3, _species = _setup(db_session)
    specialist = make_user(db_session, roles=["specialist"], region_ids=[a.id])
    db_session.commit()

    response = client.get(f"{API}/overview/contractors/{c3.id}", headers=auth_headers(specialist))
    assert response.status_code == 404, response.text


def test_unknown_contractor_is_404(client, db_session: Session) -> None:
    _a, _b, admin, _c1, _c2, _c3, _species = _setup(db_session)
    response = client.get(f"{API}/overview/contractors/{uuid.uuid4()}", headers=auth_headers(admin))
    assert response.status_code == 404


def test_contractor_window_filters_derived_figures(client, db_session: Session) -> None:
    region = make_region(db_session, "AAA")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    contractor = make_contractor(db_session, "Fictional Timber Ltd")
    cover_contractor(db_session, contractor, region)

    inside = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(10),
        closed_at=datetime(2026, 5, 10, tzinfo=UTC),
        awarded_contractor_id=contractor.id,
    )
    outside = make_case(
        db_session,
        region=region,
        status=OpportunityStatus.CLOSED,
        acquired_volume_m3=Decimal(5),
        closed_at=datetime(2026, 6, 10, tzinfo=UTC),
        awarded_contractor_id=contractor.id,
    )
    db_session.commit()

    lifetime = _list(client, admin)
    assert lifetime["items"][0]["closed_cases"] == 2
    assert lifetime["items"][0]["acquired_volume_m3_total"] == 15.0

    may = _list(
        client,
        admin,
        since="2026-05-01T00:00:00Z",
        until="2026-06-01T00:00:00Z",
    )
    assert len(may["items"]) == 1
    assert may["items"][0]["closed_cases"] == 1
    assert may["items"][0]["successful_cases"] == 1
    assert may["items"][0]["acquired_volume_m3_total"] == 10.0
    assert may["items"][0]["last_acquisition_at"].startswith("2026-05-10")

    detail = client.get(
        f"{API}/overview/contractors/{contractor.id}",
        params={"since": "2026-05-01T00:00:00Z", "until": "2026-06-01T00:00:00Z"},
        headers=auth_headers(admin),
    )
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["contractor"]["closed_cases"] == 1
    assert body["regions"][0]["closed_cases"] == 1
    assert body["count"] == 1
    assert [row["case_id"] for row in body["recent_cases"]] == [str(inside.id)]
    assert str(outside.id) not in {row["case_id"] for row in body["recent_cases"]}
