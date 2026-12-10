"""Open-Meteo ingestion job tests (P1-04, NFR-02, AC-02, AC-08).

No live network: the checked-in synthetic fixture provider and deterministic
provider doubles are used. Database tests run inside a rolled-back transaction.
"""

from __future__ import annotations

from datetime import timedelta

from helpers import ScriptedForecastProvider, make_points, make_records, make_region
from sqlalchemy import func, select

from app.integrations.open_meteo.fixture_provider import FixtureForecastProvider
from app.integrations.open_meteo.ingest import ingest_forecast
from app.integrations.open_meteo.types import BatchError, ForecastBatch, Mode
from app.models.enums import IngestionStatus
from app.models.weather import IngestionRun, WeatherForecast

PROVIDER = "open-meteo"


def _ids(points) -> list:
    return [point.id for point in points]


def _count(session, point_ids) -> int:
    return session.scalar(
        select(func.count(WeatherForecast.id)).where(WeatherForecast.point_id.in_(point_ids))
    )


def test_happy_path_writes_rows_and_counts(session, fixture_provider, fetched_at):
    region = make_region(session)
    points = make_points(session, region)
    point_ids = _ids(points)

    outcome = ingest_forecast(
        session,
        fixture_provider,
        mode=Mode.LIVE,
        now=fetched_at,
        point_ids=point_ids,
    )

    assert outcome.status is IngestionStatus.SUCCESS
    assert outcome.records_in == 12
    assert outcome.records_upserted == 12
    assert outcome.error_code is None
    assert _count(session, point_ids) == 12

    run = session.get(IngestionRun, outcome.run_id)
    assert run is not None
    assert run.status is IngestionStatus.SUCCESS
    assert run.records_in == 12
    assert run.records_upserted == 12
    assert run.finished_at is not None
    assert run.mode.value == "LIVE"

    rows = session.scalars(
        select(WeatherForecast).where(WeatherForecast.point_id.in_(point_ids))
    ).all()
    assert all(row.ingestion_run_id == outcome.run_id for row in rows)
    assert all(row.provider == PROVIDER for row in rows)
    assert all(row.fetched_at == fetched_at for row in rows)
    assert all(row.valid_to > row.valid_from for row in rows)
    assert {row.valid_from.hour for row in rows} == {0, 1, 2, 3, 4, 5}


def test_ingest_requests_one_extra_timestep_for_the_exact_plus_72h_row(session, fetched_at):
    """``forecast_hours`` counts timesteps from the current hour.

    A 72-timestep response ends at ``now + 71h``; the read contract selects the
    exact ``now + 72h`` row, so the ingestion boundary asks for 73.
    """

    region = make_region(session)
    points = make_points(session, region)
    point_ids = _ids(points)

    def responder(batch_points, mode, ingestion_run_id):
        ids = tuple(point.id for point in batch_points)
        return ForecastBatch(
            records=make_records(
                ids,
                fetched_at=fetched_at,
                mode=mode,
                ingestion_run_id=ingestion_run_id,
            ),
            current={},
            partial=False,
            errors=(),
            fetched_at=fetched_at,
            source=PROVIDER,
            mode=mode,
        )

    provider = ScriptedForecastProvider(responder)

    ingest_forecast(
        session,
        provider,
        mode=Mode.LIVE,
        now=fetched_at,
        horizon_hours=72,
        point_ids=point_ids,
    )

    assert provider.calls[0][1] == 73


