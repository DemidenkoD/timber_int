"""Integration-health endpoint tests (P1-15, AC-08, C-09)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from freezegun import freeze_time
from helpers import make_points, make_region
from sqlalchemy import delete

from app.db.session import get_session
from app.integrations.open_meteo.routes import require_auth, router
from app.models.enums import IngestionStatus
from app.models.enums import Mode as DbMode
from app.models.weather import IngestionRun, WeatherForecast

PROVIDER = "open-meteo"
URL = "/api/v1/integrations/open-meteo/health"


def _app(session, *, authenticated: bool = True) -> FastAPI:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_session] = lambda: session
    if authenticated:
        app.dependency_overrides[require_auth] = lambda: object()
    return app


@pytest.fixture()
def client(session):
    with TestClient(_app(session)) as test_client:
        yield test_client


def _clear_open_meteo(session) -> None:
    session.execute(delete(WeatherForecast).where(WeatherForecast.provider == PROVIDER))
    session.execute(delete(IngestionRun).where(IngestionRun.provider == PROVIDER))
    session.flush()


def _seed_run(
    session,
    *,
    status: IngestionStatus,
    fetched_at: datetime,
    started_at: datetime | None = None,
    mode: DbMode = DbMode.LIVE,
):
    region = make_region(session, mode=mode)
    points = make_points(session, region)
    started_at = started_at or fetched_at
    run = IngestionRun(
        provider=PROVIDER,
        started_at=started_at,
        finished_at=None if status is IngestionStatus.RUNNING else started_at,
        status=status,
        records_in=2,
        records_upserted=0 if status is IngestionStatus.FAILED else 2,
        error_code=(
            "http_5xx" if status in {IngestionStatus.PARTIAL, IngestionStatus.FAILED} else None
        ),
        error_detail=(
            "synthetic provider error"
            if status in {IngestionStatus.PARTIAL, IngestionStatus.FAILED}
            else None
        ),
        mode=mode,
    )
    session.add(run)
    session.flush()

    point = points[0]
    valid_from = fetched_at.replace(minute=0, second=0, microsecond=0)
    session.add(
        WeatherForecast(
            point_id=point.id,
            provider=PROVIDER,
            fetched_at=fetched_at,
            valid_from=valid_from,
            valid_to=valid_from + timedelta(hours=1),
            temperature_c=25.0,
            wind_speed_kmh=10.0,
            wind_gust_kmh=18.0,
            precipitation_mm=0.0,
            weather_code=1,
            ingestion_run_id=run.id,
            mode=mode,
        )
    )
    session.flush()
    return run, point


@freeze_time("2026-12-06T12:00:00Z")
def test_no_data_is_an_explicit_state(client, session):
    _clear_open_meteo(session)

    body = client.get(URL).json()

    assert body["state"] == "NO_DATA"
    assert body["last_run"] is None
    assert body["provider"] == PROVIDER
    assert body["configured_interval_minutes"] == 60
    assert body["stale_after_minutes"] == 120
    assert [item["mode"] for item in body["freshness"]] == ["LIVE", "REPLAY"]
    assert all(item["row_count"] == 0 for item in body["freshness"])


@freeze_time("2026-12-06T12:00:00Z")
def test_fresh_successful_run_is_ok(client, session):
    _clear_open_meteo(session)
    now = datetime.now(UTC)
    _seed_run(session, status=IngestionStatus.SUCCESS, fetched_at=now)

    body = client.get(URL).json()

    assert body["state"] == "OK"
    assert body["last_run"]["status"] == "SUCCESS"
    assert body["last_run"]["records_in"] == 2
    assert body["last_run"]["records_upserted"] == 2
    assert body["freshness"][0]["mode"] == "LIVE"
    assert body["freshness"][0]["row_count"] == 1
    assert body["freshness"][0]["stale"] is False


@freeze_time("2026-12-06T12:00:00Z")
def test_stale_forecast_is_degraded(client, session):
    _clear_open_meteo(session)
    old = datetime.now(UTC) - timedelta(hours=3)
    _seed_run(session, status=IngestionStatus.SUCCESS, fetched_at=old)

    body = client.get(URL).json()

    assert body["state"] == "DEGRADED"
    assert body["freshness"][0]["stale"] is True
    assert body["freshness"][0]["age_minutes"] >= 120


@freeze_time("2026-12-06T12:00:00Z")
def test_partial_run_is_degraded(client, session):
    _clear_open_meteo(session)
    now = datetime.now(UTC)
    _seed_run(session, status=IngestionStatus.PARTIAL, fetched_at=now)

    body = client.get(URL).json()

    assert body["state"] == "DEGRADED"
    assert body["last_run"]["status"] == "PARTIAL"
    assert body["last_run"]["error_code"] == "http_5xx"


@freeze_time("2026-12-06T12:00:00Z")
def test_failed_run_is_failed_with_last_good_retained(client, session):
    _clear_open_meteo(session)
    now = datetime.now(UTC)
    _seed_run(session, status=IngestionStatus.FAILED, fetched_at=now)

    body = client.get(URL).json()

    assert body["state"] == "FAILED"
    assert body["last_run"]["status"] == "FAILED"
    assert body["freshness"][0]["row_count"] == 1


@freeze_time("2026-12-06T12:00:00Z")
def test_running_run_is_degraded(client, session):
    _clear_open_meteo(session)
    now = datetime.now(UTC)
    _seed_run(session, status=IngestionStatus.RUNNING, fetched_at=now)

    body = client.get(URL).json()

    assert body["state"] == "DEGRADED"
    assert body["last_run"]["status"] == "RUNNING"


@freeze_time("2026-12-06T12:00:00Z")
def test_endpoint_requires_authentication(session):
    _clear_open_meteo(session)
    with TestClient(_app(session, authenticated=False)) as test_client:
        response = test_client.get(URL)

    assert response.status_code == 401
    assert response.headers.get("WWW-Authenticate") == "Bearer"


@freeze_time("2026-12-06T12:00:00Z")
def test_failed_run_without_last_good_is_failed(client, session):
    _clear_open_meteo(session)
    now = datetime.now(UTC)
    session.add(
        IngestionRun(
            provider=PROVIDER,
            started_at=now,
            finished_at=now,
            status=IngestionStatus.FAILED,
            records_in=0,
            records_upserted=0,
            error_code="timeout",
            error_detail="synthetic timeout",
            mode=DbMode.LIVE,
        )
    )
    session.flush()

    body = client.get(URL).json()

    assert body["state"] == "FAILED"
    assert body["last_run"]["status"] == "FAILED"
    assert body["freshness"][0]["row_count"] == 0
