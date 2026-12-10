"""D-60 scope semantics and the read-only contract (AC-27)."""

from __future__ import annotations

import pytest
from overview_support import API, auth_headers, make_region, make_user
from sqlalchemy.orm import Session

from app.overview.service import (
    NOTE_COMPLETE,
    NOTE_EMPTY,
    NOTE_PARTIAL,
    NOTE_SPECIALIST_ALL,
)


def _scope(body: dict) -> dict:
    return body["scope"]


@pytest.fixture()
def two_regions(db_session: Session):
    return (
        make_region(db_session, "AAA"),
        make_region(db_session, "BBB"),
    )


def test_admin_sees_all_regions(client, db_session: Session, two_regions) -> None:
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()

    response = client.get(f"{API}/overview/overview", headers=auth_headers(admin))
    assert response.status_code == 200, response.text
    scope = _scope(response.json())
    assert set(scope["regions_included"]) == {
        str(two_regions[0].id),
        str(two_regions[1].id),
    }
    assert scope["scope_complete"] is True
    assert scope["coverage_note"] == NOTE_COMPLETE


def test_manager_sees_all_regions(client, db_session: Session, two_regions) -> None:
    manager = make_user(
        db_session,
        roles=["manager"],
        region_ids=[region.id for region in two_regions],
    )
    db_session.commit()

    response = client.get(f"{API}/overview/regions", headers=auth_headers(manager))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 2
    assert body["scope"]["scope_complete"] is True
    assert body["scope"]["coverage_note"] == NOTE_COMPLETE
    # Ordered by region code.
    assert [row["region_code"] for row in body["items"]] == ["AAA", "BBB"]


def test_manager_receives_the_whole_portfolio_regardless_of_assigned_ids(
    client, db_session: Session, two_regions
) -> None:
    """D-60/AC-27: the global tab is "A" for a manager, not operational scope."""

    manager = make_user(
        db_session,
        roles=["manager"],
        region_ids=[two_regions[0].id],
    )
    db_session.commit()

    response = client.get(f"{API}/overview/regions", headers=auth_headers(manager))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 2
    assert body["scope"]["scope_complete"] is True
    assert body["scope"]["coverage_note"] == NOTE_COMPLETE


def test_specialist_union_is_incomplete(client, db_session: Session, two_regions) -> None:
    specialist = make_user(
        db_session,
        roles=["specialist"],
        region_ids=[two_regions[0].id],
    )
    db_session.commit()

    response = client.get(f"{API}/overview/regions", headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["scope"]["regions_included"] == [str(two_regions[0].id)]
    assert body["scope"]["scope_complete"] is False
    assert body["scope"]["coverage_note"] == NOTE_PARTIAL.format(n=1, m=2)


def test_specialist_covering_every_region_is_still_not_complete(
    client, db_session: Session, two_regions
) -> None:
    specialist = make_user(
        db_session,
        roles=["specialist"],
        region_ids=[region.id for region in two_regions],
    )
    db_session.commit()

    response = client.get(f"{API}/overview/overview", headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    scope = _scope(response.json())
    assert len(scope["regions_included"]) == 2
    assert scope["scope_complete"] is False
    assert scope["coverage_note"] == NOTE_SPECIALIST_ALL


def test_empty_scope_is_explicit_for_every_endpoint(
    client, db_session: Session, two_regions
) -> None:
    empty = make_user(db_session, roles=["specialist"], region_ids=[])
    db_session.commit()
    headers = auth_headers(empty)

    for path in (
        "/overview/overview",
        "/overview/regions",
        "/overview/cases",
        "/overview/contractors",
    ):
        response = client.get(f"{API}{path}", headers=headers)
        assert response.status_code == 200, (path, response.text)
        body = response.json()
        assert body["scope"]["regions_included"] == []
        assert body["scope"]["scope_complete"] is False
        assert body["scope"]["coverage_note"] == NOTE_EMPTY
        if "items" in body:
            assert body["items"] == []

    overview = client.get(f"{API}/overview/overview", headers=headers).json()
    # The stock block is global by definition and stays populated; no period
    # totals and no regional quantities exist.
    assert overview["stock"]["species_count"] == 0
    assert "periods" not in overview


def test_out_of_scope_region_filter_is_empty_200_not_403(
    client, db_session: Session, two_regions
) -> None:
    specialist = make_user(db_session, roles=["specialist"], region_ids=[two_regions[0].id])
    db_session.commit()

    response = client.get(
        f"{API}/overview/regions",
        params={"region_id": str(two_regions[1].id)},
        headers=auth_headers(specialist),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["items"] == []
    assert body["scope"]["regions_included"] == []
    assert body["scope"]["coverage_note"] == NOTE_EMPTY


def test_malformed_region_filter_is_422(client, db_session: Session, two_regions) -> None:
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()
    response = client.get(
        f"{API}/overview/regions",
        params={"region_id": "not-a-uuid"},
        headers=auth_headers(admin),
    )
    assert response.status_code == 422, response.text


def test_caller_without_reporting_role_is_403(client, db_session: Session, two_regions) -> None:
    viewer = make_user(db_session, roles=[], region_ids=["*"])
    db_session.commit()
    response = client.get(f"{API}/overview/overview", headers=auth_headers(viewer))
    assert response.status_code == 403, response.text


def test_unauthenticated_is_401(client, two_regions) -> None:
    response = client.get(f"{API}/overview/overview")
    assert response.status_code == 401


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_no_write_verb_under_overview(client, db_session: Session, method) -> None:
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()
    response = getattr(client, method)(f"{API}/overview/overview", headers=auth_headers(admin))
    assert response.status_code == 405, response.text