def test_second_identical_run_upserts_without_duplicates(session, fetched_at):
    region = make_region(session)
    points = make_points(session, region)
    point_ids = _ids(points)

    first = ingest_forecast(
        session,
        FixtureForecastProvider(fetched_at=fetched_at, mode=Mode.LIVE),
        mode=Mode.LIVE,
        now=fetched_at,
        point_ids=point_ids,
    )
    later = fetched_at + timedelta(hours=1)
    second = ingest_forecast(
        session,
        FixtureForecastProvider(fetched_at=later, mode=Mode.LIVE),
        mode=Mode.LIVE,
        now=later,
        point_ids=point_ids,
    )

    assert first.records_upserted == second.records_upserted == 12
    assert _count(session, point_ids) == 12
    runs = session.scalars(select(IngestionRun).where(IngestionRun.provider == PROVIDER)).all()
    assert len(runs) == 2

    rows = session.scalars(
        select(WeatherForecast).where(WeatherForecast.point_id.in_(point_ids))
    ).all()
    assert all(row.ingestion_run_id == second.run_id for row in rows)
    assert all(row.fetched_at == later for row in rows)


def test_missing_provider_values_stay_null(session, fetched_at):
    region = make_region(session)
    points = make_points(session, region)
    point_ids = _ids(points)
    provider = FixtureForecastProvider(
        fetched_at=fetched_at,
        filename="forecast_multi_location_missing.json",
        mode=Mode.LIVE,
    )

    outcome = ingest_forecast(
        session, provider, mode=Mode.LIVE, now=fetched_at, point_ids=point_ids
    )

    assert outcome.status is IngestionStatus.SUCCESS
    rows = session.scalars(
        select(WeatherForecast).where(WeatherForecast.point_id.in_(point_ids))
    ).all()
    assert rows
    assert any(row.temperature_c is None for row in rows)
    assert any(row.wind_gust_kmh is None for row in rows)
    assert any(row.weather_code is None for row in rows)


def test_other_modes_and_points_are_not_deleted(session, fetched_at):
    live_region = make_region(session, mode=Mode.LIVE)
    live_points = make_points(session, live_region)
    replay_region = make_region(session, mode=Mode.REPLAY)
    replay_points = make_points(session, replay_region)

    replay_outcome = ingest_forecast(
        session,
        FixtureForecastProvider(fetched_at=fetched_at, mode=Mode.REPLAY),
        mode=Mode.REPLAY,
        now=fetched_at,
        point_ids=_ids(replay_points),
    )
    live_outcome = ingest_forecast(
        session,
        FixtureForecastProvider(fetched_at=fetched_at, mode=Mode.LIVE),
        mode=Mode.LIVE,
        now=fetched_at,
        point_ids=_ids(live_points),
    )

    assert replay_outcome.status is IngestionStatus.SUCCESS
    assert live_outcome.status is IngestionStatus.SUCCESS
    assert _count(session, _ids(live_points)) == 12
    assert _count(session, _ids(replay_points)) == 12
    assert session.get(IngestionRun, replay_outcome.run_id).mode.value == "REPLAY"
    assert session.get(IngestionRun, live_outcome.run_id).mode.value == "LIVE"


def _two_point_responder(fetched_at, failing_id):
    def responder(points, mode, ingestion_run_id):
        point = points[0]
        if point.id == failing_id:
            return ForecastBatch(
                records=(),
                current={},
                partial=False,
                errors=(BatchError(code="http_5xx", message="provider error"),),
                fetched_at=fetched_at,
                mode=mode,
            )
        return ForecastBatch(
            records=make_records(
                (point.id,),
                fetched_at=fetched_at,
                mode=mode,
                ingestion_run_id=ingestion_run_id,
            ),
            current={},
            partial=False,
            errors=(),
            fetched_at=fetched_at,
            mode=mode,
        )

    return responder


def test_batch_error_is_partial_and_good_points_are_stored(session, fetched_at):
    region = make_region(session)
    points = make_points(session, region)
    failing_id = str(points[0].id)

    provider = ScriptedForecastProvider(_two_point_responder(fetched_at, failing_id))
    outcome = ingest_forecast(
        session,
        provider,
        mode=Mode.LIVE,
        now=fetched_at,
        batch_size=1,
        point_ids=_ids(points),
    )

    assert outcome.status is IngestionStatus.PARTIAL
    assert outcome.records_in == 2
    assert outcome.records_upserted == 2
    assert outcome.error_code == "http_5xx"
    assert _count(session, _ids(points)) == 2
    run = session.get(IngestionRun, outcome.run_id)
    assert run.status is IngestionStatus.PARTIAL
    assert run.error_code == "http_5xx"
    assert run.error_detail is not None


