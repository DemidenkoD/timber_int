"""Single-flight advisory-lock tests for the forecast job (NFR-02)."""

from __future__ import annotations

from helpers import make_points, make_region
from sqlalchemy import func, select

from app.core.settings import get_settings
from app.integrations.open_meteo.types import Mode
from app.models.enums import IngestionStatus
from app.models.weather import IngestionRun, WeatherForecast
from app.worker.forecast_job import (
    ADVISORY_LOCK_KEY,
    release_advisory_lock,
    run_forecast_ingestion_job,
    try_acquire_advisory_lock,
)


def test_advisory_lock_is_a_documented_positive_bigint():
    assert ADVISORY_LOCK_KEY == 8389469924228033893
    assert 0 < ADVISORY_LOCK_KEY < 2**63


def test_locked_second_job_skips_without_writes(engine, job_session_factory, fetched_at):
    factory = job_session_factory
    with factory() as setup:
        before = setup.scalar(
            select(func.count(IngestionRun.id)).where(IngestionRun.provider == "open-meteo")
        )
        setup.commit()

    lock_connection = engine.connect()
    try:
        assert try_acquire_advisory_lock(lock_connection) is True
        outcome = run_forecast_ingestion_job(
            engine=engine,
            session_factory=factory,
            provider=None,
            settings=get_settings(),
            mode=Mode.LIVE,
            now=fetched_at,
            point_ids=[],
        )
    finally:
        release_advisory_lock(lock_connection)
        lock_connection.close()

    assert outcome.ran is False
    assert outcome.skipped_reason == "locked"

    with factory() as check:
        after = check.scalar(
            select(func.count(IngestionRun.id)).where(IngestionRun.provider == "open-meteo")
        )
    assert after == before


def test_job_runs_and_releases_lock(engine, job_session_factory, fixture_provider, fetched_at):
    factory = job_session_factory
    with factory() as setup:
        region = make_region(setup)
        points = make_points(setup, region)
        point_ids = [point.id for point in points]
        setup.commit()

    outcome = run_forecast_ingestion_job(
        engine=engine,
        session_factory=factory,
        provider=fixture_provider,
        settings=get_settings(),
        mode=Mode.LIVE,
        now=fetched_at,
        point_ids=point_ids,
    )

    assert outcome.ran is True
    assert outcome.outcome is not None
    assert outcome.outcome.status is IngestionStatus.SUCCESS
    assert outcome.outcome.records_upserted == 12

    with factory() as check:
        assert (
            check.scalar(
                select(func.count(WeatherForecast.id)).where(
                    WeatherForecast.point_id.in_(point_ids)
                )
            )
            == 12
        )

    # The lock must have been released for the next tick.
    next_connection = engine.connect()
    try:
        assert try_acquire_advisory_lock(next_connection) is True
    finally:
        release_advisory_lock(next_connection)
        next_connection.close()
