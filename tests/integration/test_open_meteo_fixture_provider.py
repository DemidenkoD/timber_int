"""Fixture-provider tests (T1-06a): determinism, provenance, no network/DNS."""

from __future__ import annotations

import asyncio
import json
import socket
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.integrations.open_meteo import (
    FIXTURE_DIR_ENV,
    FixtureForecastProvider,
    ForecastPoint,
    ForecastProvider,
    Mode,
    SourceHealth,
)


def run(coro):
    return asyncio.run(coro)


def test_provider_satisfies_forecast_protocol(fetched_at):
    provider = FixtureForecastProvider(fetched_at=fetched_at)
    assert isinstance(provider, ForecastProvider)


def test_default_fixture_dir_is_repo_relative(monkeypatch, fixture_dir, fetched_at):
    monkeypatch.delenv(FIXTURE_DIR_ENV, raising=False)
    provider = FixtureForecastProvider(fetched_at=fetched_at)
    assert provider.fixture_path == fixture_dir / "forecast_multi_location.json"


def test_fetch_is_deterministic(points, fetched_at):
    provider = FixtureForecastProvider(fetched_at=fetched_at)

    first = run(provider.fetch(points, 72))
    second = run(provider.fetch(points, 72))

    assert first == second
    assert len(first.records) == 12
    assert first.fetched_at == fetched_at
    assert first.health is SourceHealth.OK
    assert all(record.fetched_at == fetched_at for record in first.records)
    assert set(first.current) == {point.id for point in points}


def test_fetch_respects_horizon(points, fetched_at):
    provider = FixtureForecastProvider(fetched_at=fetched_at)

    batch = run(provider.fetch(points, 2))

    assert len(batch.records) == 4
    assert {record.valid_from.hour for record in batch.records} == {0, 1}


def test_fixture_dir_env_override(monkeypatch, tmp_path, fetched_at):
    payload = [
        {
            "latitude": 0.0,
            "longitude": 0.0,
            "hourly": {
                "time": ["2026-12-06T00:00"],
                "temperature_2m": [31.5],
                "wind_speed_10m": [4.2],
                "wind_gusts_10m": [9.9],
                "precipitation": [0.0],
                "weather_code": [0],
            },
        }
    ]
    fixture_file = tmp_path / "custom.json"
    fixture_file.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv(FIXTURE_DIR_ENV, str(tmp_path))

    provider = FixtureForecastProvider(filename="custom.json", fetched_at=fetched_at)
    batch = run(provider.fetch([ForecastPoint("p-1", 0.0, 0.0)], 1))

    assert provider.fixture_path == fixture_file
    assert len(batch.records) == 1
    assert batch.records[0].temperature_c == 31.5
    assert batch.current == {}


def test_missing_fixture_returns_typed_error_batch(fetched_at):
    provider = FixtureForecastProvider(filename="does_not_exist.json", fetched_at=fetched_at)

    batch = run(provider.fetch([ForecastPoint("p-1", 0.0, 0.0)], 72))

    assert batch.partial is False
    assert batch.records == ()
    assert batch.health is SourceHealth.FAILED
    assert [error.code for error in batch.errors] == ["fixture_missing"]


def test_invalid_fixture_json_returns_typed_error_batch(tmp_path, fetched_at):
    (tmp_path / "broken.json").write_text("{not valid json", encoding="utf-8")
    provider = FixtureForecastProvider(tmp_path, filename="broken.json", fetched_at=fetched_at)

    batch = run(provider.fetch([ForecastPoint("p-1", 0.0, 0.0)], 72))

    assert batch.partial is False
    assert batch.health is SourceHealth.FAILED
    assert [error.code for error in batch.errors] == ["fixture_invalid"]


def test_provenance_passthrough(points, fetched_at):
    provider = FixtureForecastProvider(
        fetched_at=fetched_at, mode=Mode.REPLAY, ingestion_run_id="run-42"
    )

    batch = run(provider.fetch(points, 1))

    assert batch.source == "open-meteo"
    assert batch.mode is Mode.REPLAY
    assert all(record.mode is Mode.REPLAY for record in batch.records)
    assert all(record.ingestion_run_id == "run-42" for record in batch.records)


def test_call_mode_override_does_not_mutate_provider(points, fetched_at):
    provider = FixtureForecastProvider(fetched_at=fetched_at)

    replay = run(provider.fetch(points, 1, mode=Mode.REPLAY))
    live = run(provider.fetch(points, 1))

    assert replay.mode is Mode.REPLAY
    assert all(record.mode is Mode.REPLAY for record in replay.records)
    assert live.mode is Mode.LIVE
    assert all(record.mode is Mode.LIVE for record in live.records)


def test_unknown_mode_is_rejected(fetched_at):
    with pytest.raises(ValueError, match="mode"):
        FixtureForecastProvider(fetched_at=fetched_at, mode="SANDBOX")


def test_fixture_fetch_performs_no_network_or_dns(monkeypatch, points, fetched_at):
    attempts: list[str] = []

    def fail(operation: str):
        def _fail(*args, **kwargs):
            attempts.append(operation)
            raise AssertionError(f"unexpected network/DNS access: {operation}")

        return _fail

    monkeypatch.setattr(socket, "getaddrinfo", fail("getaddrinfo"))
    monkeypatch.setattr(socket, "gethostbyname", fail("gethostbyname"))
    monkeypatch.setattr(socket, "gethostbyname_ex", fail("gethostbyname_ex"))
    monkeypatch.setattr(socket, "create_connection", fail("create_connection"))
    monkeypatch.setattr(socket.socket, "connect", fail("socket.connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", fail("socket.connect_ex"))

    provider = FixtureForecastProvider(fetched_at=fetched_at)
    batch = run(provider.fetch(points, 72))

    assert attempts == []
    assert len(batch.records) == 12


def test_injected_timestamp_is_the_only_clock_input(points, fetched_at):
    provider = FixtureForecastProvider(fetched_at=fetched_at)
    batch = run(provider.fetch(points, 1))
    assert batch.fetched_at == datetime(2026, 12, 6, 0, 5, tzinfo=UTC)
    assert batch.fetched_at is not None
    assert batch.fetched_at.tzinfo is UTC


def test_fixture_file_is_small_and_synthetic(fixture_dir: Path):
    text = (fixture_dir / "forecast_multi_location.json").read_text(encoding="utf-8")
    assert len(text.encode("utf-8")) < 16_384
    readme = (fixture_dir / "README.md").read_text(encoding="utf-8")
    assert "SYNTHETIC" in readme
