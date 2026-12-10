"""Stored-forecast read API (T1-06b).

Covers hour selection (``now``/``+24h``/``+48h``/``+72h``), the explicit
``NO_DATA``/``PARTIAL`` vocabulary, freshness, provenance echo, LIVE/REPLAY
isolation, ordering, authorization and input validation.

Every request is served from rows seeded in the test database: the endpoint
never calls a provider, so there is no network double in this suite.
"""

from __future__ import annotations

import inspect
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from forecast_support import API, add_forecast, hour_start, parse_time

from app.core.settings import get_settings
from app.models.enums import Mode
from app.regions import repository as regions_repository
from app.regions import routes as regions_routes

#: Nullable keys that must stay null on a ``NO_DATA`` point (C-16).
NO_DATA_NULL_KEYS = (
    "valid_from",
    "valid_to",
    "temperature_c",
    "wind_speed_kmh",
    "wind_gust_kmh",
    "precipitation_mm",
    "weather_code",
    "provider",
    "source_record_id",
    "fetched_at",
    "ingestion_run_id",
)

ACTIVE_POINT_NAMES = ["Alpha Point", "Bravo Point", "Charlie Point"]


def forecast_url(world, region: str = "live") -> str:
    row = world.live_region if region == "live" else world.replay_region
    return f"{API}/regions/{row.id}/weather/forecast"


def points_by_name(payload: dict) -> dict[str, dict]:
    return {point["point_name"]: point for point in payload["points"]}


def assert_no_data_point(point: dict) -> None:
    for key in NO_DATA_NULL_KEYS:
        assert point[key] is None, f"{key} must be null on a NO_DATA point, not invented"
    assert point["data_state"] == "NO_DATA"
    assert point["freshness"] == "UNKNOWN"


def test_now_selects_the_row_covering_the_current_hour(client, operator_headers, world, db):
    now = datetime.now(UTC)
    hour = hour_start(now)
    for point in world.live_active:
        add_forecast(db, point, valid_from=hour, fetched_at=now)

    response = client.get(forecast_url(world), headers=operator_headers)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["region_id"] == str(world.live_region.id)
    assert payload["mode"] == "LIVE"
    assert payload["at"] == "now"

    target = parse_time(payload["target_time"])
    assert target == hour
    assert target.utcoffset() == timedelta(0)

    assert payload["data_state"] == "PRESENT"
    assert payload["freshness"] == "FRESH"
    assert parse_time(payload["latest_fetched_at"]) == now
    assert [p["point_name"] for p in payload["points"]] == ACTIVE_POINT_NAMES

    alpha = payload["points"][0]
    assert alpha["point_id"] == str(world.live_point("Alpha Point").id)
    assert alpha["latitude"] == pytest.approx(-3.10)
    assert alpha["longitude"] == pytest.approx(-60.02)
    assert parse_time(alpha["valid_from"]) == hour
    assert parse_time(alpha["valid_to"]) == hour + timedelta(hours=1)
    assert alpha["temperature_c"] == pytest.approx(27.5)
    assert alpha["wind_speed_kmh"] == pytest.approx(12.4)
    assert alpha["wind_gust_kmh"] == pytest.approx(22.1)
    # An explicitly received 0.0 mm is a value, and is echoed unchanged.
    assert alpha["precipitation_mm"] == pytest.approx(0.0)
    assert alpha["weather_code"] == 1
    assert alpha["provider"] == "open-meteo"
    assert alpha["source_record_id"] == f"Alpha Point:{hour.isoformat()}"
    assert uuid.UUID(alpha["ingestion_run_id"]) is not None
    assert parse_time(alpha["fetched_at"]) == now
    assert alpha["freshness"] == "FRESH"
    assert alpha["data_state"] == "PRESENT"


