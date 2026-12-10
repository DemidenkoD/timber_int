"""Read semantics: ordering, provenance mapping, null expiry, no side effects."""

from __future__ import annotations

from datetime import datetime, timedelta

from alerts_support import API, NOW, add_internal_alert
from sqlalchemy import func, select

from app.models.system import AuditLog
from app.models.weather import WeatherAlert


def _get(client, headers, region_id, params=None):
    return client.get(f"{API}/regions/{region_id}/alerts", headers=headers, params=params)


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def test_default_live_list_is_ordered_newest_first(client, admin_headers, db, dataset):
    newest = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW,
    )
    middle = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW - timedelta(hours=1),
    )
    oldest = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW - timedelta(hours=2),
    )
    db.commit()

    response = _get(client, admin_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["region_id"] == str(dataset.live_region.id)
    assert payload["region_code"] == "SAM-AMZ"
    assert payload["mode"] == "LIVE"
    assert payload["count"] == 3
    assert [item["id"] for item in payload["items"]] == [
        str(newest.id),
        str(middle.id),
        str(oldest.id),
    ]
    assert _dt(payload["generated_at"]).tzinfo is not None
    assert response.headers["Cache-Control"] == "no-store"


def test_item_exposes_stored_provenance_and_joined_point_name(client, admin_headers, db, dataset):
    facts = {"metric": "WIND_GUST", "threshold_value": 80, "evaluated_value": 96.5}
    alert = add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW,
        valid_to=NOW + timedelta(hours=3),
        rule_facts=facts,
        alert_type="WIND",
        severity="HIGH",
        headline="Internal alert: forecast wind gust threshold exceeded",
        description="Fixed template description.",
        fetched_at=NOW + timedelta(minutes=5),
    )
    db.commit()

    response = _get(client, admin_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["id"] == str(alert.id)
    assert item["alert_type"] == "WIND"
    assert item["severity"] == "HIGH"
    assert item["urgency"] is None
    assert item["certainty"] is None
    assert item["status"] == "ACTIVE"
    assert item["headline"] == "Internal alert: forecast wind gust threshold exceeded"
    assert item["description"] == "Fixed template description."
    assert item["point_id"] == str(dataset.live_point.id)
    assert item["point_name"] == "Manaus"
    assert item["rule_id"] == "SAM-GUST-01"
    assert item["threshold_id"] == str(dataset.live_threshold.id)
    assert item["threshold_version"] == 1
    assert item["rule_facts"] == facts
    assert _dt(item["valid_from"]) == NOW
    assert _dt(item["valid_to"]) == NOW + timedelta(hours=3)
    assert _dt(item["fetched_at"]) == NOW + timedelta(minutes=5)
    assert item["provider"] == "internal-rules"
    assert item["source_record_id"] is None
    assert item["ingestion_run_id"] == str(dataset.live_run.id)


def test_unknown_expiry_is_serialised_as_null(client, admin_headers, db, dataset):
    add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW,
        valid_to=None,
    )
    db.commit()

    response = _get(client, admin_headers, dataset.live_region.id)

    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["valid_to"] is None


def test_empty_region_is_200_with_zero_items(client, admin_headers, dataset):
    response = _get(client, admin_headers, dataset.other_live_region.id)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["count"] == 0
    assert payload["items"] == []
    assert payload["region_code"] == "SEA-ISL"


def test_read_has_no_write_side_effects(client, admin_headers, db, dataset):
    add_internal_alert(
        db,
        region=dataset.live_region,
        point=dataset.live_point,
        run=dataset.live_run,
        threshold=dataset.live_threshold,
        valid_from=NOW,
    )
    db.commit()

    def counts() -> tuple[int, int]:
        alerts = db.scalar(select(func.count()).select_from(WeatherAlert))
        audits = db.scalar(select(func.count()).select_from(AuditLog))
        return int(alerts or 0), int(audits or 0)

    before = counts()
    response = _get(client, admin_headers, dataset.live_region.id)
    assert response.status_code == 200, response.text
    assert counts() == before
