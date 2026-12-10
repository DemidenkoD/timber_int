"""Filtering, mode isolation and fact-type separation (BR-01, BR-10, ALERTS-01)."""

from __future__ import annotations

from datetime import timedelta

from alerts_support import API, NOW, add_internal_alert, add_official_alert

from app.models.enums import WarningStatus


def _get(client, headers, region_id, params=None):
    return client.get(f"{API}/regions/{region_id}/alerts", headers=headers, params=params)


def _ids(payload: dict) -> list[str]:
    return [item["id"] for item in payload["items"]]


def test_single_status_filter(client, admin_headers, db, dataset):
    active = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW,
        status=WarningStatus.ACTIVE,
    )
    add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW - timedelta(hours=1),
        status=WarningStatus.CANCELLED,
    )
    db.commit()

    response = _get(client, admin_headers, dataset.live_region.id, {"status": "ACTIVE"})

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["count"] == 1
    assert _ids(payload) == [str(active.id)]
    assert payload["items"][0]["status"] == "ACTIVE"


def test_repeatable_status_filter(client, admin_headers, db, dataset):
    active = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW,
        status=WarningStatus.ACTIVE,
    )
    updated = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW - timedelta(hours=1),
        status=WarningStatus.UPDATED,
    )
    add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW - timedelta(hours=2),
        status=WarningStatus.EXPIRED,
    )
    db.commit()

    response = _get(
        client,
        admin_headers,
        dataset.live_region.id,
        {"status": ["ACTIVE", "UPDATED"]},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["count"] == 2
    assert _ids(payload) == [str(active.id), str(updated.id)]
    assert {item["status"] for item in payload["items"]} == {"ACTIVE", "UPDATED"}


def test_omitted_status_includes_terminal_states(client, admin_headers, db, dataset):
    for index, status in enumerate(
        (
            WarningStatus.ACTIVE,
            WarningStatus.UPDATED,
            WarningStatus.CANCELLED,
            WarningStatus.EXPIRED,
        )
    ):
        add_internal_alert(
            db,
            region=dataset.live_region,
            point=dataset.live_point,
            run=dataset.live_run,
            threshold=dataset.live_threshold,
            valid_from=NOW - timedelta(hours=index),
            status=status,
        )
    db.commit()

    response = _get(client, admin_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["count"] == 4
    assert {item["status"] for item in payload["items"]} == {
        "ACTIVE",
        "UPDATED",
        "CANCELLED",
        "EXPIRED",
    }


def test_invalid_status_is_422(client, admin_headers, dataset):
    response = _get(client, admin_headers, dataset.live_region.id, {"status": "PENDING"})

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_invalid_mode_is_422(client, admin_headers, dataset):
    response = _get(client, admin_headers, dataset.live_region.id, {"mode": "ARCHIVE"})

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_since_boundary_is_inclusive(client, admin_headers, db, dataset):
    boundary = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW,
    )
    add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW - timedelta(microseconds=1),
    )
    db.commit()

    response = _get(client, admin_headers, dataset.live_region.id, {"since": NOW.isoformat()})

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["count"] == 1
    assert _ids(payload) == [str(boundary.id)]


def test_naive_since_is_422(client, admin_headers, dataset):
    response = _get(
        client,
        admin_headers,
        dataset.live_region.id,
        {"since": "2026-12-01T12:00:00"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_blank_since_is_422(client, admin_headers, dataset):
    response = _get(client, admin_headers, dataset.live_region.id, {"since": ""})

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_live_and_replay_alerts_never_mix(client, admin_headers, db, dataset):
    live = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW,
    )
    replay = add_internal_alert(
        db,
        region=dataset.replay_region,
        point=dataset.replay_point,
        run=dataset.replay_run,
        threshold=dataset.replay_threshold,
        valid_from=NOW,
    )
    db.commit()

    live_response = _get(client, admin_headers, dataset.live_region.id)
    replay_response = _get(
        client,
        admin_headers,
        dataset.replay_region.id,
        {"mode": "REPLAY"},
    )

    assert live_response.status_code == 200, live_response.text
    assert replay_response.status_code == 200, replay_response.text
    live_payload = live_response.json()
    replay_payload = replay_response.json()
    assert live_payload["mode"] == "LIVE"
    assert _ids(live_payload) == [str(live.id)]
    assert replay_payload["mode"] == "REPLAY"
    assert _ids(replay_payload) == [str(replay.id)]
    assert str(replay.id) not in _ids(live_payload)
    assert str(live.id) not in _ids(replay_payload)


def test_official_warnings_are_never_returned(client, admin_headers, db, dataset):
    internal = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW,
    )
    official = add_official_alert(
        db,
        region=dataset.live_region,
        run=dataset.live_run,
        valid_from=NOW,
    )
    db.commit()

    response = _get(client, admin_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["count"] == 1
    assert _ids(payload) == [str(internal.id)]
    assert str(official.id) not in _ids(payload)


def test_region_is_resolved_through_the_point_not_region_id(client, admin_headers, db, dataset):
    # A row whose denormalised region_id points at the target region but whose
    # point belongs elsewhere must stay out of the target list.
    spoofed = add_internal_alert(
        db,
        region=dataset.other_live_region,
        point=dataset.other_live_point,
        run=dataset.other_live_run,
        threshold=dataset.other_live_threshold,
        valid_from=NOW,
        region_id=dataset.live_region.id,
    )
    # A row with a null region_id still belongs to the point's region.
    null_region = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW,
        region_id=None,
    )
    db.commit()

    live_response = _get(client, admin_headers, dataset.live_region.id)
    other_response = _get(client, admin_headers, dataset.other_live_region.id)

    assert live_response.status_code == 200, live_response.text
    assert other_response.status_code == 200, other_response.text
    assert _ids(live_response.json()) == [str(null_region.id)]
    assert _ids(other_response.json()) == [str(spoofed.id)]
