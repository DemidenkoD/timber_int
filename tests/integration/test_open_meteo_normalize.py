"""Normalization contract tests for the canonical Open-Meteo adapter.

No network, no database, no clock: payloads and timestamps are injected.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.integrations.open_meteo import (
    ForecastPoint,
    Mode,
    NormalizationError,
    normalize_forecast_response,
)


def load_payload(fixture_dir: Path, name: str) -> object:
    data = json.loads((fixture_dir / name).read_text(encoding="utf-8"))
    if isinstance(data, dict) and "_fixture" in data:
        return data["response"]
    return data


def test_normalizes_all_fields_and_provenance(fixture_dir, points, fetched_at):
    payload = load_payload(fixture_dir, "forecast_multi_location.json")

    result = normalize_forecast_response(payload, points=points, fetched_at=fetched_at)

    assert result.skipped_records == 0
    assert len(result.records) == 12
    first = result.records[0]
    assert first.point_id == "pt-amz-01"
    assert first.valid_from == datetime(2026, 12, 6, 0, 0, tzinfo=UTC)
    assert first.valid_to == first.valid_from + timedelta(hours=1)
    assert first.temperature_c == 25.1
    assert first.wind_speed_kmh == 3.6
    assert first.wind_gust_kmh == 8.4
    assert first.precipitation_mm == 0.0
    assert first.weather_code == 1
    assert first.provider == "open-meteo"
    assert first.source_record_id is None
    assert first.mode is Mode.LIVE
    assert first.fetched_at == fetched_at
    assert first.ingestion_run_id is None

    assert len(result.current) == 2
    current = result.current[0]
    assert current.point_id == "pt-amz-01"
    assert current.observed_at == datetime(2026, 12, 6, 0, 0, tzinfo=UTC)
    assert current.temperature_c == 25.1
    assert current.fetched_at == fetched_at


def test_records_are_ordered_by_point_then_hour(fixture_dir, points, fetched_at):
    payload = load_payload(fixture_dir, "forecast_multi_location.json")

    result = normalize_forecast_response(payload, points=points, fetched_at=fetched_at)

    assert [row.point_id for row in result.records] == ["pt-amz-01"] * 6 + ["pt-sea-01"] * 6
    assert [row.valid_from.hour for row in result.records[:6]] == list(range(6))
    assert [row.valid_from.hour for row in result.records[6:]] == list(range(6))
    assert result.records[6].temperature_c == 26.4


def test_utc_alignment_handles_offsets_and_naive_timestamps(fetched_at):
    payload = {
        "hourly": {
            "time": ["2026-12-06T02:30:00+02:00", "2026-12-06T03:45:00"],
            "temperature_2m": [21.0, 22.0],
            "wind_speed_10m": [1.0, 2.0],
            "wind_gusts_10m": [3.0, 4.0],
            "precipitation": [0.0, 0.2],
            "weather_code": [0, 1],
        }
    }

    result = normalize_forecast_response(
        payload, points=[ForecastPoint("p-1", 0.0, 0.0)], fetched_at=fetched_at
    )

    assert [row.valid_from for row in result.records] == [
        datetime(2026, 12, 6, 0, 0, tzinfo=UTC),
        datetime(2026, 12, 6, 3, 0, tzinfo=UTC),
    ]
    assert all(row.valid_from.tzinfo is UTC for row in result.records)


def test_missing_values_are_none_and_never_zero(fixture_dir, points, fetched_at):
    payload = load_payload(fixture_dir, "forecast_multi_location_missing.json")

    result = normalize_forecast_response(payload, points=points, fetched_at=fetched_at)

    assert len(result.records) == 8
    by_key = {(row.point_id, row.valid_from.hour): row for row in result.records}

    missing_temp = by_key[("pt-amz-01", 13)]
    assert missing_temp.temperature_c is None
    assert missing_temp.temperature_c != 0.0
    assert missing_temp.wind_speed_kmh == 3.3

    missing_gust_and_code = by_key[("pt-amz-01", 14)]
    assert missing_gust_and_code.wind_gust_kmh is None
    assert missing_gust_and_code.weather_code is None

    missing_precip = by_key[("pt-amz-01", 15)]
    assert missing_precip.precipitation_mm is None
    assert missing_precip.precipitation_mm != 0.0

    assert by_key[("pt-sea-01", 12)].temperature_c == 26.5


def test_all_missing_values_keep_rows_as_none(fetched_at):
    payload = {
        "hourly": {
            "time": ["2026-12-06T00:00", "2026-12-06T01:00"],
            "temperature_2m": [None, None],
            "wind_speed_10m": [None, None],
            "wind_gusts_10m": [None, None],
            "precipitation": [None, None],
            "weather_code": [None, None],
        }
    }

    result = normalize_forecast_response(
        payload, points=[ForecastPoint("p-1", 0.0, 0.0)], fetched_at=fetched_at
    )

    assert len(result.records) == 2
    assert all(row.temperature_c is None for row in result.records)
    assert all(row.wind_gust_kmh is None for row in result.records)
    assert all(row.precipitation_mm is None for row in result.records)
    assert all(row.weather_code is None for row in result.records)


def test_invalid_payload_is_typed_error(points, fetched_at):
    with pytest.raises(NormalizationError) as caught:
        normalize_forecast_response("not-a-payload", points=points, fetched_at=fetched_at)

    assert caught.value.code == "invalid_payload"


def test_provider_error_payload_is_typed_error(points, fetched_at):
    payload = {"error": True, "reason": "Parameter latitude is invalid"}

    with pytest.raises(NormalizationError) as caught:
        normalize_forecast_response(payload, points=points, fetched_at=fetched_at)

    assert caught.value.code == "provider_error"


def test_missing_location_is_a_structural_error(fixture_dir, points, fetched_at):
    payload = load_payload(fixture_dir, "forecast_multi_location.json")
    requested = (points[0], points[1], ForecastPoint("pt-gulf-01", 18.0, -95.0))

    with pytest.raises(NormalizationError) as caught:
        normalize_forecast_response(payload, points=requested, fetched_at=fetched_at)

    assert caught.value.code == "invalid_payload"
    assert "expected 3 location payloads" in caught.value.message


def test_missing_hourly_block_is_a_structural_error(fixture_dir, points, fetched_at):
    payload = load_payload(fixture_dir, "forecast_multi_location.json")
    payload[1] = {"latitude": points[1].lat, "longitude": points[1].lon}

    with pytest.raises(NormalizationError) as caught:
        normalize_forecast_response(payload, points=points, fetched_at=fetched_at)

    assert caught.value.code == "invalid_payload"
    assert "hourly" in caught.value.message


def test_horizon_hours_limits_records(fixture_dir, points, fetched_at):
    payload = load_payload(fixture_dir, "forecast_multi_location.json")

    result = normalize_forecast_response(
        payload,
        points=points,
        fetched_at=fetched_at,
        horizon_hours=3,
    )

    assert len(result.records) == 6
    assert {row.valid_from.hour for row in result.records} == {0, 1, 2}


def test_source_mode_and_run_are_injected(fixture_dir, points, fetched_at):
    payload = load_payload(fixture_dir, "forecast_multi_location.json")

    result = normalize_forecast_response(
        payload,
        points=points,
        fetched_at=fetched_at,
        mode=Mode.REPLAY,
        ingestion_run_id="run-replay-001",
    )

    assert all(row.mode is Mode.REPLAY for row in result.records)
    assert all(row.provider == "open-meteo" for row in result.records)
    assert all(row.ingestion_run_id == "run-replay-001" for row in result.records)


def test_invalid_mode_and_naive_timestamp_are_rejected(fixture_dir, points, fetched_at):
    payload = load_payload(fixture_dir, "forecast_multi_location.json")

    with pytest.raises(ValueError, match="mode"):
        normalize_forecast_response(payload, points=points, fetched_at=fetched_at, mode="SANDBOX")

    with pytest.raises(ValueError, match="timezone-aware"):
        normalize_forecast_response(
            payload,
            points=points,
            fetched_at=datetime(2026, 12, 6, 0, 5),
        )


def test_weather_code_outside_wmo_range_is_unknown(fetched_at):
    payload = {
        "hourly": {
            "time": ["2026-12-06T00:00", "2026-12-06T01:00"],
            "temperature_2m": [20.0, 20.5],
            "wind_speed_10m": [1.0, 1.1],
            "wind_gusts_10m": [2.0, 2.1],
            "precipitation": [0.0, 0.0],
            "weather_code": [150, -1],
        }
    }

    result = normalize_forecast_response(
        payload, points=[ForecastPoint("p-1", 0.0, 0.0)], fetched_at=fetched_at
    )

    assert [row.weather_code for row in result.records] == [None, None]


def test_invalid_timestamps_are_skipped_and_counted(fixture_dir, points, fetched_at):
    payload = load_payload(fixture_dir, "forecast_multi_location.json")
    payload[0]["hourly"]["time"][1] = "not-a-timestamp"

    result = normalize_forecast_response(payload, points=points, fetched_at=fetched_at)

    assert len(result.records) == 11
    assert result.skipped_records == 1
    assert result.skipped_point_ids == ("pt-amz-01",)
    assert [row.valid_from.hour for row in result.records[:2]] == [0, 2]
