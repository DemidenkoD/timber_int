"""Internal-alert persistence: provenance, dedup, supersede and determinism."""

from __future__ import annotations

from datetime import timedelta

import pytest
from rules_support import (
    NOW,
    make_match_for,
    make_point,
    make_region,
    make_run,
)
from sqlalchemy import func, select

from app.models.enums import Mode, WarningStatus
from app.models.system import AuditLog
from app.models.weather import AlertKind, WeatherAlert
from app.rules.alerts import persist_internal_alerts, render_alert_text
from app.rules.engine import internal_alert_id

pytestmark = pytest.mark.db


def _alerts(db) -> list[WeatherAlert]:
    return list(
        db.scalars(
            select(WeatherAlert)
            .where(WeatherAlert.mode == Mode.LIVE)
            .order_by(WeatherAlert.valid_from, WeatherAlert.id)
        )
    )


def test_persist_creates_internal_alert_with_full_provenance(db) -> None:
    region = make_region(db, "SEA-ISL")
    point = make_point(db, region)
    run = make_run(db)
    match = make_match_for(db, region, point, run, threshold_version=3)
    db.commit()

    outcome = persist_internal_alerts(db, [match], mode=Mode.LIVE, request_id="test")
    db.commit()

    assert outcome.created == 1
    alerts = _alerts(db)
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert.alert_kind is AlertKind.INTERNAL
    assert alert.provider == "internal-rules"
    assert alert.source_record_id is None
    assert alert.point_id == point.id
    assert alert.rule_id == "SEA-GUST-01"
    assert alert.threshold_id == match.threshold_id
    assert alert.threshold_version == 3
    assert alert.rule_facts == match.rule_facts
    assert alert.fetched_at == match.fetched_at
    assert alert.ingestion_run_id == run.id
    assert alert.status is WarningStatus.ACTIVE
    assert alert.dedup_key == match.dedup_key
    assert alert.id == internal_alert_id(match.dedup_key)
    assert "SEA-GUST-01" in alert.headline
    assert "not an official meteorological warning" in (alert.description or "")


def test_rerun_is_idempotent_and_writes_no_second_audit(db) -> None:
    region = make_region(db, "SEA-ISL")
    point = make_point(db, region)
    run = make_run(db)
    match = make_match_for(db, region, point, run)

    first = persist_internal_alerts(db, [match], mode=Mode.LIVE)
    second = persist_internal_alerts(db, [match], mode=Mode.LIVE)
    db.commit()

    assert (first.created, first.updated, first.unchanged) == (1, 0, 0)
    assert (second.created, second.updated, second.unchanged) == (0, 0, 1)
    assert len(_alerts(db)) == 1
    audit_count = db.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.action == "rule_alert.created")
    )
    assert audit_count == 1


def test_forecast_revision_updates_the_same_row(db) -> None:
    region = make_region(db, "SEA-ISL")
    point = make_point(db, region)
    run = make_run(db)
    first = make_match_for(
        db,
        region,
        point,
        run,
        interval_end=NOW + timedelta(hours=3),
        evaluated_value=95.0,
    )
    persist_internal_alerts(db, [first], mode=Mode.LIVE)

    revised = make_match_for(
        db,
        region,
        point,
        run,
        interval_end=NOW + timedelta(hours=5),
        evaluated_value=110.0,
    )
    outcome = persist_internal_alerts(db, [revised], mode=Mode.LIVE)
    db.commit()

    alerts = _alerts(db)
    assert outcome.updated == 1
    assert len(alerts) == 1
    assert alerts[0].valid_to == NOW + timedelta(hours=5)
    assert alerts[0].rule_facts["evaluated_value"] == 110.0
    assert alerts[0].status is WarningStatus.ACTIVE


