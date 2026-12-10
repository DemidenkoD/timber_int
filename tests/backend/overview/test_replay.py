"""LIVE and REPLAY never mix in the overview reads (C-04, AC-17)."""

from __future__ import annotations

import pytest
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

from app.core.settings import get_settings
from app.models.enums import Mode

AS_OF = "2026-05-15T00:00:00Z"


def _setup(db_session: Session):
    live_region = make_region(db_session, "AAA", mode=Mode.LIVE)
    replay_region = make_region(db_session, "AAA", mode=Mode.REPLAY)
    species = make_species(db_session, "Alpha beta")
    admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    live_stock = make_stockpile(db_session, species=species, mode=Mode.LIVE, desired_m3=10)
    replay_stock = make_stockpile(db_session, species=species, mode=Mode.REPLAY, desired_m3=7)
    make_case(db_session, region=live_region, mode=Mode.LIVE)
    make_case(db_session, region=replay_region, mode=Mode.REPLAY)
    db_session.commit()
    return live_region, replay_region, admin, live_stock, replay_stock


def test_stock_block_is_mode_isolated(client, db_session: Session, replay_clock) -> None:
    _live_region, _replay_region, admin, live_stock, replay_stock = _setup(db_session)

    live = client.get(
        f"{API}/overview/overview",
        params={"mode": "LIVE", "as_of": AS_OF},
        headers=auth_headers(admin),
    )
    replay = client.get(
        f"{API}/overview/overview",
        params={"mode": "REPLAY"},
        headers=auth_headers(admin),
    )
    assert live.status_code == 200, live.text
    assert replay.status_code == 200, replay.text
    assert live.json()["stock"]["desired_m3"] == float(live_stock.desired_m3)
    assert replay.json()["stock"]["desired_m3"] == float(replay_stock.desired_m3)
    assert live.json()["stock"]["desired_m3"] != replay.json()["stock"]["desired_m3"]
    # The envelope is stamped from the same scenario clock, never the wall clock.
    assert replay.json()["generated_at"].startswith("2026-05-15T12:00:00")


def test_case_rows_are_mode_isolated(client, db_session: Session, replay_clock) -> None:
    _live_region, _replay_region, admin, _live_stock, _replay_stock = _setup(db_session)

    live = client.get(
        f"{API}/overview/cases",
        params={"mode": "LIVE"},
        headers=auth_headers(admin),
    )
    replay = client.get(
        f"{API}/overview/cases",
        params={"mode": "REPLAY"},
        headers=auth_headers(admin),
    )
    assert live.status_code == 200 and replay.status_code == 200
    assert live.json()["total"] == 1
    assert replay.json()["total"] == 1
    assert live.json()["items"][0]["case_id"] != replay.json()["items"][0]["case_id"]


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/overview/overview", {}),
        ("/overview/regions", {}),
        ("/overview/cases", {}),
        ("/overview/contractors", {}),
        # A requested window resolves the clock before the contractor lookup, so
        # an unknown id reports the configuration failure rather than a 404.
        (
            "/overview/contractors/00000000-0000-0000-0000-000000000000",
            {"since": "2026-01-01T00:00:00Z"},
        ),
    ],
)
def test_every_overview_read_refuses_replay_without_a_clock(
    client, db_session: Session, monkeypatch, path: str, params: dict[str, str]
) -> None:
    """Every envelope is stamped from the scenario clock (NB-4)."""

    _live_region, _replay_region, admin, _live_stock, _replay_stock = _setup(db_session)
    monkeypatch.delenv("REPLAY_NOW", raising=False)
    get_settings.cache_clear()
    try:
        response = client.get(
            f"{API}{path}",
            params={"mode": "REPLAY", **params},
            headers=auth_headers(admin),
        )
    finally:
        get_settings.cache_clear()

    assert response.status_code == 409, response.text
    assert response.json()["code"] == "REPLAY_DISABLED"


def test_replay_reports_the_generation_clock(client, db_session: Session, replay_clock) -> None:
    """A REPLAY document stamped with wall time would not be reproducible."""

    _live_region, _replay_region, admin, _live_stock, _replay_stock = _setup(db_session)

    response = client.get(
        f"{API}/overview/overview",
        params={"mode": "REPLAY", "as_of": AS_OF},
        headers=auth_headers(admin),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stock"]["species_count"] == 1
    assert body["generated_at"].startswith("2026-05-15T12:00:00")