def test_now_ignores_adjacent_hours_instead_of_substituting(client, operator_headers, world, db):
    now = datetime.now(UTC)
    hour = hour_start(now)
    alpha = world.live_point("Alpha Point")
    add_forecast(db, alpha, valid_from=hour - timedelta(hours=1), fetched_at=now)
    add_forecast(db, alpha, valid_from=hour + timedelta(hours=1), fetched_at=now)
    add_forecast(db, world.live_point("Bravo Point"), valid_from=hour, fetched_at=now)

    response = client.get(forecast_url(world), headers=operator_headers)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["data_state"] == "PARTIAL"
    assert payload["freshness"] == "FRESH"
    assert parse_time(payload["latest_fetched_at"]) == now

    points = points_by_name(payload)
    assert points["Bravo Point"]["data_state"] == "PRESENT"
    assert_no_data_point(points["Alpha Point"])
    assert_no_data_point(points["Charlie Point"])


@pytest.mark.parametrize(("at", "hours"), [("+24h", 24), ("+48h", 48), ("+72h", 72)])
def test_horizon_selects_the_exact_utc_hour(client, operator_headers, world, db, at, hours):
    now = datetime.now(UTC)
    target = hour_start(now) + timedelta(hours=hours)
    add_forecast(
        db, world.live_point("Alpha Point"), valid_from=target, fetched_at=now, temperature_c=30.5
    )
    bravo = world.live_point("Bravo Point")
    add_forecast(db, bravo, valid_from=target - timedelta(hours=1), fetched_at=now)
    add_forecast(db, bravo, valid_from=target + timedelta(hours=1), fetched_at=now)

    response = client.get(forecast_url(world), params={"at": at}, headers=operator_headers)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["at"] == at
    assert parse_time(payload["target_time"]) == target
    assert payload["data_state"] == "PARTIAL"

    points = points_by_name(payload)
    alpha = points["Alpha Point"]
    assert alpha["data_state"] == "PRESENT"
    assert parse_time(alpha["valid_from"]) == target
    assert alpha["temperature_c"] == pytest.approx(30.5)
    assert_no_data_point(points["Bravo Point"])
    assert_no_data_point(points["Charlie Point"])


def test_missing_horizon_hour_is_no_data_without_falling_back(client, operator_headers, world, db):
    now = datetime.now(UTC)
    hour = hour_start(now)
    for point in world.live_active:
        add_forecast(db, point, valid_from=hour, fetched_at=now)

    response = client.get(forecast_url(world), params={"at": "+24h"}, headers=operator_headers)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert parse_time(payload["target_time"]) == hour + timedelta(hours=24)
    assert payload["data_state"] == "NO_DATA"
    assert payload["freshness"] == "UNKNOWN"
    assert payload["latest_fetched_at"] is None
    assert [p["point_name"] for p in payload["points"]] == ACTIVE_POINT_NAMES
    for point in payload["points"]:
        assert_no_data_point(point)


def test_region_without_any_forecast_returns_no_data_points_not_an_empty_list(
    client, operator_headers, world
):
    response = client.get(forecast_url(world), headers=operator_headers)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["data_state"] == "NO_DATA"
    assert payload["freshness"] == "UNKNOWN"
    assert payload["latest_fetched_at"] is None
    assert [p["point_name"] for p in payload["points"]] == ACTIVE_POINT_NAMES
    for point in payload["points"]:
        assert_no_data_point(point)


def test_inactive_points_are_not_part_of_the_forecast(client, operator_headers, world, db):
    now = datetime.now(UTC)
    hour = hour_start(now)
    add_forecast(db, world.live_point("Zulu Retired"), valid_from=hour, fetched_at=now)

    response = client.get(forecast_url(world), headers=operator_headers)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert [p["point_name"] for p in payload["points"]] == ACTIVE_POINT_NAMES
    assert payload["data_state"] == "NO_DATA"