def test_changed_interval_start_retains_old_row_as_cancelled(db) -> None:
    region = make_region(db, "SEA-ISL")
    point = make_point(db, region)
    run = make_run(db)
    original = make_match_for(
        db,
        region,
        point,
        run,
        interval_start=NOW,
        interval_end=NOW + timedelta(hours=3),
    )
    persist_internal_alerts(db, [original], mode=Mode.LIVE)

    moved = make_match_for(
        db,
        region,
        point,
        run,
        interval_start=NOW + timedelta(hours=1),
        interval_end=NOW + timedelta(hours=4),
    )
    outcome = persist_internal_alerts(
        db,
        [moved],
        mode=Mode.LIVE,
        supersede_scope={("SEA-GUST-01", point.id)},
    )
    db.commit()

    assert (outcome.created, outcome.superseded) == (1, 1)
    alerts = {alert.dedup_key: alert for alert in _alerts(db)}
    assert len(alerts) == 2
    old = alerts[original.dedup_key]
    new = alerts[moved.dedup_key]
    assert old.status is WarningStatus.CANCELLED
    assert old.valid_from == NOW
    assert new.status is WarningStatus.ACTIVE
    assert new.valid_from == NOW + timedelta(hours=1)

    # Re-running the same pass does not resurrect or duplicate the old row.
    again = persist_internal_alerts(
        db,
        [moved],
        mode=Mode.LIVE,
        supersede_scope={("SEA-GUST-01", point.id)},
    )
    db.commit()
    assert again.unchanged == 1
    assert again.superseded == 0
    assert old.status is WarningStatus.CANCELLED


def test_a_reappearing_key_is_reactivated_without_a_new_row(db) -> None:
    region = make_region(db, "SEA-ISL")
    point = make_point(db, region)
    run = make_run(db)
    original = make_match_for(
        db,
        region,
        point,
        run,
        interval_start=NOW,
        interval_end=NOW + timedelta(hours=3),
    )
    persist_internal_alerts(db, [original], mode=Mode.LIVE)

    moved = make_match_for(
        db,
        region,
        point,
        run,
        interval_start=NOW + timedelta(hours=1),
        interval_end=NOW + timedelta(hours=4),
    )
    persist_internal_alerts(
        db,
        [moved],
        mode=Mode.LIVE,
        supersede_scope={("SEA-GUST-01", point.id)},
    )
    restored = persist_internal_alerts(
        db,
        [original],
        mode=Mode.LIVE,
        supersede_scope={("SEA-GUST-01", point.id)},
    )
    db.commit()

    assert restored.updated == 1
    assert restored.superseded == 1
    rows = {alert.dedup_key: alert for alert in _alerts(db)}
    assert len(rows) == 2
    assert rows[original.dedup_key].status is WarningStatus.ACTIVE
    assert rows[moved.dedup_key].status is WarningStatus.CANCELLED


def test_severity_change_is_a_new_key_and_supersedes(db) -> None:
    region = make_region(db, "SEA-ISL")
    point = make_point(db, region)
    run = make_run(db)
    high = make_match_for(db, region, point, run, severity="HIGH")
    persist_internal_alerts(db, [high], mode=Mode.LIVE)

    extreme = make_match_for(db, region, point, run, severity="EXTREME")
    persist_internal_alerts(
        db,
        [extreme],
        mode=Mode.LIVE,
        supersede_scope={("SEA-GUST-01", point.id)},
    )
    db.commit()

    alerts = {alert.severity: alert for alert in _alerts(db)}
    assert set(alerts) == {"HIGH", "EXTREME"}
    assert alerts["HIGH"].status is WarningStatus.CANCELLED
    assert alerts["EXTREME"].status is WarningStatus.ACTIVE
    assert alerts["HIGH"].id != alerts["EXTREME"].id


def test_empty_pass_does_not_cancel_history(db) -> None:
    region = make_region(db, "SEA-ISL")
    point = make_point(db, region)
    run = make_run(db)
    match = make_match_for(db, region, point, run)
    persist_internal_alerts(db, [match], mode=Mode.LIVE)

    outcome = persist_internal_alerts(db, [], mode=Mode.LIVE)
    db.commit()

    assert outcome.superseded == 0
    assert _alerts(db)[0].status is WarningStatus.ACTIVE


def test_render_alert_text_is_fixed_and_deterministic(db) -> None:
    region = make_region(db, "SEA-ISL")
    point = make_point(db, region)
    run = make_run(db)
    match = make_match_for(db, region, point, run)

    first = render_alert_text(match)
    second = render_alert_text(match)
    assert first == second
    assert "not an official meteorological warning" in first[1]
    assert match.rule_id in first[0]
