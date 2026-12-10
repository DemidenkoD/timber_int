"""``/admin/thresholds`` RBAC, scope, validation, append-only and audit (P1-15)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from rules_support import (
    API,
    NOW,
    make_forecast,
    make_point,
    make_run,
    make_threshold,
)
from sqlalchemy import func, select

from app.models.enums import Mode
from app.models.rules import RuleThreshold
from app.models.system import AuditLog
from app.models.weather import AlertKind, WeatherAlert
from app.rules import service
from app.rules.alerts import evaluate_and_persist

pytestmark = pytest.mark.db


def _payload(region_id: uuid.UUID, **overrides) -> dict:
    payload = {
        "mode": "LIVE",
        "region_id": str(region_id),
        "rule_id": "SEA-GUST-01",
        "metric": "WIND_GUST",
        "comparator": "GTE",
        "threshold_value": 90.0,
        "window_hours": 1,
        "severity": "HIGH",
        "enabled": True,
        "effective_from": "2026-01-01T00:00:00Z",
        "note": "Test admin justification",
    }
    payload.update(overrides)
    return payload


def _path() -> str:
    return f"{API}/admin/thresholds"


def test_requires_authentication(client) -> None:
    response = client.get(_path())
    assert response.status_code == 401


def test_list_requires_manager_or_admin(client, specialist_headers, regions) -> None:
    response = client.get(
        _path(),
        params={"region_id": str(regions["SEA-ISL"].id)},
        headers=specialist_headers,
    )
    assert response.status_code == 403


def test_manager_can_read_but_not_edit(client, manager_headers, regions) -> None:
    region_id = str(regions["SEA-ISL"].id)
    listing = client.get(_path(), params={"region_id": region_id}, headers=manager_headers)
    assert listing.status_code == 200
    assert listing.json()["coverage"] == "NONE"
    assert listing.json()["effective"] == []

    denied = client.put(_path(), json=_payload(regions["SEA-ISL"].id), headers=manager_headers)
    assert denied.status_code == 403


def test_specialist_cannot_edit(client, specialist_headers, regions) -> None:
    response = client.put(_path(), json=_payload(regions["SEA-ISL"].id), headers=specialist_headers)
    assert response.status_code == 403


def test_region_scope_and_unknown_region(
    client, manager_headers, scoped_manager_headers, regions
) -> None:
    out_of_scope = client.get(
        _path(),
        params={"region_id": str(regions["SEA-ISL"].id)},
        headers=scoped_manager_headers,
    )
    assert out_of_scope.status_code == 403

    unknown = client.get(
        _path(),
        params={"region_id": str(uuid.uuid4())},
        headers=manager_headers,
    )
    assert unknown.status_code == 404


def test_list_returns_effective_rows_and_history(client, admin_headers, db, regions) -> None:
    region = regions["SEA-ISL"]
    make_threshold(db, region, version=1, threshold_value=90.0)
    make_threshold(db, region, version=2, threshold_value=110.0)
    db.commit()

    response = client.get(
        _path(),
        params={
            "region_id": str(region.id),
            "as_of": "2026-06-01T12:00:00Z",
            "include_history": "true",
        },
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["coverage"] == "OK"
    assert [(row["rule_id"], row["version"]) for row in body["effective"]] == [("SEA-GUST-01", 2)]
    assert [(row["version"], row["enabled"]) for row in body["history"]] == [
        (1, True),
        (2, True),
    ]

    without_history = client.get(
        _path(),
        params={"region_id": str(region.id)},
        headers=admin_headers,
    )
    assert without_history.json()["history"] is None


def test_list_as_of_rejects_naive_instant(client, admin_headers, regions) -> None:
    response = client.get(
        _path(),
        params={"region_id": str(regions["SEA-ISL"].id), "as_of": "2026-06-01T12:00:00"},
        headers=admin_headers,
    )
    assert response.status_code == 422


def test_put_inserts_new_version_and_writes_one_audit_row(
    client, admin_headers, db, regions
) -> None:
    region = regions["SEA-ISL"]
    response = client.put(_path(), json=_payload(region.id), headers=admin_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["version"] == 1
    assert body["created_by"] is not None
    assert body["mode"] == "LIVE"

    second = client.put(
        _path(),
        json=_payload(region.id, threshold_value=100.0, note="Second version"),
        headers=admin_headers,
    )
    assert second.status_code == 200, second.text
    assert second.json()["version"] == 2

    rows = list(
        db.scalars(
            select(RuleThreshold)
            .where(RuleThreshold.region_id == region.id)
            .order_by(RuleThreshold.version)
        )
    )
    assert [(row.version, float(row.threshold_value)) for row in rows] == [
        (1, 90.0),
        (2, 100.0),
    ]
    audits = list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.action == "rule_threshold.created")
            .order_by(AuditLog.created_at)
        )
    )
    assert len(audits) == 2
    assert all(audit.actor_type.value == "USER" for audit in audits)
    assert audits[0].before is None
    assert audits[0].after["version"] == 1
    assert audits[1].before["version"] == 1
    assert audits[1].after["version"] == 2


def test_put_rejects_replay_target(client, admin_headers, regions) -> None:
    response = client.put(
        _path(),
        json=_payload(regions["SEA-ISL"].id, mode="REPLAY"),
        headers=admin_headers,
    )
    assert response.status_code == 409


def test_put_rejects_unknown_region(client, admin_headers) -> None:
    response = client.put(_path(), json=_payload(uuid.uuid4()), headers=admin_headers)
    assert response.status_code == 404


def test_put_forbids_server_owned_fields(client, admin_headers, regions) -> None:
    response = client.put(
        _path(),
        json=_payload(regions["SEA-ISL"].id, version=7),
        headers=admin_headers,
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "overrides",
    [
        {
            "metric": "COMPOUND",
            "comparator": None,
            "threshold_value": 10.0,
            "all_of_rule_ids": ["A", "B"],
        },
        {
            "metric": "WEATHER_CODE",
            "comparator": "IN",
            "threshold_value": None,
            "weather_codes": [],
        },
        {
            "metric": "WIND_GUST",
            "comparator": "LTE",
            "threshold_value": None,
        },
        {"severity": "CATASTROPHIC"},
    ],
)
def test_put_rejects_invalid_rule_payload(client, admin_headers, regions, overrides) -> None:
    response = client.put(
        _path(),
        json=_payload(regions["SEA-ISL"].id, **overrides),
        headers=admin_headers,
    )
    assert response.status_code == 422


def test_future_version_is_not_effective_until_due(client, admin_headers, db, regions) -> None:
    region = regions["SEA-ISL"]
    first = client.put(_path(), json=_payload(region.id), headers=admin_headers)
    assert first.status_code == 200
    scheduled = client.put(
        _path(),
        json=_payload(
            region.id,
            threshold_value=120.0,
            effective_from="2026-12-01T00:00:00Z",
        ),
        headers=admin_headers,
    )
    assert scheduled.status_code == 200

    before = client.get(
        _path(),
        params={"region_id": str(region.id), "as_of": "2026-06-01T12:00:00Z"},
        headers=admin_headers,
    )
    assert before.json()["effective"][0]["version"] == 1

    after = client.get(
        _path(),
        params={"region_id": str(region.id), "as_of": "2026-12-02T00:00:00Z"},
        headers=admin_headers,
    )
    assert after.json()["effective"][0]["version"] == 2


def test_duplicate_version_race_is_409_not_500(
    client, admin_headers, db, regions, monkeypatch
) -> None:
    region = regions["SEA-ISL"]
    first = client.put(_path(), json=_payload(region.id), headers=admin_headers)
    assert first.status_code == 200

    monkeypatch.setattr(service, "_next_version", lambda *args, **kwargs: 1)
    response = client.put(
        _path(), json=_payload(region.id, threshold_value=101.0), headers=admin_headers
    )
    assert response.status_code == 409

    # The failed insert rolled back: no second row and no second audit entry.
    rows = db.scalar(
        select(func.count()).select_from(RuleThreshold).where(RuleThreshold.region_id == region.id)
    )
    audits = db.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(AuditLog.action == "rule_threshold.created")
    )
    assert rows == 1
    assert audits == 1


def test_no_update_or_delete_route_is_exposed(app) -> None:
    path = app.openapi()["paths"][_path()]
    assert set(path) == {"get", "put"}


def test_live_threshold_edit_does_not_change_replay_evaluation(
    client, admin_headers, db, regions, session_factory
) -> None:
    region = regions["SEA-ISL"]
    point = make_point(db, region, "Kuching-Replay")
    replay_threshold = make_threshold(
        db,
        region,
        mode=Mode.REPLAY,
        version=1,
        threshold_value=90.0,
    )
    make_threshold(db, region, mode=Mode.LIVE, version=1, threshold_value=90.0)
    run = make_run(db, mode=Mode.REPLAY)
    for offset in range(3):
        make_forecast(
            db,
            run,
            point,
            NOW + timedelta(hours=offset),
            mode=Mode.REPLAY,
            wind_gust_kmh=100.0,
        )
    db.commit()

    first = evaluate_and_persist(db, region_id=region.id, mode=Mode.REPLAY, as_of=NOW)
    db.commit()
    assert first.persisted.created == 1
    replay_alert = db.scalars(select(WeatherAlert).where(WeatherAlert.mode == Mode.REPLAY)).one()
    original_id = replay_alert.id
    original_key = replay_alert.dedup_key
    original_facts = dict(replay_alert.rule_facts)

    # An administrator changes the LIVE threshold: only a new LIVE version is
    # inserted, and it must not be visible to the REPLAY resolution (AC-17).
    edited = client.put(
        _path(),
        json=_payload(region.id, threshold_value=10.0, note="Tighten LIVE rule"),
        headers=admin_headers,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["mode"] == "LIVE"

    replay_listing = client.get(
        _path(),
        params={"region_id": str(region.id), "mode": "REPLAY", "as_of": "2026-06-01T12:00:00Z"},
        headers=admin_headers,
    )
    assert replay_listing.status_code == 200, replay_listing.text
    assert [
        (row["rule_id"], row["version"], row["threshold_value"])
        for row in replay_listing.json()["effective"]
    ] == [("SEA-GUST-01", 1, 90.0)]

    with session_factory() as rerun:
        second = evaluate_and_persist(rerun, region_id=region.id, mode=Mode.REPLAY, as_of=NOW)
        rerun.commit()
        assert second.persisted.created == 0
        assert second.persisted.unchanged == 1
        refreshed = rerun.scalars(
            select(WeatherAlert).where(WeatherAlert.mode == Mode.REPLAY)
        ).one()
        assert refreshed.id == original_id
        assert refreshed.dedup_key == original_key
        assert refreshed.threshold_id == replay_threshold.id
        assert refreshed.rule_facts == original_facts
        assert refreshed.alert_kind is AlertKind.INTERNAL