def test_raised_batch_exception_is_isolated(session, fetched_at):
    region = make_region(session)
    points = make_points(session, region)
    failing_id = str(points[0].id)

    def responder(point_batch, mode, ingestion_run_id):
        point = point_batch[0]
        if point.id == failing_id:
            raise RuntimeError("synthetic transport failure")
        return ForecastBatch(
            records=make_records(
                (point.id,),
                fetched_at=fetched_at,
                mode=mode,
                ingestion_run_id=ingestion_run_id,
            ),
            current={},
            partial=False,
            errors=(),
            fetched_at=fetched_at,
            mode=mode,
        )

    outcome = ingest_forecast(
        session,
        ScriptedForecastProvider(responder),
        mode=Mode.LIVE,
        now=fetched_at,
        batch_size=1,
        point_ids=_ids(points),
    )

    assert outcome.status is IngestionStatus.PARTIAL
    assert outcome.records_upserted == 2
    assert outcome.error_code == "fetch_error"
    assert _count(session, _ids(points)) == 2


def test_total_failure_marks_run_failed(session, fetched_at):
    region = make_region(session)
    points = make_points(session, region)

    def responder(point_batch, mode, ingestion_run_id):
        return ForecastBatch(
            records=(),
            current={},
            partial=False,
            errors=(BatchError(code="timeout", message="synthetic timeout"),),
            fetched_at=fetched_at,
            mode=mode,
        )

    outcome = ingest_forecast(
        session,
        ScriptedForecastProvider(responder),
        mode=Mode.LIVE,
        now=fetched_at,
        batch_size=1,
        point_ids=_ids(points),
    )

    assert outcome.status is IngestionStatus.FAILED
    assert outcome.records_in == 0
    assert outcome.records_upserted == 0
    assert outcome.error_code == "timeout"
    assert _count(session, _ids(points)) == 0
    run = session.get(IngestionRun, outcome.run_id)
    assert run.status is IngestionStatus.FAILED
    assert run.finished_at is not None


def test_no_points_is_success_with_zero_counts(session, fetched_at):
    outcome = ingest_forecast(
        session,
        FixtureForecastProvider(fetched_at=fetched_at),
        mode=Mode.LIVE,
        now=fetched_at,
        point_ids=[],
    )

    assert outcome.status is IngestionStatus.SUCCESS
    assert outcome.records_in == 0
    assert outcome.records_upserted == 0
    assert outcome.points == 0


def test_points_are_loaded_from_active_live_regions(session, fetched_at):
    live_region = make_region(session, mode=Mode.LIVE)
    live_points = make_points(session, live_region)
    inactive_region = make_region(session, mode=Mode.LIVE, active=False)
    inactive_points = make_points(session, inactive_region)
    replay_region = make_region(session, mode=Mode.REPLAY)
    replay_points = make_points(session, replay_region)

    seen: list[tuple[str, ...]] = []

    def responder(point_batch, mode, ingestion_run_id):
        seen.append(tuple(point.id for point in point_batch))
        return ForecastBatch(
            records=make_records(
                tuple(point.id for point in point_batch),
                fetched_at=fetched_at,
                mode=mode,
                ingestion_run_id=ingestion_run_id,
            ),
            current={},
            partial=False,
            errors=(),
            fetched_at=fetched_at,
            mode=mode,
        )

    ingest_forecast(
        session,
        ScriptedForecastProvider(responder),
        mode=Mode.LIVE,
        now=fetched_at,
    )

    loaded = {point_id for call in seen for point_id in call}
    assert {str(point.id) for point in live_points}.issubset(loaded)
    assert not ({str(point.id) for point in inactive_points} & loaded)
    assert not ({str(point.id) for point in replay_points} & loaded)
