"""Owner-approved ``GULF-GUST-01`` LIVE rule (P1-06/P1-11, AC-03).

The rule is a versioned *addition* — no existing threshold changes.  These
tests prove the new rule actually fires on the current live-data shape
(LAT-GULF gust 79.2 km/h), stays silent at the 34 kn boundary, leaves the
pre-existing SEA/SAM rules untouched, and is visible through
``/admin/thresholds`` instead of ``RULE COVERAGE: NONE``.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from rules_support import API, NOW, forecast_series, make_forecast, make_point, make_run
from sqlalchemy import func, select

from app.models.enums import Mode, WarningStatus
from app.models.rules import RuleComparator, RuleMetric
from app.models.system import AuditLog, Notification
from app.models.weather import AlertKind, WeatherAlert
from app.notifications.schemas import NotificationType
from app.rules.engine import evaluate
from app.rules.seed import load_records, load_rule_thresholds, threshold_seed_id
from app.rules.thresholds import resolve_effective_thresholds, rule_coverage
from app.worker.pipeline_job import run_post_ingest_pipeline

pytestmark = pytest.mark.db

GULF_RULE_ID = "GULF-GUST-01"
GULF_THRESHOLD = 63.0


def _gulf_threshold(db, region_id) -> list:
    return resolve_effective_thresholds(db, region_id=region_id, mode=Mode.LIVE, as_of=NOW)


def _count(db, model, *criteria) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*criteria)) or 0


def test_gulf_gust_rule_fires_and_notifies_once(
    engine,
    session_factory,
    db,
    regions,
    rule_fixtures_dir,
    make_user,
) -> None:
    """79.2 km/h at LAT-GULF creates one alert + one notification, idempotently."""

    gulf = regions["LAT-GULF"]
    # A recipient is required for the ALERT_NEW notification path.
    make_user(username="gulf-manager", roles=("manager",))

    with session_factory() as setup:
        point = make_point(setup, gulf, "Villahermosa")
        run = make_run(setup)
        make_forecast(setup, run, point, NOW, wind_gust_kmh=79.2)
        load_rule_thresholds(setup, fixtures_dir=rule_fixtures_dir)
        setup.commit()
        point_id = point.id

    first = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        mode=Mode.LIVE,
        now=NOW,
    )
    assert first.ran is True
    assert first.errors == 0
    assert first.alerts == 1

    gulf_result = next(result for result in first.regions if result.region_id == gulf.id)
    assert gulf_result.coverage == "OK"
    assert gulf_result.alerts_created == 1

    with session_factory() as session:
        alert = session.scalars(
            select(WeatherAlert).where(
                WeatherAlert.mode == Mode.LIVE,
                WeatherAlert.region_id == gulf.id,
                WeatherAlert.rule_id == GULF_RULE_ID,
            )
        ).one()
        assert alert.alert_kind is AlertKind.INTERNAL
        assert alert.provider == "internal-rules"
        assert alert.point_id == point_id
        assert alert.threshold_id == threshold_seed_id(Mode.LIVE, "LAT-GULF", GULF_RULE_ID, 1)
        assert alert.threshold_version == 1
        assert alert.severity == "MEDIUM"
        assert alert.status is WarningStatus.ACTIVE
        assert alert.valid_from == NOW
        assert alert.valid_to == NOW + timedelta(hours=1)

        facts = alert.rule_facts
        assert facts["rule_id"] == GULF_RULE_ID
        assert facts["metric"] == "WIND_GUST"
        assert facts["comparator"] == "GTE"
        assert facts["threshold_value"] == GULF_THRESHOLD
        assert facts["evaluated_value"] == 79.2
        assert facts["extreme_value"] == 79.2
        assert facts["window_hours"] == 1
        assert facts["threshold_version"] == 1
        assert facts["severity"] == "MEDIUM"
        assert facts["forecast_valid_from_utc"] == "2026-06-01T12:00:00Z"

        assert (
            _count(
                session,
                Notification,
                Notification.entity_id == alert.id,
                Notification.type == NotificationType.ALERT_NEW,
            )
            == 1
        )
        alert_id = alert.id

    # A second pipeline tick over the unchanged forecast creates/updates nothing.
    second = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        mode=Mode.LIVE,
        now=NOW,
    )
    assert second.ran is True
    assert second.errors == 0
    assert second.alerts == 0
    gulf_again = next(result for result in second.regions if result.region_id == gulf.id)
    assert (
        gulf_again.alerts_created,
        gulf_again.alerts_updated,
        gulf_again.alerts_unchanged,
    ) == (0, 0, 1)

    with session_factory() as session:
        assert (
            _count(
                session,
                WeatherAlert,
                WeatherAlert.mode == Mode.LIVE,
                WeatherAlert.rule_id == GULF_RULE_ID,
            )
            == 1
        )
        assert (
            _count(
                session,
                Notification,
                Notification.entity_id == alert_id,
                Notification.type == NotificationType.ALERT_NEW,
            )
            == 1
        )
        assert (
            _count(
                session,
                AuditLog,
                AuditLog.action == "rule_alert.created",
                AuditLog.entity_id == alert_id,
            )
            == 1
        )


def test_gulf_rule_boundary_62_9_is_below_the_threshold(db, regions, rule_fixtures_dir) -> None:
    """34 kn = 62.968 km/h rounded to 63.0; 62.9 km/h must stay silent."""

    gulf = regions["LAT-GULF"]
    load_rule_thresholds(db, fixtures_dir=rule_fixtures_dir)
    db.commit()

    thresholds = _gulf_threshold(db, gulf.id)
    assert [
        (
            threshold.rule_id,
            threshold.metric,
            threshold.comparator,
            float(threshold.threshold_value),
            threshold.window_hours,
            threshold.severity,
        )
        for threshold in thresholds
    ] == [
        (
            GULF_RULE_ID,
            RuleMetric.WIND_GUST,
            RuleComparator.GTE,
            GULF_THRESHOLD,
            1,
            "MEDIUM",
        )
    ]
    assert thresholds[0].note is not None
    assert "34 kn" in thresholds[0].note

    point_id = uuid.uuid4()
    below = evaluate(thresholds, forecast_series(point_id, [{"wind_gust_kmh": 62.9}]))
    assert below == []

    at_boundary = evaluate(
        thresholds, forecast_series(point_id, [{"wind_gust_kmh": GULF_THRESHOLD}])
    )
    assert len(at_boundary) == 1
    assert at_boundary[0].rule_id == GULF_RULE_ID
    assert at_boundary[0].rule_facts["evaluated_value"] == GULF_THRESHOLD

    live_shape = evaluate(thresholds, forecast_series(point_id, [{"wind_gust_kmh": 79.2}]))
    assert len(live_shape) == 1
    assert live_shape[0].rule_facts["evaluated_value"] == 79.2


def test_existing_sea_and_sam_rules_are_unchanged(db, regions, rule_fixtures_dir) -> None:
    """The new row must not alter the SEA/SAM thresholds or their boundaries."""

    load_rule_thresholds(db, fixtures_dir=rule_fixtures_dir)
    db.commit()

    sea = resolve_effective_thresholds(
        db, region_id=regions["SEA-ISL"].id, mode=Mode.LIVE, as_of=NOW
    )
    assert [
        (
            threshold.rule_id,
            threshold.metric.value,
            threshold.comparator.value,
            float(threshold.threshold_value),
            threshold.window_hours,
            threshold.severity,
        )
        for threshold in sea
    ] == [
        ("SEA-GUST-01", "WIND_GUST", "GTE", 90.0, 1, "HIGH"),
        ("SEA-RAIN-01", "PRECIP_ACCUM", "GTE", 100.0, 24, "HIGH"),
    ]

    sam = resolve_effective_thresholds(
        db, region_id=regions["SAM-AMZ"].id, mode=Mode.LIVE, as_of=NOW
    )
    assert [
        (
            threshold.rule_id,
            threshold.metric.value,
            threshold.comparator.value,
            float(threshold.threshold_value),
            threshold.window_hours,
            threshold.severity,
        )
        for threshold in sam
    ] == [("SAM-RAIN-01", "PRECIP_ACCUM", "GTE", 120.0, 24, "HIGH")]

    # No REPLAY twin was introduced for the Gulf rule.
    replay_records = [
        record
        for record in load_records(rule_fixtures_dir)
        if record.mode is Mode.REPLAY and record.rule_id == GULF_RULE_ID
    ]
    assert replay_records == []

    sea_gust = [threshold for threshold in sea if threshold.rule_id == "SEA-GUST-01"]
    assert evaluate(sea_gust, forecast_series(uuid.uuid4(), [{"wind_gust_kmh": 89.9}])) == []
    assert len(evaluate(sea_gust, forecast_series(uuid.uuid4(), [{"wind_gust_kmh": 90.0}]))) == 1

    sam_rain = [threshold for threshold in sam if threshold.rule_id == "SAM-RAIN-01"]
    below = [{"precipitation_mm": 5.0} for _ in range(23)] + [{"precipitation_mm": 4.9}]
    assert evaluate(sam_rain, forecast_series(uuid.uuid4(), below)) == []
    at_limit = evaluate(
        sam_rain,
        forecast_series(uuid.uuid4(), [{"precipitation_mm": 5.0} for _ in range(24)]),
    )
    assert len(at_limit) == 1
    assert at_limit[0].rule_facts["evaluated_value"] == 120.0


def test_admin_thresholds_reports_gulf_rule_instead_of_none(
    client,
    admin_headers,
    manager_headers,
    db,
    regions,
    rule_fixtures_dir,
) -> None:
    """Admin and manager both see the new effective rule and OK coverage."""

    gulf = regions["LAT-GULF"]
    load_rule_thresholds(db, fixtures_dir=rule_fixtures_dir)
    db.commit()

    for headers in (admin_headers, manager_headers):
        response = client.get(
            f"{API}/admin/thresholds",
            params={
                "region_id": str(gulf.id),
                "mode": "LIVE",
                "as_of": "2026-06-01T12:00:00Z",
            },
            headers=headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["coverage"] == "OK"
        rows = {(row["rule_id"], row["version"]): row for row in body["effective"]}
        assert set(rows) == {(GULF_RULE_ID, 1)}
        row = rows[(GULF_RULE_ID, 1)]
        assert row["mode"] == "LIVE"
        assert row["metric"] == "WIND_GUST"
        assert row["comparator"] == "GTE"
        assert row["threshold_value"] == GULF_THRESHOLD
        assert row["window_hours"] == 1
        assert row["severity"] == "MEDIUM"
        assert row["enabled"] is True
        assert row["note"] is not None and "34 kn" in row["note"]


def test_gulf_coverage_is_ok_after_seed(db, regions, rule_fixtures_dir) -> None:
    load_rule_thresholds(db, fixtures_dir=rule_fixtures_dir)
    db.commit()

    coverage = rule_coverage(db, region_id=regions["LAT-GULF"].id, mode=Mode.LIVE, as_of=NOW)
    assert coverage.state.value == "OK"
    assert coverage.rule_ids == (GULF_RULE_ID,)
    assert coverage.threshold_count == 1
