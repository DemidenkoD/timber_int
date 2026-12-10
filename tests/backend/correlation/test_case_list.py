"""Region-scoped case queue: 403/404, mode isolation, status filter (D-34/D-35)."""

from __future__ import annotations

import uuid

from correlation_support import (
    API,
    auth_headers,
    make_case,
    make_region,
    make_user,
)
from sqlalchemy.orm import Session

from app.models.enums import Mode, OpportunityStatus


def _fixture(session: Session):
    region = make_region(session, "SAM-AMZ")
    other = make_region(session, "LAT-GULF")
    specialist = make_user(session, roles=["specialist"], region_ids=[region.id])
    manager = make_user(session, roles=["manager"], region_ids=["*"])

    detected = make_case(
        session,
        region=region,
        dedup_key="d" * 64,
        case_key="SAM-AMZ-CASE-A",
    )
    closed = make_case(
        session,
        region=region,
        dedup_key="e" * 64,
        case_key="SAM-AMZ-CASE-B",
        status=OpportunityStatus.CLOSED,
    )
    make_case(
        session,
        region=other,
        dedup_key="f" * 64,
        case_key="LAT-GULF-CASE-C",
    )
    replay_region = make_region(session, "SAM-AMZ", mode=Mode.REPLAY)
    replay_case = make_case(
        session,
        region=replay_region,
        dedup_key="g" * 64,
        case_key="SAM-AMZ-REPLAY-CASE",
        mode=Mode.REPLAY,
    )
    session.commit()
    return region, other, replay_region, specialist, manager, detected, closed, replay_case


def test_list_returns_the_contract_shape(client, db_session: Session) -> None:
    region, _other, _replay_region, specialist, *_rest = _fixture(db_session)

    response = client.get(f"{API}/regions/{region.id}/cases", headers=auth_headers(specialist))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["region"]["code"] == "SAM-AMZ"
    assert body["count"] == 2
    item = body["items"][0]
    assert {
        "id",
        "case_key",
        "status",
        "region_id",
        "owner_id",
        "priority_score",
        "priority_components",
        "confidence",
        "human_severity_override",
        "human_severity_override_raw",
        "severity_override_reason",
        "severity_override_by",
        "severity_override_at",
        "acquired_volume_m3",
        "effort_hours",
        "closed_at",
        "closure_reason",
        "version",
        "mode",
    } <= set(item)
    assert item["priority_components"] is None
    assert item["version"] == 1
    assert {entry["status"] for entry in body["items"]} == {"OPEN", "CLOSED"}


def test_status_filter_is_applied(client, db_session: Session) -> None:
    region, _other, _replay_region, specialist, *_rest = _fixture(db_session)

    response = client.get(
        f"{API}/regions/{region.id}/cases",
        params={"status": "CLOSED"},
        headers=auth_headers(specialist),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 1
    assert body["items"][0]["status"] == "CLOSED"


def test_replay_list_only_returns_replay_cases(client, db_session: Session) -> None:
    _region, _other, replay_region, _specialist, manager, *_rest = _fixture(db_session)

    response = client.get(
        f"{API}/regions/{replay_region.id}/cases",
        params={"mode": "REPLAY"},
        headers=auth_headers(manager),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 1
    assert body["items"][0]["mode"] == "REPLAY"
    assert body["items"][0]["case_key"] == "SAM-AMZ-REPLAY-CASE"


def test_default_mode_never_sees_replay(client, db_session: Session) -> None:
    region, _other, replay_region, _specialist, manager, *_rest = _fixture(db_session)

    response = client.get(f"{API}/regions/{region.id}/cases", headers=auth_headers(manager))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 2
    assert all(item["mode"] == "LIVE" for item in body["items"])
    assert "SAM-AMZ-REPLAY-CASE" not in {item["case_key"] for item in body["items"]}

    # A REPLAY region row is invisible without the REPLAY mode (D-35, C-04).
    hidden = client.get(f"{API}/regions/{replay_region.id}/cases", headers=auth_headers(manager))
    assert hidden.status_code == 404


def test_out_of_scope_region_is_forbidden(client, db_session: Session) -> None:
    _region, other, _replay_region, specialist, *_rest = _fixture(db_session)

    response = client.get(f"{API}/regions/{other.id}/cases", headers=auth_headers(specialist))
    assert response.status_code == 403, response.text


def test_unknown_region_is_not_found(client, db_session: Session) -> None:
    _region, _other, _replay_region, _specialist, manager, *_rest = _fixture(db_session)

    response = client.get(f"{API}/regions/{uuid.uuid4()}/cases", headers=auth_headers(manager))
    assert response.status_code == 404, response.text


def test_anonymous_request_is_unauthorized(client, db_session: Session) -> None:
    region, *_rest = _fixture(db_session)
    response = client.get(f"{API}/regions/{region.id}/cases")
    assert response.status_code == 401


def test_outcome_group_filter_is_derived_server_side(client, db_session: Session) -> None:
    """D-64: ``ongoing``/``success``/``failed`` are derived, never stored."""

    region, _other, _replay_region, _specialist, manager, detected, closed, *_rest = _fixture(
        db_session
    )
    successful = make_case(
        db_session,
        region=region,
        dedup_key="h" * 64,
        case_key="SAM-AMZ-CASE-D",
        status=OpportunityStatus.CLOSED,
    )
    successful.acquired_volume_m3 = 10
    db_session.commit()

    def _keys(group: str | None):
        params = {} if group is None else {"outcome_group": group}
        response = client.get(
            f"{API}/regions/{region.id}/cases",
            params=params,
            headers=auth_headers(manager),
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["count"] == len(body["items"])
        return {item["case_key"] for item in body["items"]}

    ongoing = _keys("ongoing")
    assert ongoing == {detected.case_key}
    assert _keys("success") == {successful.case_key}
    assert _keys("failed") == {closed.case_key}
    # No group still returns every case, and each row carries its derived group.
    response = client.get(f"{API}/regions/{region.id}/cases", headers=auth_headers(manager))
    outcome_by_key = {item["case_key"]: item["outcome"] for item in response.json()["items"]}
    assert outcome_by_key == {
        detected.case_key: "ONGOING",
        closed.case_key: "FAILED",
        successful.case_key: "SUCCESS",
    }

    invalid = client.get(
        f"{API}/regions/{region.id}/cases",
        params={"outcome_group": "maybe"},
        headers=auth_headers(manager),
    )
    assert invalid.status_code == 422
