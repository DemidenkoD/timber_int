"""Post-ingest pipeline job tests (T1-23, AC-03, AC-05, NFR-02).

Covers the deterministic forecast → internal alerts → notifications → cases
chain against the isolated PostGIS test database, using only the checked-in
synthetic fixture provider.  No network and no wall clock.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select
from worker_support import (
    AS_OF,
    FETCHED_AT,
    ingest_fixture,
    make_distribution,
    make_point,
    make_region,
    make_species,
    make_stockpile,
    make_threshold,
    make_user,
    seed_alerting_region,
)

from app.core.settings import get_settings
from app.models.cases import AcquisitionOpportunity, OpportunityAlert
from app.models.enums import IngestionStatus, Mode
from app.models.system import Notification
from app.models.weather import AlertKind, WeatherAlert
from app.notifications.schemas import NotificationType
from app.worker import pipeline_job
from app.worker.forecast_job import (
    ADVISORY_LOCK_KEY,
    release_advisory_lock,
    try_acquire_advisory_lock,
)
from app.worker.pipeline_job import (
    PIPELINE_LOCK_KEY,
    PIPELINE_LOCK_KEY_DECIMAL,
    run_post_ingest_pipeline,
)


def _internal_alerts(session, region_id=None) -> int:
    statement = select(func.count(WeatherAlert.id)).where(
        WeatherAlert.alert_kind == AlertKind.INTERNAL
    )
    if region_id is not None:
        statement = statement.where(WeatherAlert.region_id == region_id)
    return session.scalar(statement)


def _alert_new_notifications(session) -> int:
    return session.scalar(
        select(func.count(Notification.id)).where(Notification.type == NotificationType.ALERT_NEW)
    )


def _cases(session, region_id=None) -> list[AcquisitionOpportunity]:
    statement = select(AcquisitionOpportunity)
    if region_id is not None:
        statement = statement.where(AcquisitionOpportunity.region_id == region_id)
    return list(session.scalars(statement))


def _seed_two_point_region(session, *, code: str = "PIPE-AMZ"):
    region = make_region(session, code)
    first = make_point(session, region, 0)
    second = make_point(session, region, 1)
    make_threshold(session, region)
    species = make_species(session, scientific_name="Tectona grandis")
    make_distribution(session, species, region)
    make_stockpile(session, region=region, species=species)
    make_user(session)
    return region, [first, second]


# ---------------------------------------------------------------------------
# Lock and mode guards
# ---------------------------------------------------------------------------


def test_pipeline_lock_key_is_documented_and_distinct():
    assert PIPELINE_LOCK_KEY == PIPELINE_LOCK_KEY_DECIMAL == 8389469924228098416
    assert 0 < PIPELINE_LOCK_KEY < 2**63
    assert PIPELINE_LOCK_KEY != ADVISORY_LOCK_KEY


def test_replay_without_clock_is_skipped(engine, session_factory):
    outcome = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        settings=get_settings(),
        mode=Mode.REPLAY,
        now=None,
    )

    assert outcome.ran is False
    assert outcome.skipped_reason == "replay_mode"
    assert outcome.regions == ()


def test_locked_second_worker_skips(engine, session_factory):
    lock_connection = engine.connect()
    try:
        assert try_acquire_advisory_lock(lock_connection, PIPELINE_LOCK_KEY) is True
        outcome = run_post_ingest_pipeline(
            engine=engine,
            session_factory=session_factory,
            settings=get_settings(),
            mode=Mode.LIVE,
            now=AS_OF,
        )
    finally:
        release_advisory_lock(lock_connection, PIPELINE_LOCK_KEY)
        lock_connection.close()

    assert outcome.ran is False
    assert outcome.skipped_reason == "locked"


# ---------------------------------------------------------------------------
# Happy path and idempotency
# ---------------------------------------------------------------------------


def test_pipeline_creates_alerts_notifications_and_scored_cases(engine, session_factory):
    with session_factory() as setup:
        region, points = _seed_two_point_region(setup)
        setup.commit()

    ingested = ingest_fixture(session_factory, point_ids=[point.id for point in points])
    assert ingested.status is IngestionStatus.SUCCESS
    assert ingested.records_upserted == 12

    outcome = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        settings=get_settings(),
        mode=Mode.LIVE,
        now=AS_OF,
    )

    assert outcome.ran is True
    assert outcome.skipped_reason is None
    assert outcome.errors == 0
    assert len(outcome.regions) == 1
    assert outcome.regions[0].region_id == region.id
    assert outcome.regions[0].coverage == "OK"
    # Six contiguous firing hours per point merge to one alert per point.
    assert outcome.alerts == 2
    assert outcome.regions[0].alerts_created == 2
    assert outcome.cases_created == 1

    with session_factory() as session:
        assert _internal_alerts(session, region.id) == 2
        assert _alert_new_notifications(session) == 2
        cases = _cases(session, region.id)
        assert len(cases) == 1
        case = cases[0]
        assert case.priority_score is not None
        assert case.priority_components
        assert case.priority_components.get("confidence") is not None
        linked_alerts = session.scalar(
            select(func.count(OpportunityAlert.alert_id)).where(
                OpportunityAlert.opportunity_id == case.id
            )
        )
        assert linked_alerts == 2


def test_second_tick_creates_no_duplicates(engine, session_factory):
    with session_factory() as setup:
        region, points = _seed_two_point_region(setup, code="PIPE-IDEMPOTENT")
        setup.commit()

    ingest_fixture(session_factory, point_ids=[point.id for point in points])

    first = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        settings=get_settings(),
        mode=Mode.LIVE,
        now=AS_OF,
    )
    assert first.alerts == 2
    assert first.cases_created == 1

    second = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        settings=get_settings(),
        mode=Mode.LIVE,
        now=AS_OF,
    )

    assert second.ran is True
    assert second.errors == 0
    assert second.alerts == 0
    assert second.cases_created == 0
    assert second.cases_updated == 0
    assert second.regions[0].alerts_unchanged == 2

    with session_factory() as session:
        assert _internal_alerts(session, region.id) == 2
        assert _alert_new_notifications(session) == 2
        assert len(_cases(session, region.id)) == 1


# ---------------------------------------------------------------------------
# Coverage, filtering and fault isolation
# ---------------------------------------------------------------------------


def test_coverage_none_region_produces_no_alerts(engine, session_factory):
    with session_factory() as setup:
        region = make_region(setup, "PIPE-NO-RULES")
        first = make_point(setup, region, 0)
        second = make_point(setup, region, 1)
        setup.commit()

    ingest_fixture(session_factory, point_ids=[first.id, second.id])

    outcome = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        settings=get_settings(),
        mode=Mode.LIVE,
        now=AS_OF,
    )

    assert outcome.ran is True
    assert outcome.errors == 0
    assert len(outcome.regions) == 1
    assert outcome.regions[0].coverage == "NONE"
    assert outcome.alerts == 0
    assert outcome.cases_created == 0
    with session_factory() as session:
        assert _internal_alerts(session, region.id) == 0


def test_region_ids_filter_limits_processed_regions(engine, session_factory):
    with session_factory() as setup:
        selected, selected_point, _ = seed_alerting_region(
            setup, code="PIPE-SELECTED", point_index=0
        )
        other, other_point, _ = seed_alerting_region(setup, code="PIPE-OTHER", point_index=1)
        setup.commit()

    ingest_fixture(session_factory, point_ids=[selected_point.id, other_point.id])

    outcome = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        settings=get_settings(),
        mode=Mode.LIVE,
        now=AS_OF,
        region_ids=[selected.id],
    )

    assert outcome.ran is True
    assert [result.region_id for result in outcome.regions] == [selected.id]
    assert outcome.alerts == 1
    assert outcome.cases_created == 1
    with session_factory() as session:
        assert _internal_alerts(session, selected.id) == 1
        assert _internal_alerts(session, other.id) == 0
        assert len(_cases(session, selected.id)) == 1
        assert _cases(session, other.id) == []


def test_per_region_failure_is_counted_and_other_regions_commit(
    engine, session_factory, monkeypatch
):
    with session_factory() as setup:
        good, good_point, _ = seed_alerting_region(setup, code="AAA-GOOD", point_index=0)
        bad, bad_point, _ = seed_alerting_region(setup, code="ZZZ-BAD", point_index=1)
        setup.commit()

    ingest_fixture(session_factory, point_ids=[good_point.id, bad_point.id])

    real_correlate = pipeline_job.correlate_region

    def flaky_correlate(session, region, *, mode, now):
        if region.code == "ZZZ-BAD":
            raise RuntimeError("simulated correlation failure")
        return real_correlate(session, region, mode=mode, now=now)

    monkeypatch.setattr(pipeline_job, "correlate_region", flaky_correlate)

    outcome = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        settings=get_settings(),
        mode=Mode.LIVE,
        now=AS_OF,
    )

    assert outcome.ran is True
    assert outcome.errors == 1
    assert len(outcome.regions) == 2
    by_region = {result.region_id: result for result in outcome.regions}
    assert by_region[bad.id].error_type == "RuntimeError"
    assert by_region[good.id].error_type is None
    assert outcome.alerts == 1
    assert outcome.cases_created == 1
    with session_factory() as session:
        assert _internal_alerts(session, good.id) == 1
        assert _internal_alerts(session, bad.id) == 0
        assert len(_cases(session, good.id)) == 1
        assert _cases(session, bad.id) == []


def test_unknown_explicit_region_is_ignored(engine, session_factory):
    missing = uuid.uuid4()
    outcome = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        settings=get_settings(),
        mode=Mode.LIVE,
        now=AS_OF,
        region_ids=[missing],
    )

    assert outcome.ran is True
    assert outcome.errors == 0
    assert outcome.regions == ()
    assert outcome.alerts == 0


@pytest.mark.parametrize("mode", [Mode.LIVE, Mode.REPLAY])
def test_pipeline_never_mixes_modes(engine, session_factory, mode):
    """A run only reads rows of its own mode; the other namespace stays empty."""

    with session_factory() as setup:
        region, point, _ = seed_alerting_region(
            setup, code=f"PIPE-{mode.value}", mode=mode, point_index=0
        )
        other_region, other_point, _ = seed_alerting_region(
            setup, code=f"PIPE-{mode.value}-PEER", mode=mode, point_index=1
        )
        setup.commit()

    ingest_fixture(session_factory, mode=mode, point_ids=[point.id, other_point.id])

    outcome = run_post_ingest_pipeline(
        engine=engine,
        session_factory=session_factory,
        settings=get_settings(),
        mode=mode,
        # REPLAY gets an explicit scenario clock (T1-19 owns the real one).
        now=AS_OF if mode is Mode.LIVE else FETCHED_AT,
    )

    assert outcome.ran is True
    assert outcome.errors == 0
    assert {result.region_id for result in outcome.regions} == {region.id, other_region.id}
    assert outcome.alerts == 2
    with session_factory() as session:
        assert _internal_alerts(session, region.id) == 1
        assert _internal_alerts(session, other_region.id) == 1
        live_alerts = session.scalar(
            select(func.count(WeatherAlert.id)).where(
                WeatherAlert.alert_kind == AlertKind.INTERNAL,
                WeatherAlert.mode == Mode.LIVE,
            )
        )
        replay_alerts = session.scalar(
            select(func.count(WeatherAlert.id)).where(
                WeatherAlert.alert_kind == AlertKind.INTERNAL,
                WeatherAlert.mode == Mode.REPLAY,
            )
        )
        if mode is Mode.LIVE:
            assert live_alerts == 2 and replay_alerts == 0
        else:
            assert replay_alerts == 2 and live_alerts == 0
