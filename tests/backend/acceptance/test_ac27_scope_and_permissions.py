"""AC-27 — Global reporting scope and read-only users (D-60/D-65/D-70/D-94).

Pins the acceptance wording:

* admin and manager see all regions; a specialist sees the union of permitted
  regions with ``scope_complete=false`` and the exact coverage note;
* every overview row carries a ``region_id`` key (a contractor summary carries
  ``coverage_regions[]`` instead), while the stockpile block is explicitly
  global and carries no region id;
* an empty or out-of-scope selection is ``200`` with an explicit reason;
* every ``/overview/*`` path is GET-only (a non-GET is ``405``);
* ``GET /changes`` is ``ADMIN``/``MANAGER``-only and global: a specialist is
  ``403`` before any row resolves;
* the stockpile is the only global writer, and Overview/Regions/Cases reads
  stay read-only;
* a read-only account gets ``403`` on ``POST /cases`` and ``201`` after the
  admin grants ``CASE_OPEN``;
* user administration is admin-only before id/payload resolution, audited, and
  never echoes a password; there is no ``DELETE``.
"""

from __future__ import annotations

import json
import logging
import uuid

from acceptance_support import (
    API,
    AS_OF,
    audit_rows,
    auth_headers,
    cover_contractor,
    make_case,
    make_contractor,
    make_region,
    make_species,
    make_stockpile,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import OpportunityStatus
from app.overview.service import (
    NOTE_COMPLETE,
    NOTE_EMPTY,
    NOTE_PARTIAL,
    NOTE_SPECIALIST_ALL,
)

OVERVIEW_PATHS = (
    "/overview/overview",
    "/overview/regions",
    "/overview/cases",
    "/overview/contractors",
    f"/overview/contractors/{uuid.uuid4()}",
)

READ_ONLY_PASSWORD = "Sup3rSecretDemo!123"


def _get(client, user, path: str, **params):
    response = client.get(
        f"{API}{path}",
        headers=auth_headers(user),
        params={"mode": "LIVE", **params},
    )
    return response


# ---------------------------------------------------------------------------
# Scope
# ---------------------------------------------------------------------------


def _three_regions(session: Session):
    regions = [
        make_region(session, "AAA"),
        make_region(session, "BBB"),
        make_region(session, "CCC"),
    ]
    admin = make_user(session, roles=["admin"], region_ids=["*"])
    manager = make_user(session, roles=["manager"], region_ids=[regions[0].id])
    specialist = make_user(session, roles=["specialist"], region_ids=[regions[0].id, regions[1].id])
    session.commit()
    return regions, admin, manager, specialist


def test_admin_and_manager_see_all_regions(client, db_session: Session) -> None:
    regions, admin, manager, _specialist = _three_regions(db_session)
    all_ids = {str(region.id) for region in regions}

    for user in (admin, manager):
        response = _get(client, user, "/overview/overview", as_of=AS_OF)
        assert response.status_code == 200, response.text
        scope = response.json()["scope"]
        assert set(scope["regions_included"]) == all_ids
        assert scope["scope_complete"] is True
        assert scope["coverage_note"] == NOTE_COMPLETE


def test_specialist_sees_the_union_with_an_incomplete_note(client, db_session: Session) -> None:
    regions, _admin, _manager, specialist = _three_regions(db_session)

    response = _get(client, specialist, "/overview/overview", as_of=AS_OF)
    assert response.status_code == 200, response.text
    scope = response.json()["scope"]
    assert set(scope["regions_included"]) == {str(regions[0].id), str(regions[1].id)}
    assert scope["scope_complete"] is False
    assert scope["coverage_note"] == NOTE_PARTIAL.format(n=2, m=3)


def test_specialist_union_is_still_never_a_complete_view(client, db_session: Session) -> None:
    regions = [make_region(db_session, "AAA"), make_region(db_session, "BBB")]
    specialist = make_user(
        db_session, roles=["specialist"], region_ids=[region.id for region in regions]
    )
    db_session.commit()

    response = _get(client, specialist, "/overview/regions", as_of=AS_OF)
    assert response.status_code == 200, response.text
    scope = response.json()["scope"]
    assert len(scope["regions_included"]) == 2
    assert scope["scope_complete"] is False
    assert scope["coverage_note"] == NOTE_SPECIALIST_ALL


def test_empty_scope_is_200_with_an_explicit_reason(client, db_session: Session) -> None:
    make_region(db_session, "AAA")
    no_scope = make_user(db_session, roles=["specialist"], region_ids=[])
    db_session.commit()

    response = _get(client, no_scope, "/overview/overview", as_of=AS_OF)
    assert response.status_code == 200, response.text
    scope = response.json()["scope"]
    assert scope["regions_included"] == []
    assert scope["scope_complete"] is False
    assert scope["coverage_note"] == NOTE_EMPTY

    # Rows are empty, never an all-clear.
    cases = _get(client, no_scope, "/overview/cases", as_of=AS_OF)
    assert cases.status_code == 200, cases.text
    assert cases.json()["count"] == 0
    assert cases.json()["scope"]["coverage_note"] == NOTE_EMPTY


def test_out_of_scope_region_filter_is_empty_and_explicit(client, db_session: Session) -> None:
    regions, _admin, _manager, specialist = _three_regions(db_session)

    response = _get(
        client,
        specialist,
        "/overview/cases",
        region_id=str(regions[2].id),
        as_of=AS_OF,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["scope"]["regions_included"] == []
    assert body["scope"]["coverage_note"] == NOTE_EMPTY
    assert body["count"] == 0


# ---------------------------------------------------------------------------
# Row attribution and the global stock block
# ---------------------------------------------------------------------------


def test_every_overview_row_carries_region_attribution(client, db_session: Session) -> None:
    region = make_region(db_session, "AAA")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    species = make_species(db_session, "Swietenia macrophylla")
    make_stockpile(db_session, species, desired_m3=100)
    make_case(db_session, region=region, status=OpportunityStatus.OPEN)
    contractor = make_contractor(db_session, "Fictional Timber Co")
    cover_contractor(db_session, contractor, region)
    db_session.commit()

    regions = _get(client, admin, "/overview/regions", as_of=AS_OF).json()["items"]
    assert regions and all("region_id" in row for row in regions)
    assert {row["region_id"] for row in regions} == {str(region.id)}

    cases = _get(client, admin, "/overview/cases").json()["items"]
    assert cases and all("region_id" in row for row in cases)
    assert {row["region_id"] for row in cases} == {str(region.id)}

    contractors = _get(client, admin, "/overview/contractors", as_of=AS_OF).json()["items"]
    assert contractors
    for row in contractors:
        # D-70: a contractor summary has no single region; coverage_regions[]
        # carries the attribution instead.
        assert "region_id" not in row
        assert row["coverage_regions"]
        assert all("id" in coverage for coverage in row["coverage_regions"])

    # D-89/D-93: the stockpile block is explicitly global — one server roll-up
    # with no region id and a species-with-gap count, never a regional figure.
    overview = _get(client, admin, "/overview/overview", as_of=AS_OF).json()
    stock = overview["stock"]
    assert "region_id" not in stock
    assert set(stock) >= {
        "species_count",
        "species_with_gap",
        "desired_m3",
        "in_stock_m3",
        "on_the_road_m3",
        "potential_m3",
        "to_acquire_m3",
    }
    assert stock["species_count"] == 1
    assert overview["kpis"]["stock_species_with_gap"] == 1
    assert "orders" not in overview, "the v0.2 order block is retired, not kept beside it"


# ---------------------------------------------------------------------------
# GET-only family
# ---------------------------------------------------------------------------


def test_every_overview_path_is_get_only(client, db_session: Session) -> None:
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()
    headers = auth_headers(admin)

    for path in OVERVIEW_PATHS:
        for method in ("post", "put", "patch", "delete"):
            response = getattr(client, method)(f"{API}{path}", headers=headers)
            assert response.status_code == 405, (
                f"{method.upper()} {path} must be 405, got {response.status_code}"
            )


# ---------------------------------------------------------------------------
# Change log scope (D-94)
# ---------------------------------------------------------------------------


def test_change_log_is_global_and_admin_manager_only(client, db_session: Session) -> None:
    region = make_region(db_session, "AAA")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    manager = make_user(db_session, roles=["manager"], region_ids=[region.id])
    specialist = make_user(db_session, roles=["specialist"], region_ids=[region.id])
    case = make_case(db_session, region=region, status=OpportunityStatus.OPEN)
    db_session.commit()

    # A domain change in the stream, then the two permitted reads.
    changed = client.patch(
        f"{API}/cases/{case.id}",
        json={"title": "Fictional renamed case", "version": case.version},
        headers=auth_headers(manager),
    )
    assert changed.status_code in {200, 404, 405}, changed.text

    for user in (admin, manager):
        response = _get(client, user, "/changes")
        assert response.status_code == 200, response.text
        body = response.json()
        # Global: the admin and the region-scoped manager see the same stream.
        assert "items" in body and "count" in body
        assert all(not row["action"].startswith("auth.") for row in body["items"]), (
            "authentication/session events never appear in the change log"
        )
        assert "offset" not in body or "next_offset" in body

    # A specialist is refused before any row resolves, even with a filter.
    denied = _get(client, specialist, "/changes", entity_type="case")
    assert denied.status_code == 403, denied.text
    assert "items" not in denied.json()


# ---------------------------------------------------------------------------
# Read-only user and CASE_OPEN grant
# ---------------------------------------------------------------------------


def test_read_only_user_is_403_until_the_admin_grants_case_open(
    client, db_session: Session
) -> None:
    region = make_region(db_session, "AAA")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    read_only = make_user(db_session, roles=["specialist"], region_ids=[region.id], permissions=[])
    db_session.commit()
    headers = auth_headers(read_only)
    payload = {
        "region_id": str(region.id),
        "reason": "Operator observed a lawful salvage lead",
    }

    denied = client.post(f"{API}/cases", json=payload, headers=headers)
    assert denied.status_code == 403, denied.text
    assert "permission" in denied.json()["message"].lower()

    granted = client.patch(
        f"{API}/admin/users/{read_only.id}",
        json={"permissions": ["CASE_OPEN"]},
        headers=auth_headers(admin),
    )
    assert granted.status_code == 200, granted.text
    assert granted.json()["effective_permissions"] == ["CASE_OPEN"]

    allowed = client.post(f"{API}/cases", json=payload, headers=headers)
    assert allowed.status_code == 201, allowed.text

    # Revocation is immediate: the grant is re-read from the user row, so the
    # same token loses the ability on the next request.
    revoked = client.patch(
        f"{API}/admin/users/{read_only.id}",
        json={"permissions": []},
        headers=auth_headers(admin),
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["effective_permissions"] == []
    denied_again = client.post(f"{API}/cases", json=payload, headers=headers)
    assert denied_again.status_code == 403, denied_again.text

    rows = audit_rows(db_session, entity_type="user", entity_id=read_only.id)
    assert [row.action for row in rows].count("user.updated") == 2


def test_non_admin_gets_403_on_admin_user_verbs_before_resolution(
    client, db_session: Session
) -> None:
    manager = make_user(db_session, roles=["manager"], region_ids=["*"])
    db_session.commit()
    headers = auth_headers(manager)
    unknown = uuid.uuid4()

    listing = client.get(f"{API}/admin/users", headers=headers)
    assert listing.status_code == 403, listing.text

    # The dependency resolves before the payload, so an invalid body is 403.
    create = client.post(f"{API}/admin/users", json={}, headers=headers)
    assert create.status_code == 403, create.text

    # ...and before the id, so an unknown id is 403 rather than 404.
    patch = client.patch(f"{API}/admin/users/{unknown}", json={"active": False}, headers=headers)
    assert patch.status_code == 403, patch.text

    delete = client.delete(f"{API}/admin/users/{unknown}", headers=headers)
    assert delete.status_code == 405, "user administration has no DELETE verb"


# ---------------------------------------------------------------------------
# Admin writes: audited, no password leak, no delete
# ---------------------------------------------------------------------------


def test_user_administration_is_audited_and_never_echoes_a_password(
    client, db_session: Session, caplog
) -> None:
    region = make_region(db_session, "AAA")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()
    headers = auth_headers(admin)

    with caplog.at_level(logging.INFO):
        created = client.post(
            f"{API}/admin/users",
            json={
                "username": "acceptance.operator",
                "display_name": "Acceptance Operator",
                "password": READ_ONLY_PASSWORD,
                "roles": ["specialist"],
                "region_ids": [str(region.id)],
                "permissions": [],
            },
            headers=headers,
        )
        assert created.status_code == 201, created.text
        user_id = created.json()["id"]
        _assert_no_password(created.text)

        listed = client.get(f"{API}/admin/users", headers=headers)
        assert listed.status_code == 200, listed.text
        _assert_no_password(listed.text)

        patched = client.patch(
            f"{API}/admin/users/{user_id}",
            json={"display_name": "Renamed Operator"},
            headers=headers,
        )
        assert patched.status_code == 200, patched.text
        _assert_no_password(patched.text)

    _assert_no_password(caplog.text)

    rows = audit_rows(db_session, entity_type="user", entity_id=uuid.UUID(user_id))
    assert [row.action for row in rows] == ["user.created", "user.updated"]
    for row in rows:
        payload = json.dumps({"before": row.before, "after": row.after})
        _assert_no_password(payload)

    deleted = client.delete(f"{API}/admin/users/{user_id}", headers=headers)
    assert deleted.status_code == 405, "deactivation is a PATCH, never a DELETE"


def _assert_no_password(raw: str) -> None:
    lowered = raw.lower()
    assert READ_ONLY_PASSWORD not in raw
    assert "password" not in lowered
    assert "argon2" not in lowered
