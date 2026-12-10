"""Region work queue filters and sorts (T1-15b, P1-13)."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy.orm import Session
from workflow_support import (
    NOW,
    auth_headers,
    make_case,
    make_region,
    make_user,
    queue_url,
)

from app.models.enums import Mode, OpportunityStatus

T0 = NOW - timedelta(hours=2)
T1 = NOW
T2 = NOW + timedelta(hours=2)


def _setup(session: Session):
    region = make_region(session)
    owner = make_user(session, roles=["specialist"], region_ids=[region.id])
    other = make_user(session, roles=["specialist"], region_ids=[region.id])
    session.commit()
    return region, owner, other


def _ids(response) -> list[str]:
    return [item["id"] for item in response.json()["items"]]


def _case(
    session,
    region,
    *,
    priority,
    created_at=T1,
    owner=None,
    status=OpportunityStatus.OPEN,
):
    return make_case(
        session,
        region=region,
        priority_score=priority,
        created_at=created_at,
        owner=owner,
        status=status,
    )


def test_default_sort_is_priority_desc_then_age(client, db_session: Session) -> None:
    region, owner, _other = _setup(db_session)
    low = _case(db_session, region, priority=10)
    high = _case(db_session, region, priority=90)
    middle = _case(db_session, region, priority=50)
    db_session.commit()

    response = client.get(queue_url(region), headers=auth_headers(owner))
    assert response.status_code == 200, response.text
    assert _ids(response) == [str(high.id), str(middle.id), str(low.id)]
    assert response.json()["count"] == 3
    assert response.json()["region"]["id"] == str(region.id)


def test_created_and_age_sorts(client, db_session: Session) -> None:
    region, owner, _other = _setup(db_session)
    oldest = _case(db_session, region, priority=50, created_at=T0)
    middle = _case(db_session, region, priority=50, created_at=T1)
    newest = _case(db_session, region, priority=50, created_at=T2)
    db_session.commit()

    created_desc = client.get(
        queue_url(region), params={"sort": "created_desc"}, headers=auth_headers(owner)
    )
    assert created_desc.status_code == 200, created_desc.text
    assert _ids(created_desc) == [str(newest.id), str(middle.id), str(oldest.id)]

    age_desc = client.get(
        queue_url(region), params={"sort": "age_desc"}, headers=auth_headers(owner)
    )
    assert age_desc.status_code == 200, age_desc.text
    assert _ids(age_desc) == [str(oldest.id), str(middle.id), str(newest.id)]


def test_owner_and_status_filters(client, db_session: Session) -> None:
    region, owner, other = _setup(db_session)
    owned = _case(db_session, region, priority=10, owner=owner)
    foreign = _case(db_session, region, priority=20, owner=other)
    failed = _case(
        db_session,
        region,
        priority=30,
        owner=owner,
        status=OpportunityStatus.FAILED,
    )
    db_session.commit()

    by_owner = client.get(
        queue_url(region), params={"owner_id": str(owner.id)}, headers=auth_headers(owner)
    )
    assert by_owner.status_code == 200, by_owner.text
    assert set(_ids(by_owner)) == {str(owned.id), str(failed.id)}

    by_status = client.get(
        queue_url(region),
        params={"owner_id": str(owner.id), "status": "FAILED"},
        headers=auth_headers(owner),
    )
    assert by_status.status_code == 200, by_status.text
    assert _ids(by_status) == [str(failed.id)]

    both = client.get(
        queue_url(region),
        params={"status": "IN_PROGRESS"},
        headers=auth_headers(owner),
    )
    assert both.status_code == 200, both.text
    assert both.json()["count"] == 0

    owner_queue = client.get(
        queue_url(region), params={"owner_id": str(owner.id)}, headers=auth_headers(owner)
    )
    assert owner_queue.status_code == 200, owner_queue.text
    assert str(foreign.id) not in _ids(owner_queue)


def test_priority_range_is_inclusive(client, db_session: Session) -> None:
    region, owner, _other = _setup(db_session)
    low = _case(db_session, region, priority=19.99)
    edge_low = _case(db_session, region, priority=20)
    edge_high = _case(db_session, region, priority=50)
    high = _case(db_session, region, priority=50.01)
    db_session.commit()

    response = client.get(
        queue_url(region),
        params={"priority_min": 20, "priority_max": 50},
        headers=auth_headers(owner),
    )
    assert response.status_code == 200, response.text
    assert set(_ids(response)) == {str(edge_low.id), str(edge_high.id)}
    assert str(low.id) not in _ids(response)
    assert str(high.id) not in _ids(response)

    only_min = client.get(
        queue_url(region), params={"priority_min": 50}, headers=auth_headers(owner)
    )
    assert only_min.status_code == 200, only_min.text
    assert set(_ids(only_min)) == {str(edge_high.id), str(high.id)}

    only_max = client.get(
        queue_url(region), params={"priority_max": 20}, headers=auth_headers(owner)
    )
    assert only_max.status_code == 200, only_max.text
    assert set(_ids(only_max)) == {str(low.id), str(edge_low.id)}


def test_created_window_is_inclusive_lower_and_exclusive_upper(client, db_session: Session) -> None:
    region, owner, _other = _setup(db_session)
    oldest = _case(db_session, region, priority=10, created_at=T0)
    middle = _case(db_session, region, priority=20, created_at=T1)
    newest = _case(db_session, region, priority=30, created_at=T2)
    db_session.commit()

    window = client.get(
        queue_url(region),
        params={
            "created_after": T1.isoformat(),
            "created_before": T2.isoformat(),
        },
        headers=auth_headers(owner),
    )
    assert window.status_code == 200, window.text
    assert _ids(window) == [str(middle.id)]

    at_upper = client.get(
        queue_url(region),
        params={"created_after": T2.isoformat()},
        headers=auth_headers(owner),
    )
    assert at_upper.status_code == 200, at_upper.text
    assert _ids(at_upper) == [str(newest.id)]
    assert str(oldest.id) not in _ids(at_upper)


def test_invalid_filters_are_422(client, db_session: Session) -> None:
    region, owner, _other = _setup(db_session)
    db_session.commit()
    headers = auth_headers(owner)

    invalid = [
        {"priority_min": 60, "priority_max": 40},
        {"priority_min": 101},
        {"priority_max": -1},
        {"sort": "priority_asc"},
        {"created_after": "2026-06-01T12:00:00"},
        {"created_after": T2.isoformat(), "created_before": T1.isoformat()},
    ]
    for params in invalid:
        response = client.get(queue_url(region), params=params, headers=headers)
        assert response.status_code == 422, (params, response.text)
        assert response.json()["code"] == "VALIDATION_ERROR"


def test_mode_isolation(client, db_session: Session) -> None:
    live_region = make_region(db_session, "SAM-AMZ", mode=Mode.LIVE)
    replay_region = make_region(db_session, "SAM-AMZ", mode=Mode.REPLAY)
    user = make_user(
        db_session,
        roles=["specialist"],
        region_ids=[live_region.id, replay_region.id],
    )
    live_case = make_case(db_session, region=live_region, priority_score=10)
    replay_case = make_case(db_session, region=replay_region, priority_score=99, mode=Mode.REPLAY)
    db_session.commit()

    live = client.get(f"/api/v1/regions/{live_region.id}/cases", headers=auth_headers(user))
    assert live.status_code == 200, live.text
    assert _ids(live) == [str(live_case.id)]

    replay = client.get(
        f"/api/v1/regions/{replay_region.id}/cases",
        params={"mode": "REPLAY"},
        headers=auth_headers(user),
    )
    assert replay.status_code == 200, replay.text
    assert _ids(replay) == [str(replay_case.id)]

    wrong_mode = client.get(
        f"/api/v1/regions/{live_region.id}/cases",
        params={"mode": "REPLAY"},
        headers=auth_headers(user),
    )
    assert wrong_mode.status_code == 404


def test_queue_authorization_403_and_404(client, db_session: Session) -> None:
    region, _owner, _other = _setup(db_session)
    other_region = make_region(db_session, "CHN-YUN")
    foreign = make_user(db_session, roles=["specialist"], region_ids=[other_region.id])
    global_admin = make_user(db_session, roles=["admin"], region_ids=["*"])
    db_session.commit()

    unauthenticated = client.get(queue_url(region))
    assert unauthenticated.status_code == 401

    out_of_scope = client.get(queue_url(region), headers=auth_headers(foreign))
    assert out_of_scope.status_code == 403
    assert out_of_scope.json()["code"] == "FORBIDDEN"

    # An in-scope caller asking for an unknown region gets 404, not 403.
    missing = client.get(
        f"/api/v1/regions/{uuid.uuid4()}/cases", headers=auth_headers(global_admin)
    )
    assert missing.status_code == 404
