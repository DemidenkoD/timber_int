"""Rule-alert write clock: REPLAY is deterministic, LIVE uses the caller's time.

``persist_internal_alerts`` is mode-parameterised.  A REPLAY pipeline passes the
scenario clock and must stamp the alert, its SYSTEM audit row and the
``ALERT_NEW`` notification with that same instant; a real-time write instant must
never leak into the REPLAY namespace (C-04, AC-17).  LIVE keeps the caller's
wall clock.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from rules_support import (
    make_forecast,
    make_match_for,
    make_point,
    make_region,
    make_run,
    make_threshold,
)
from sqlalchemy import func, select

from app.models.enums import Mode
from app.models.system import AuditLog, Notification
from app.models.weather import AlertKind, WeatherAlert
from app.rules.alerts import persist_internal_alerts
from app.worker.pipeline_job import run_post_ingest_pipeline

pytestmark = pytest.mark.db

REPLAY_CLOCK = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def _count(session, model, *criteria) -> int:
    return session.scalar(select(func.count()).select_from(model).where(*criteria)) or 0


def _single_alert(session, region_id, mode: Mode) -> WeatherAlert:
    return session.scalars(
        select(WeatherAlert).where(
            WeatherAlert.mode == mode,
            WeatherAlert.region_id == region_id,
            WeatherAlert.alert_kind == AlertKind.INTERNAL,
        )
    ).one()


def test_replay_pipeline_stamps_alert_audit_and_notification_at_scenario_clock(
    engine,
    session_factory,
    db,
    regions,
    make_user,
) -> None:
    """REPLAY writes carry the scenario clock, not wall time, and stay idempotent."""

    # The user's stored scope is LIVE ids; notification expansion is by region
    # code, so a REPLAY SEA-ISL clone is covered without storing a REPLAY id.
    make_user(username="replay-ops", roles=("manager",))

    with session_factory() as setup:
        replay_region = make_region(setup, "SEA-ISL", mode=Mode.REPLAY)
        point = make_point(setup, replay_region, "Kuching-Replay")
        run = make_run(setup, mode=Mode.REPLAY)
        make_forecast(
            setup,
            run,
            point,
            REPLAY_CLOCK,
            mode=Mode.REPLAY,
            wind_gust_kmh=100.0,
        )
        make_threshold(
            setup,
            replay_region,
            mode=Mode.REPLAY,
            rule_id="SEA-GUST-01",
            threshold_value=90.0,
        )
        setup.commit()
        replay_region_id = replay_region.id

    wall_stamp = datetime.now(UTC)
    first = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        mode=Mode.REPLAY,
        now=REPLAY_CLOCK,
        region_ids=[replay_region_id],
    )
    assert first.ran is True
    assert first.errors == 0
    assert first.alerts == 1

    with session_factory() as session:
        alert = _single_alert(session, replay_region_id, Mode.REPLAY)
        assert alert.created_at == REPLAY_CLOCK
        assert alert.updated_at == REPLAY_CLOCK
        assert alert.created_at != wall_stamp
        assert abs((wall_stamp - alert.created_at).total_seconds()) > 3600

        audit = session.scalars(
            select(AuditLog).where(
                AuditLog.action == "rule_alert.created",
                AuditLog.entity_id == alert.id,
                AuditLog.mode == Mode.REPLAY,
            )
        ).one()
        assert audit.created_at == REPLAY_CLOCK
        assert audit.created_at != wall_stamp

        notification = session.scalars(
            select(Notification).where(
                Notification.type == "ALERT_NEW",
                Notification.entity_id == alert.id,
                Notification.mode == Mode.REPLAY,
            )
        ).one()
        assert notification.created_at == REPLAY_CLOCK
        assert notification.created_at != wall_stamp

        alert_id = alert.id

    second = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        mode=Mode.REPLAY,
        now=REPLAY_CLOCK,
        region_ids=[replay_region_id],
    )
    assert second.ran is True
    assert second.errors == 0
    assert second.alerts == 0
    assert second.regions[0].alerts_unchanged == 1

    with session_factory() as session:
        assert (
            _count(
                session,
                WeatherAlert,
                WeatherAlert.mode == Mode.REPLAY,
                WeatherAlert.region_id == replay_region_id,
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
        assert (
            _count(
                session,
                Notification,
                Notification.type == "ALERT_NEW",
                Notification.entity_id == alert_id,
            )
            == 1
        )


def test_live_pipeline_uses_the_caller_wall_clock(
    engine,
    session_factory,
    db,
    regions,
    make_user,
) -> None:
    """LIVE stamps the caller's wall clock and remains indistinguishable to users."""

    gulf = regions["LAT-GULF"]
    make_user(username="live-ops", roles=("manager",))

    wall_clock = datetime.now(UTC).replace(microsecond=0)
    slot = wall_clock.replace(minute=0, second=0)

    with session_factory() as setup:
        point = make_point(setup, gulf, "Villahermosa-Live")
        run = make_run(setup)
        make_forecast(setup, run, point, slot, wind_gust_kmh=79.2)
        threshold = make_threshold(
            setup,
            gulf,
            rule_id="GULF-GUST-01",
            threshold_value=63.0,
            severity="MEDIUM",
        )
        setup.commit()
        threshold_id = threshold.id

    outcome = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        mode=Mode.LIVE,
        now=wall_clock,
        region_ids=[gulf.id],
    )
    assert outcome.ran is True
    assert outcome.errors == 0
    assert outcome.alerts == 1

    with session_factory() as session:
        alert = _single_alert(session, gulf.id, Mode.LIVE)
        assert alert.created_at == wall_clock
        assert alert.updated_at == wall_clock
        assert alert.threshold_id == threshold_id
        # The write instant is real time, not the fixed replay/rule-test clock.
        assert abs((datetime.now(UTC) - alert.created_at).total_seconds()) < 120

        audit = session.scalars(
            select(AuditLog).where(
                AuditLog.action == "rule_alert.created",
                AuditLog.entity_id == alert.id,
                AuditLog.mode == Mode.LIVE,
            )
        ).one()
        assert audit.created_at == wall_clock

        notification = session.scalars(
            select(Notification).where(
                Notification.type == "ALERT_NEW",
                Notification.entity_id == alert.id,
                Notification.mode == Mode.LIVE,
            )
        ).one()
        assert notification.created_at == wall_clock


def test_persist_internal_alerts_without_clock_keeps_db_default(db, regions) -> None:
    """Direct callers that pass no clock are unchanged (DB default still applies)."""

    gulf = regions["LAT-GULF"]
    point = make_point(db, gulf, "Default-Clock")
    run = make_run(db)
    threshold = make_threshold(
        db,
        gulf,
        rule_id="GULF-GUST-01",
        threshold_value=63.0,
        severity="MEDIUM",
    )
    match = make_match_for(
        db,
        gulf,
        point,
        run,
        rule_id="GULF-GUST-01",
        threshold_value=63.0,
        evaluated_value=79.2,
    )
    db.commit()

    outcome = persist_internal_alerts(db, [match], mode=Mode.LIVE)
    db.commit()
    assert outcome.created == 1

    alert = _single_alert(db, gulf.id, Mode.LIVE)
    # The DB server default ran, so the row is recent real time, not a fixed
    # scenario instant.
    assert abs((datetime.now(UTC) - alert.created_at).total_seconds()) < 120
    assert alert.threshold_id == threshold.id
