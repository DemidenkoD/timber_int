"""Scheduler wiring tests (NFR-02, NFR-09) without a database or network."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.integrations.open_meteo.ingest import effective_refresh_minutes
from app.integrations.open_meteo.types import Mode
from app.worker.forecast_job import CircuitBreaker, run_forecast_ingestion_job
from app.worker.main import _STOP, _handle_signal, startup_delay_seconds
from app.worker.scheduler import FORECAST_JOB_ID, WARNINGS_JOB_ID, build_scheduler

NOW = datetime(2026, 12, 6, 0, 5, tzinfo=UTC)


def test_scheduler_has_one_coalesced_interval_job():
    scheduler = build_scheduler(lambda: None, interval_minutes=60, startup_delay_seconds=0)
    jobs = scheduler.get_jobs()

    assert len(jobs) == 1
    assert jobs[0].id == FORECAST_JOB_ID
    assert jobs[0].trigger.interval == timedelta(minutes=60)
    assert scheduler._job_defaults["max_instances"] == 1
    assert scheduler._job_defaults["coalesce"] is True


def test_scheduler_adds_the_warnings_job_when_provided():
    scheduler = build_scheduler(
        lambda: None,
        interval_minutes=60,
        startup_delay_seconds=0,
        warnings_job=lambda: None,
        warnings_interval_minutes=15,
        warnings_startup_delay_seconds=0,
    )
    jobs = {job.id: job for job in scheduler.get_jobs()}

    assert set(jobs) == {FORECAST_JOB_ID, WARNINGS_JOB_ID}
    assert jobs[WARNINGS_JOB_ID].trigger.interval == timedelta(minutes=15)


def test_refresh_interval_is_clamped_to_provider_minimum():
    assert effective_refresh_minutes(SimpleNamespace(forecast_refresh_minutes=5)) == 15
    assert effective_refresh_minutes(SimpleNamespace(forecast_refresh_minutes=60)) == 60


def test_startup_delay_defaults_and_parses(monkeypatch):
    monkeypatch.delenv("FORECAST_INGEST_STARTUP_DELAY_SECONDS", raising=False)
    assert startup_delay_seconds() == 5.0

    monkeypatch.setenv("FORECAST_INGEST_STARTUP_DELAY_SECONDS", "12.5")
    assert startup_delay_seconds() == 12.5

    monkeypatch.setenv("FORECAST_INGEST_STARTUP_DELAY_SECONDS", "-3")
    assert startup_delay_seconds() == 0.0

    monkeypatch.setenv("FORECAST_INGEST_STARTUP_DELAY_SECONDS", "not-a-number")
    assert startup_delay_seconds() == 5.0


def test_replay_tick_without_injected_provider_is_skipped():
    outcome = run_forecast_ingestion_job(
        settings=SimpleNamespace(replay_mode=True),
        mode=Mode.REPLAY,
        now=NOW,
    )

    assert outcome.ran is False
    assert outcome.skipped_reason == "replay_mode"


def test_signal_handler_sets_stop_event():
    _STOP.clear()
    try:
        _handle_signal(15, None)
        assert _STOP.is_set()
    finally:
        _STOP.clear()


def test_circuit_breaker_opens_and_half_opens():
    breaker = CircuitBreaker(failure_threshold=2, cooldown_seconds=60)
    assert breaker.allow(NOW) is True

    breaker.record(success=False, now=NOW)
    assert breaker.allow(NOW) is True
    breaker.record(success=False, now=NOW)
    assert breaker.allow(NOW) is False

    half_open_at = NOW + timedelta(seconds=60)
    assert breaker.allow(half_open_at) is True
    breaker.record(success=False, now=half_open_at)
    assert breaker.allow(half_open_at + timedelta(seconds=1)) is False

    breaker.record(success=True, now=half_open_at + timedelta(seconds=120))
    assert breaker.allow(half_open_at + timedelta(seconds=120)) is True


def test_job_skips_when_circuit_is_open():
    breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=3600)
    breaker.record(success=False, now=NOW)

    outcome = run_forecast_ingestion_job(
        settings=SimpleNamespace(replay_mode=False),
        mode=Mode.LIVE,
        now=NOW + timedelta(seconds=1),
        breaker=breaker,
    )

    assert outcome.ran is False
    assert outcome.skipped_reason == "circuit_open"
