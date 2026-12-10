"""End-to-end adapter+ingest tests with ``respx`` (no live network)."""

from __future__ import annotations

import json

import httpx
import respx
from helpers import make_points, make_region
from sqlalchemy import func, select

from app.core.settings import get_settings
from app.integrations.open_meteo.ingest import ingest_forecast
from app.integrations.open_meteo.provider import OpenMeteoForecastProvider
from app.integrations.open_meteo.types import Mode
from app.models.enums import IngestionStatus
from app.models.weather import WeatherForecast
from app.worker.forecast_job import run_forecast_ingestion_job

ENDPOINT = "https://api.open-meteo.com/v1/forecast"
PROVIDER = "open-meteo"


def _payload(fixture_dir) -> list[dict]:
    raw = json.loads((fixture_dir / "forecast_multi_location.json").read_text(encoding="utf-8"))
    return raw["response"]


def _provider(fetched_at) -> OpenMeteoForecastProvider:
    return OpenMeteoForecastProvider(
        backoff_base=0.0,
        max_attempts=1,
        clock=lambda: fetched_at,
    )


def _point_ids(session):
    region = make_region(session)
    points = make_points(session, region)
    return [point.id for point in points]


def test_http_provider_ingest_writes_expected_rows(session, fetched_at, fixture_dir):
    point_ids = _point_ids(session)
    payload = _payload(fixture_dir)

    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(ENDPOINT).mock(return_value=httpx.Response(200, json=payload))
        outcome = ingest_forecast(
            session,
            _provider(fetched_at),
            mode=Mode.LIVE,
            now=fetched_at,
            point_ids=point_ids,
            close_provider=True,
        )

    assert outcome.status is IngestionStatus.SUCCESS
    assert outcome.records_in == 12
    assert outcome.records_upserted == 12
    assert route.call_count == 1
    assert (
        session.scalar(
            select(func.count(WeatherForecast.id)).where(WeatherForecast.point_id.in_(point_ids))
        )
        == 12
    )


def test_http_batch_error_is_partial(session, fetched_at, fixture_dir):
    point_ids = _point_ids(session)
    payload = _payload(fixture_dir)
    single_location = payload[0]

    with respx.mock(assert_all_called=True) as mock:
        mock.get(ENDPOINT).mock(
            side_effect=[
                httpx.Response(503, json={"error": True}),
                httpx.Response(200, json=[single_location]),
            ]
        )
        outcome = ingest_forecast(
            session,
            _provider(fetched_at),
            mode=Mode.LIVE,
            now=fetched_at,
            batch_size=1,
            point_ids=point_ids,
            close_provider=True,
        )

    assert outcome.status is IngestionStatus.PARTIAL
    assert outcome.records_in == 6
    assert outcome.records_upserted == 6
    assert outcome.error_code == "http_5xx"
    assert (
        session.scalar(
            select(func.count(WeatherForecast.id)).where(WeatherForecast.point_id.in_(point_ids))
        )
        == 6
    )


def test_http_total_failure_marks_run_failed(session, fetched_at):
    point_ids = _point_ids(session)

    with respx.mock(assert_all_called=True) as mock:
        mock.get(ENDPOINT).mock(return_value=httpx.Response(503, json={"error": True}))
        outcome = ingest_forecast(
            session,
            _provider(fetched_at),
            mode=Mode.LIVE,
            now=fetched_at,
            batch_size=1,
            point_ids=point_ids,
            close_provider=True,
        )

    assert outcome.status is IngestionStatus.FAILED
    assert outcome.records_in == 0
    assert outcome.records_upserted == 0
    assert outcome.error_code == "http_5xx"
    assert (
        session.scalar(
            select(func.count(WeatherForecast.id)).where(WeatherForecast.point_id.in_(point_ids))
        )
        == 0
    )


def test_job_uses_the_default_http_provider_under_respx(
    engine, job_session_factory, fetched_at, fixture_dir
):
    factory = job_session_factory
    with factory() as setup:
        region = make_region(setup)
        points = make_points(setup, region)
        point_ids = [point.id for point in points]
        setup.commit()

    payload = _payload(fixture_dir)
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(ENDPOINT).mock(return_value=httpx.Response(200, json=payload))
        job = run_forecast_ingestion_job(
            engine=engine,
            session_factory=factory,
            settings=get_settings(),
            mode=Mode.LIVE,
            now=fetched_at,
            point_ids=point_ids,
        )

    assert job.ran is True
    assert job.outcome is not None
    assert job.outcome.status is IngestionStatus.SUCCESS
    assert job.outcome.records_upserted == 12
    assert route.call_count == 1
