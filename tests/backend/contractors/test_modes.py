"""LIVE/REPLAY isolation on contractor reads (C-04, D-35).

The frozen contract accepts ``mode`` (default ``LIVE``) on the region-scoped
contractor directory; the detail read accepts it too so a REPLAY record is never
unreachable. Mutations stay LIVE-only.
"""

from __future__ import annotations

from contractors_support import (
    API,
    audit_rows,
    auth_headers,
    make_contractor,
    make_region,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import ApprovalStatus, CoverageLevel, Mode


class Fixture:
    """Small holder so each test can pick only the rows it needs."""

    def __init__(self, session: Session) -> None:
        self.live_region = make_region(session, "SEA-ISL", mode=Mode.LIVE)
        self.replay_region = make_region(session, "SEA-ISL", mode=Mode.REPLAY)
        self.manager = make_user(session, roles=["manager"], region_ids=["*"])
        self.live_specialist = make_user(
            session, roles=["specialist"], region_ids=[self.live_region.id]
        )
        self.live = make_contractor(
            session,
            name="Live Strait Salvage",
            status=ApprovalStatus.APPROVED,
            coverage=[(self.live_region, CoverageLevel.PRIMARY)],
            capabilities=["SALVAGE"],
            mode=Mode.LIVE,
        )
        self.replay = make_contractor(
            session,
            name="Replay Strait Salvage",
            status=ApprovalStatus.APPROVED,
            coverage=[(self.replay_region, CoverageLevel.PRIMARY)],
            capabilities=["SALVAGE"],
            mode=Mode.REPLAY,
        )
        session.commit()


def _setup(session: Session) -> Fixture:
    return Fixture(session)


def test_replay_query_returns_only_replay_contractors(client, db_session: Session) -> None:
    data = _setup(db_session)

    response = client.get(
        f"{API}/regions/{data.replay_region.id}/contractors",
        params={"mode": "REPLAY"},
        headers=auth_headers(data.manager),
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["name"] for item in items] == ["Replay Strait Salvage"]
    assert items[0]["id"] == str(data.replay.id)


def test_live_query_and_default_return_only_live_contractors(client, db_session: Session) -> None:
    data = _setup(db_session)
    headers = auth_headers(data.manager)

    explicit = client.get(
        f"{API}/regions/{data.live_region.id}/contractors",
        params={"mode": "LIVE"},
        headers=headers,
    )
    default = client.get(f"{API}/regions/{data.live_region.id}/contractors", headers=headers)

    for response in (explicit, default):
        assert response.status_code == 200, response.text
        assert [item["name"] for item in response.json()["items"]] == ["Live Strait Salvage"]
        assert "Replay Strait Salvage" not in response.text
        assert str(data.live.id) in response.text


def test_live_region_id_does_not_resolve_in_replay(client, db_session: Session) -> None:
    data = _setup(db_session)

    response = client.get(
        f"{API}/regions/{data.live_region.id}/contractors",
        params={"mode": "REPLAY"},
        headers=auth_headers(data.manager),
    )
    assert response.status_code == 404


def test_replay_contractor_is_hidden_from_live_queries(client, db_session: Session) -> None:
    data = _setup(db_session)
    headers = auth_headers(data.manager)

    # Default and explicit LIVE detail both hide the REPLAY row.
    for params in ({}, {"mode": "LIVE"}):
        response = client.get(
            f"{API}/contractors/{data.replay.id}",
            params=params,
            headers=headers,
        )
        assert response.status_code == 404
        assert "Replay Strait Salvage" not in response.text

    # D-53: a principal scoped to a LIVE region id is accepted in the REPLAY
    # namespace for the same region *code*, so the specialist can read it when
    # they explicitly ask for REPLAY. The row is still not visible by default.
    visible = client.get(
        f"{API}/contractors/{data.replay.id}",
        params={"mode": "REPLAY"},
        headers=auth_headers(data.live_specialist),
    )
    assert visible.status_code == 200
    assert "Replay Strait Salvage" in visible.text


def test_replay_detail_shows_replay_coverage(client, db_session: Session) -> None:
    data = _setup(db_session)

    response = client.get(
        f"{API}/contractors/{data.replay.id}",
        params={"mode": "REPLAY"},
        headers=auth_headers(data.manager),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == "Replay Strait Salvage"
    assert [item["coverage_level"] for item in body["coverage"]] == ["PRIMARY"]
    assert body["coverage"][0]["region_code"] == "SEA-ISL"


def test_mutations_stay_live_only(client, db_session: Session) -> None:
    data = _setup(db_session)
    headers = auth_headers(data.manager)

    patched = client.patch(
        f"{API}/contractors/{data.replay.id}",
        json={"notes": "should not reach replay"},
        headers=headers,
    )
    assert patched.status_code == 404

    contacted = client.post(
        f"{API}/contractors/{data.replay.id}/contacts",
        json={"channel": "PHONE", "summary": "should not reach replay"},
        headers=headers,
    )
    assert contacted.status_code == 404

    db_session.refresh(data.replay)
    assert data.replay.notes != "should not reach replay"
    assert audit_rows(db_session, data.replay.id) == []
