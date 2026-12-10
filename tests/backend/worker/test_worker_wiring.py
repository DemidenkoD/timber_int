"""Worker wiring tests: ingest tick drives the post-ingest pipeline (T1-23).

The ingest job must run the pipeline in the same tick while still holding the
ingest lock, skip it on a FAILED ingest, and never raise into APScheduler.  The
pipeline callable is injectable; one test also exercises the real default
end-to-end.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from worker_support import (
    AS_OF,
    FETCHED_AT,
    make_distribution,
    make_point,
    make_region,
    make_species,
    make_stockpile,
    make_threshold,
    make_user,
)

from app.core.settings import get_settings
from app.integrations.open_meteo.fixture_provider import FixtureForecastProvider
from app.integrations.open_meteo.types import ForecastBatch, ForecastPoint, Mode
from app.models.cases import AcquisitionOpportunity
from app.models.enums import IngestionStatus
from app.models.weather import AlertKind, WeatherAlert
from app.worker.forecast_job import run_forecast_ingestion_job
from app.worker.pipeline_job import PipelineOutcome


class FailingProvider:
    """A provider whose every batch fetch raises (deterministic FAILED ingest)."""

    async def fetch(
        self,
        points: Sequence[ForecastPoint],
        horizon_hours: int = 72,
        mode: Mode | None = None,
        *,
        ingestion_run_id: str | None = None,
    ) -> ForecastBatch:
        raise RuntimeError("simulated provider outage")


class RecordingPipeline:
    """Records the arguments of each pipeline call; returns a fixed outcome."""

    def __init__(self, outcome: PipelineOutcome | None = None) -> None:
        self.outcome = outcome or PipelineOutcome(ran=True)
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> PipelineOutcome:
        self.calls.append(kwargs)
        return self.outcome


def _seed_point_region(session, *, code: str = "WIRE-AMZ"):
    region = make_region(session, code)
    first = make_point(session, region, 0)
    second = make_point(session, region, 1)
    make_threshold(session, region)
    species = make_species(session, scientific_name="Tectona grandis")
    make_distribution(session, species, region)
    make_stockpile(session, region=region, species=species)
    make_user(session)
    return region, [first, second]


def _count_alerts(session) -> int:
    return session.scalar(
        select(func.count(WeatherAlert.id)).where(WeatherAlert.alert_kind == AlertKind.INTERNAL)
    )


def test_successful_ingest_runs_injected_pipeline_in_same_tick(engine, session_factory):
    with session_factory() as setup:
        _seed_point_region(setup, code="WIRE-OK")
        setup.commit()

    provider = FixtureForecastProvider(fetched_at=FETCHED_AT, mode=Mode.LIVE)
    fake = RecordingPipeline(PipelineOutcome(ran=True, alerts=7, cases_created=1))

    outcome = run_forecast_ingestion_job(
        engine=engine,
        session_factory=session_factory,
        provider=provider,
        settings=get_settings(),
        mode=Mode.LIVE,
        now=AS_OF,
        pipeline=fake,
    )

    assert outcome.ran is True
    assert outcome.outcome is not None
    assert outcome.outcome.status is IngestionStatus.SUCCESS
    assert len(fake.calls) == 1
    assert fake.calls[0]["mode"] is Mode.LIVE
    assert fake.calls[0]["now"] == AS_OF
    assert fake.calls[0]["engine"] is engine
    assert fake.calls[0]["session_factory"] is session_factory
    assert outcome.pipeline is fake.outcome
    assert outcome.pipeline_error_type is None


def test_failed_ingest_skips_pipeline(engine, session_factory):
    with session_factory() as setup:
        _seed_point_region(setup, code="WIRE-FAIL")
        setup.commit()

    fake = RecordingPipeline()

    outcome = run_forecast_ingestion_job(
        engine=engine,
        session_factory=session_factory,
        provider=FailingProvider(),
        settings=get_settings(),
        mode=Mode.LIVE,
        now=AS_OF,
        pipeline=fake,
    )

    assert outcome.ran is True
    assert outcome.outcome is not None
    assert outcome.outcome.status is IngestionStatus.FAILED
    assert fake.calls == []
    assert outcome.pipeline is None
    with session_factory() as session:
        assert _count_alerts(session) == 0


def test_replay_tick_without_provider_skips_pipeline(engine, session_factory):
    fake = RecordingPipeline()

    outcome = run_forecast_ingestion_job(
        engine=engine,
        session_factory=session_factory,
        provider=None,
        settings=get_settings(),
        mode=Mode.REPLAY,
        now=None,
        pipeline=fake,
    )

    assert outcome.ran is False
    assert outcome.skipped_reason == "replay_mode"
    assert fake.calls == []


def test_replay_ingest_without_scenario_clock_still_hands_none_to_pipeline(engine, session_factory):
    """The pipeline, not the ingest job, owns the REPLAY clock guard (T1-19)."""

    with session_factory() as setup:
        _seed_point_region(setup, code="WIRE-REPLAY-CLOCK")
        setup.commit()

    fake = RecordingPipeline(PipelineOutcome(ran=False, skipped_reason="replay_mode"))
    provider = FixtureForecastProvider(fetched_at=FETCHED_AT, mode=Mode.REPLAY)

    outcome = run_forecast_ingestion_job(
        engine=engine,
        session_factory=session_factory,
        provider=provider,
        settings=get_settings(),
        mode=Mode.REPLAY,
        now=None,
        pipeline=fake,
    )

    assert outcome.ran is True
    assert len(fake.calls) == 1
    assert fake.calls[0]["now"] is None
    assert outcome.pipeline is not None
    assert outcome.pipeline.skipped_reason == "replay_mode"


def test_pipeline_exception_does_not_escape_scheduler(engine, session_factory):
    with session_factory() as setup:
        _seed_point_region(setup, code="WIRE-RAISE")
        setup.commit()

    def exploding_pipeline(**kwargs: Any) -> PipelineOutcome:
        raise RuntimeError("pipeline programming error")

    provider = FixtureForecastProvider(fetched_at=FETCHED_AT, mode=Mode.LIVE)

    outcome = run_forecast_ingestion_job(
        engine=engine,
        session_factory=session_factory,
        provider=provider,
        settings=get_settings(),
        mode=Mode.LIVE,
        now=AS_OF,
        pipeline=exploding_pipeline,
    )

    assert outcome.ran is True
    assert outcome.outcome is not None
    assert outcome.outcome.status is IngestionStatus.SUCCESS
    assert outcome.pipeline is None
    assert outcome.pipeline_error_type == "RuntimeError"


def test_default_pipeline_runs_end_to_end(engine, session_factory):
    """The production default (no injected callable) closes the demo chain."""

    with session_factory() as setup:
        region = make_region(setup, "WIRE-E2E")
        first = make_point(setup, region, 0)
        second = make_point(setup, region, 1)
        make_threshold(setup, region)
        species = make_species(setup, scientific_name="Tectona grandis")
        make_distribution(setup, species, region)
        make_stockpile(setup, region=region, species=species)
        make_user(setup)
        setup.commit()

    provider = FixtureForecastProvider(fetched_at=FETCHED_AT, mode=Mode.LIVE)

    outcome = run_forecast_ingestion_job(
        engine=engine,
        session_factory=session_factory,
        provider=provider,
        settings=get_settings(),
        mode=Mode.LIVE,
        now=AS_OF,
        point_ids=[first.id, second.id],
    )

    assert outcome.ran is True
    assert outcome.outcome is not None
    assert outcome.outcome.status is IngestionStatus.SUCCESS
    assert outcome.pipeline is not None
    assert outcome.pipeline_error_type is None
    assert outcome.pipeline.ran is True
    assert outcome.pipeline.alerts == 2
    assert outcome.pipeline.cases_created == 1

    with session_factory() as session:
        assert _count_alerts(session) == 2
        assert session.scalar(select(func.count(AcquisitionOpportunity.id))) == 1


def test_second_ingest_tick_adds_no_duplicate_alerts_or_cases(engine, session_factory):
    with session_factory() as setup:
        region = make_region(setup, "WIRE-TWICE")
        first = make_point(setup, region, 0)
        second = make_point(setup, region, 1)
        make_threshold(setup, region)
        species = make_species(setup, scientific_name="Tectona grandis")
        make_distribution(setup, species, region)
        make_stockpile(setup, region=region, species=species)
        make_user(setup)
        setup.commit()

    def tick(at: datetime):
        return run_forecast_ingestion_job(
            engine=engine,
            session_factory=session_factory,
            provider=FixtureForecastProvider(fetched_at=at, mode=Mode.LIVE),
            settings=get_settings(),
            mode=Mode.LIVE,
            now=at,
            point_ids=[first.id, second.id],
        )

    first_tick = tick(AS_OF)
    second_tick = tick(AS_OF)

    assert first_tick.pipeline is not None
    assert second_tick.pipeline is not None
    assert first_tick.pipeline.alerts == 2
    assert second_tick.pipeline.alerts == 0
    assert second_tick.pipeline.cases_created == 0

    with session_factory() as session:
        assert _count_alerts(session) == 2
        assert session.scalar(select(func.count(AcquisitionOpportunity.id))) == 1