def test_stale_row_marks_the_point_and_the_region_stale(client, operator_headers, world, db):
    window_minutes = get_settings().forecast_refresh_minutes * 2
    now = datetime.now(UTC)
    hour = hour_start(now)
    fetched = now - timedelta(minutes=window_minutes + 60)
    add_forecast(db, world.live_point("Alpha Point"), valid_from=hour, fetched_at=fetched)

    response = client.get(forecast_url(world), headers=operator_headers)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["data_state"] == "PARTIAL"
    assert payload["freshness"] == "STALE"
    assert parse_time(payload["latest_fetched_at"]) == fetched

    points = points_by_name(payload)
    assert points["Alpha Point"]["freshness"] == "STALE"
    assert points["Alpha Point"]["data_state"] == "PRESENT"
    assert points["Bravo Point"]["freshness"] == "UNKNOWN"


def test_live_read_never_returns_replay_rows(client, operator_headers, world, db):
    now = datetime.now(UTC)
    hour = hour_start(now)
    alpha = world.live_point("Alpha Point")
    add_forecast(db, alpha, valid_from=hour, fetched_at=now, temperature_c=27.5)
    add_forecast(db, alpha, mode=Mode.REPLAY, valid_from=hour, fetched_at=now, temperature_c=99.0)

    response = client.get(forecast_url(world), headers=operator_headers)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["mode"] == "LIVE"
    alpha_payload = points_by_name(payload)["Alpha Point"]
    assert alpha_payload["data_state"] == "PRESENT"
    assert alpha_payload["temperature_c"] == pytest.approx(27.5)


def test_replay_read_returns_only_replay_rows(client, operator_headers, world, db):
    now = datetime.now(UTC)
    hour = hour_start(now)
    delta = world.replay_point("Delta Point")
    add_forecast(db, delta, mode=Mode.REPLAY, valid_from=hour, fetched_at=now, temperature_c=5.5)
    # A LIVE row for the same point/hour must not leak into the REPLAY read.
    add_forecast(db, delta, mode=Mode.LIVE, valid_from=hour, fetched_at=now, temperature_c=99.0)

    response = client.get(
        forecast_url(world, "replay"), params={"mode": "REPLAY"}, headers=operator_headers
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["mode"] == "REPLAY"
    assert parse_time(payload["target_time"]) == hour
    assert payload["data_state"] == "PARTIAL"

    points = points_by_name(payload)
    assert list(points) == ["Delta Point", "Echo Point"]
    assert points["Delta Point"]["data_state"] == "PRESENT"
    assert points["Delta Point"]["temperature_c"] == pytest.approx(5.5)
    assert_no_data_point(points["Echo Point"])


@pytest.mark.parametrize(("mode", "region"), [("REPLAY", "live"), ("LIVE", "replay")])
def test_region_that_exists_only_in_the_other_mode_is_not_found(
    client, operator_headers, world, mode, region
):
    response = client.get(
        forecast_url(world, region), params={"mode": mode}, headers=operator_headers
    )

    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_unknown_region_is_not_found(client, operator_headers):
    response = client.get(
        f"{API}/regions/{uuid.uuid4()}/weather/forecast", headers=operator_headers
    )

    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_region_outside_the_callers_scope_is_forbidden(client, headers_for, world):
    headers = headers_for(username="scoped-operator", region_ids=(str(world.replay_region.id),))

    forbidden = client.get(forecast_url(world, "live"), headers=headers)
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN"

    # Same role, permitted region: the 403 is scope, not role.
    allowed = client.get(forecast_url(world, "replay"), params={"mode": "REPLAY"}, headers=headers)
    assert allowed.status_code == 200, allowed.text


def test_forecast_requires_a_token(client, world):
    response = client.get(forecast_url(world))

    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize("at", ["+12h", "tomorrow", "NOW", ""])
def test_invalid_at_value_is_rejected(client, operator_headers, world, at):
    response = client.get(forecast_url(world), params={"at": at}, headers=operator_headers)

    assert response.status_code == 422


def test_forecast_read_path_has_no_provider_dependency() -> None:
    """Phase 1 boundary: the read path never imports a provider client."""

    for module in (regions_routes, regions_repository):
        source = inspect.getsource(module)
        assert "integrations" not in source
        assert "httpx" not in source
        assert "open_meteo" not in source
