"""REPLAY reachability for ADR-0015-shaped (LIVE-only) region scopes.

``users.region_ids`` stores only the LIVE region ids (ADR-0015 §2.1), while the
REPLAY namespace uses different UUIDs for the same operational code. Region
scope is resolved by code, so the seeded scoped users must be able to read the
REPLAY region of their own code and nothing else.
"""

from __future__ import annotations

import uuid

import pytest
from region_support import API

from app.auth.service import expand_region_scope
from app.auth.types import CurrentUser
from app.models.enums import Mode
from app.models.reference import Region
from app.regions import repository
from app.seed.loader import load_seed


@pytest.fixture()
def replay_regions(db) -> dict[str, Region]:
    """Load the checked-in dataset into the REPLAY namespace (read-only import)."""

    result = load_seed(db, mode=Mode.REPLAY)
    db.commit()
    assert result.mode is Mode.REPLAY
    return {row.code: row for row in db.query(Region).filter(Region.mode == Mode.REPLAY).all()}


def _codes(payload: list[dict]) -> list[str]:
    return [row["code"] for row in payload]


def test_live_only_user_reads_their_replay_region(
    client, make_user, login, regions, replay_regions
):
    # `make_user` always stores LIVE ids only: the exact ADR-0015 shape that
    # previously made every REPLAY region-scoped call return 403.
    make_user(username="sea", roles=("specialist",), region_codes=("SEA-ISL",))
    headers = login("sea")
    replay_sea = replay_regions["SEA-ISL"]

    listed = client.get(f"{API}/regions", params={"mode": "REPLAY"}, headers=headers)
    assert listed.status_code == 200, listed.text
    assert _codes(listed.json()) == ["SEA-ISL"]
    assert [row["id"] for row in listed.json()] == [str(replay_sea.id)]

    detail = client.get(
        f"{API}/regions/{replay_sea.id}",
        params={"mode": "REPLAY"},
        headers=headers,
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["mode"] == "REPLAY"

    points = client.get(
        f"{API}/regions/{replay_sea.id}/points",
        params={"mode": "REPLAY"},
        headers=headers,
    )
    assert points.status_code == 200, points.text


def test_live_only_user_cannot_reach_another_code_in_either_mode(
    client, make_user, login, regions, replay_regions
):
    make_user(username="sea", roles=("specialist",), region_codes=("SEA-ISL",))
    headers = login("sea")
    latam_live = regions["LAT-GULF"]
    latam_replay = replay_regions["LAT-GULF"]

    replay_list = client.get(f"{API}/regions", params={"mode": "REPLAY"}, headers=headers)
    live_list = client.get(f"{API}/regions", headers=headers)
    assert replay_list.status_code == 200
    assert live_list.status_code == 200
    assert _codes(replay_list.json()) == ["SEA-ISL"]
    assert _codes(live_list.json()) == ["SEA-ISL"]

    live_denied = client.get(
        f"{API}/regions/{latam_live.id}", params={"mode": "LIVE"}, headers=headers
    )
    replay_denied = client.get(
        f"{API}/regions/{latam_replay.id}",
        params={"mode": "REPLAY"},
        headers=headers,
    )
    assert live_denied.status_code == 403
    assert replay_denied.status_code == 403
    assert live_denied.json()["code"] == "FORBIDDEN"


def test_empty_scope_returns_no_region_in_either_mode(client, make_user, login, replay_regions):
    make_user(username="none", roles=("specialist",), region_codes=())
    headers = login("none")

    for mode in ("LIVE", "REPLAY"):
        response = client.get(f"{API}/regions", params={"mode": mode}, headers=headers)
        assert response.status_code == 200, response.text
        assert response.json() == []


def test_region_repository_reads_replay_region_for_live_only_scope(db, regions, replay_regions):
    # Build the principal exactly as resolution does: stored LIVE id expanded
    # by operational code. This is the repository/service path that failed.
    scope = expand_region_scope(db, [str(regions["SEA-ISL"].id)])
    user = CurrentUser(
        id=uuid.uuid4(),
        username="live-only",
        display_name="Live Only",
        roles=("specialist",),
        region_ids=tuple(scope),
    )

    assert {row.code for row in repository.list_regions(db, user, Mode.REPLAY)} == {"SEA-ISL"}
    assert {row.code for row in repository.list_regions(db, user, Mode.LIVE)} == {"SEA-ISL"}
