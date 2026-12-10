"""The S1 storm replay scenario (T1-19, AC-06/AC-17).

The scenario runs against the real migrated PostGIS schema, the checked-in seed
dataset loaded in the REPLAY namespace and the checked-in storm fixture. Nothing
here reads the wall clock or calls a provider.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from replay_support import (
    SCENARIO_FILENAME,
    catalogue_state,
    live_cases,
    replay_alerts,
    replay_cases,
    run_pipeline,
    run_scenario,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    AcquisitionOpportunity,
    AuditLog,
    CaseSpeciesLine,
    Contractor,
    IngestionRun,
    Notification,
    PriorityWeightVersion,
    Region,
    RuleThreshold,
    SpeciesStockpile,
    StockpileMovement,
    TimberSpecies,
    WeatherAlert,
    WeatherForecast,
)
from app.models.enums import IngestionStatus, Mode, OpportunityStatus
from app.seed.loader import load_seed

pytestmark = pytest.mark.db


def _live_count(session: Session, model) -> int:
    live_only = select(func.count()).select_from(model).where(model.mode == Mode.LIVE)
    return session.scalar(live_only) or 0


def test_s1_storm_creates_one_replay_case(
    engine, session_factory, seed_fixtures_dir, replay_fixtures_dir
) -> None:
    run = run_scenario(
        engine,
        session_factory,
        seed_fixtures_dir=seed_fixtures_dir,
        replay_fixtures_dir=replay_fixtures_dir,
        filename=SCENARIO_FILENAME,
    )
    descriptor = run.descriptor
    clock = run.clock
    ingested = run.ingested
    outcome = run.outcome

    assert ingested.status is IngestionStatus.SUCCESS
    assert ingested.records_upserted == 6
    assert outcome.ran is True
    assert outcome.errors == 0
    assert outcome.alerts == 1
    assert outcome.cases_created == descriptor["expect"]["cases_created"] == 1

    with session_factory() as session:
        cases = replay_cases(session)
        assert len(cases) == 1
        case = cases[0]
        # A correlated case enters the five-state lifecycle at OPEN (D-91).
        assert case.status is OpportunityStatus.OPEN
        assert case.status.value == descriptor["expect"]["case_status"]
        # The scenario clock, not the wall clock, stamped the row (AC-17).
        assert case.created_at == clock
        assert case.dedup_key
        # One hazard is one case: the matching species become lines, not cases.
        lines = set(
            session.scalars(
                select(TimberSpecies.scientific_name)
                .join(CaseSpeciesLine, CaseSpeciesLine.species_id == TimberSpecies.id)
                .where(
                    CaseSpeciesLine.opportunity_id == case.id,
                    CaseSpeciesLine.mode == Mode.REPLAY,
                )
            )
        )
        assert lines == set(descriptor["expect"]["case_species"])

        alerts = replay_alerts(session)
        assert len(alerts) == 1
        alert = alerts[0]
        assert alert.rule_id == descriptor["storm"]["threshold_rule_id"] == "SEA-GUST-01"
        assert alert.fetched_at == clock
        assert alert.mode is Mode.REPLAY

        assert live_cases(session) == []


def test_pipeline_clock_drives_the_window_without_a_wall_clock(
    engine, session_factory, seed_fixtures_dir, replay_fixtures_dir
) -> None:
    first_run = run_scenario(
        engine,
        session_factory,
        seed_fixtures_dir=seed_fixtures_dir,
        replay_fixtures_dir=replay_fixtures_dir,
        filename=SCENARIO_FILENAME,
    )
    clock = first_run.clock
    region_id = first_run.region_id
    assert first_run.outcome.cases_created == 1

    # A later clock is outside the stored 00:00-06:00 forecast window, so a
    # wall-clock fallback (or ignoring the argument) would not produce this.
    later = datetime(2026, 12, 7, 0, 0, tzinfo=UTC)
    second = run_pipeline(engine, session_factory, region_id=region_id, clock=later)

    assert second.ran is True
    assert second.alerts == 0
    assert second.cases_created == 0

    with session_factory() as session:
        assert {case.created_at for case in replay_cases(session)} == {clock}


def test_replay_scenario_never_writes_live_rows(
    engine, session_factory, seed_fixtures_dir, replay_fixtures_dir
) -> None:
    """Seed a LIVE database, then prove a full scenario reset leaves it byte-identical.

    This snapshots every column of the shared catalogue (not just counts) and
    every LIVE mode-bearing table count before the reset, so a silent catalogue
    rewrite or a new LIVE row fails the test.
    """

    with session_factory() as session:
        load_seed(session, fixtures_dir=seed_fixtures_dir)
        session.commit()

    live_models = (
        Region,
        Contractor,
        SpeciesStockpile,
        StockpileMovement,
        AcquisitionOpportunity,
        CaseSpeciesLine,
        WeatherAlert,
        WeatherForecast,
        IngestionRun,
        Notification,
        AuditLog,
        RuleThreshold,
        PriorityWeightVersion,
    )
    with session_factory() as session:
        catalogue_before = catalogue_state(session)
        live_before = {model.__name__: _live_count(session, model) for model in live_models}

    run_scenario(
        engine,
        session_factory,
        seed_fixtures_dir=seed_fixtures_dir,
        replay_fixtures_dir=replay_fixtures_dir,
        filename=SCENARIO_FILENAME,
    )

    with session_factory() as session:
        assert catalogue_state(session) == catalogue_before
        for model in live_models:
            assert _live_count(session, model) == live_before[model.__name__], model.__name__


def test_replay_scenario_makes_no_network_call(
    engine, session_factory, seed_fixtures_dir, replay_fixtures_dir, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    from app.integrations.open_meteo.provider import OpenMeteoForecastProvider

    def _forbidden(*args, **kwargs):
        raise AssertionError("replay must not construct the live provider")

    async def _no_network(*args, **kwargs):
        raise AssertionError("replay must not perform an HTTP request")

    monkeypatch.setattr(OpenMeteoForecastProvider, "__init__", _forbidden)
    monkeypatch.setattr(httpx.AsyncClient, "send", _no_network)

    run = run_scenario(
        engine,
        session_factory,
        seed_fixtures_dir=seed_fixtures_dir,
        replay_fixtures_dir=replay_fixtures_dir,
        filename=SCENARIO_FILENAME,
    )

    assert run.ingested.status is IngestionStatus.SUCCESS
    assert run.outcome.cases_created == 1
