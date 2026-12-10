"""Fixture-backed Open-Meteo adapter tests.

No live network, no database, no AI. Requests are served by
``httpx.MockTransport`` and all payloads are checked-in synthetic fixtures.
Tests are intentionally synchronous (``asyncio.run``) so they run with only
``pytest`` + ``httpx`` installed; ``pytest-asyncio`` is not required.
"""

from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.integrations.open_meteo import (
    DEFAULT_USER_AGENT,
    MAX_POINTS_PER_REQUEST,
    ForecastBatch,
    ForecastPoint,
    Mode,
    OpenMeteoForecastProvider,
    SourceHealth,
    parse_provider_timestamp,
    split_points_into_batches,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE_DIR = _REPO_ROOT / "src" / "fixtures" / "weather"
_FIXED_FETCHED_AT = datetime(2026, 12, 5, 23, 55, tzinfo=UTC)
_VARIABLES = "temperature_2m,wind_speed_10m,wind_gusts_10m,precipitation,weather_code"


def _load_fixture(name: str) -> dict[str, Any]:
    with (_FIXTURE_DIR / name).open(encoding="utf-8") as handle:
        return json.load(handle)


_SUCCESS_FIXTURE = _load_fixture("open_meteo_success.json")
_MALFORMED_FIXTURE = _load_fixture("open_meteo_malformed.json")


async def _no_sleep(_delay: float) -> None:
    return None


def _locations(count: int) -> list[dict[str, Any]]:
    """Build a deterministic, correctly shaped multi-location response."""

    template = copy.deepcopy(_SUCCESS_FIXTURE["response"][0])
    locations = []
    for index in range(count):
        location = copy.deepcopy(template)
        location["latitude"] = -3.1 + index * 0.01
        location["longitude"] = -60.0 - index * 0.01
        locations.append(location)
    return locations


def _response_json(count: int) -> object:
    locations = _locations(count)
    # Open-Meteo returns a bare object for one coordinate and an array otherwise.
    return locations[0] if count == 1 else locations


def _run_fetch(
    handler: Callable[[httpx.Request], httpx.Response],
    points: list[ForecastPoint],
    *,
    horizon_hours: int = 72,
    mode: Mode = Mode.LIVE,
    ingestion_run_id: str | None = None,
    sleep: Callable[[float], Any] | None = None,
    backoff_base: float = 0.0,
    **provider_options: Any,
) -> ForecastBatch:
    async def _run() -> ForecastBatch:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            provider = OpenMeteoForecastProvider(
                client=client,
                clock=lambda: _FIXED_FETCHED_AT,
                sleep=sleep or _no_sleep,
                backoff_base=backoff_base,
                **provider_options,
            )
            return await provider.fetch(
                points,
                horizon_hours=horizon_hours,
                mode=mode,
                ingestion_run_id=ingestion_run_id,
            )

    return asyncio.run(_run())


def _points(count: int) -> list[ForecastPoint]:
    return [
        ForecastPoint(
            id=f"pt-{index:02d}",
            lat=-3.1 + index * 0.1,
            lon=-60.0 - index * 0.1,
        )
        for index in range(count)
    ]


# -- request contract ---------------------------------------------------------


def test_request_is_allowlisted_and_batches_twenty_points() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        count = len(request.url.params["latitude"].split(","))
        return httpx.Response(200, json=_response_json(count))

    points = _points(25)
    batch = _run_fetch(handler, points)

    assert MAX_POINTS_PER_REQUEST == 20
    assert len(requests) == 2
    assert len(requests[0].url.params["latitude"].split(",")) == 20
    assert len(requests[1].url.params["latitude"].split(",")) == 5

    first = requests[0]
    assert first.url.scheme == "https"
    assert first.url.host == "api.open-meteo.com"
    assert first.url.path == "/v1/forecast"
    params = first.url.params
    assert [float(value) for value in params["latitude"].split(",")] == [
        point.lat for point in points[:20]
    ]
    assert [float(value) for value in params["longitude"].split(",")] == [
        point.lon for point in points[:20]
    ]
    assert params["current"] == _VARIABLES
    assert params["hourly"] == _VARIABLES
    assert params["forecast_hours"] == "72"
    assert params["wind_speed_unit"] == "kmh"
    assert params["precipitation_unit"] == "mm"
    assert params["timezone"] == "UTC"
    assert first.headers["user-agent"] == DEFAULT_USER_AGENT
    assert first.headers["accept"] == "application/json"

    assert batch.partial is False
    assert batch.errors == ()
    assert batch.health is SourceHealth.OK
    assert batch.requests_made == 2
    assert batch.records[0].point_id == "pt-00"
    assert batch.records[79].point_id == "pt-19"
    assert batch.records[80].point_id == "pt-20"


def test_split_points_helper_preserves_order_and_provider_cap() -> None:
    points = _points(30)

    batches = split_points_into_batches(points)

    assert [len(batch) for batch in batches] == [20, 10]
    assert [point.id for batch in batches for point in batch] == [point.id for point in points]
    with pytest.raises(ValueError):
        split_points_into_batches(points, batch_size=MAX_POINTS_PER_REQUEST + 1)


def test_documented_base_url_forms_map_to_one_endpoint() -> None:
    async def _check() -> None:
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json={}))
        async with httpx.AsyncClient(transport=transport) as client:
            for base_url in (
                "https://api.open-meteo.com",
                "https://api.open-meteo.com/v1",
                "https://api.open-meteo.com/v1/forecast",
            ):
                provider = OpenMeteoForecastProvider(base_url=base_url, client=client)
                assert provider.endpoint == "https://api.open-meteo.com/v1/forecast"

    asyncio.run(_check())


# -- normalization ------------------------------------------------------------


def test_normalizes_values_none_alignment_and_provenance() -> None:
    points = [
        ForecastPoint("amazon-01", -3.1, -60.0),
        ForecastPoint("amazon-02", 3.2, -60.1),
    ]

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_SUCCESS_FIXTURE["response"])

    batch = _run_fetch(handler, points, ingestion_run_id="run-placeholder")

    assert len(batch.records) == 8
    assert [record.point_id for record in batch.records] == [
        "amazon-01",
        "amazon-01",
        "amazon-01",
        "amazon-01",
        "amazon-02",
        "amazon-02",
        "amazon-02",
        "amazon-02",
    ]
    assert [record.valid_from.hour for record in batch.records[:4]] == [0, 1, 2, 3]

    first = batch.records[0]
    assert first.valid_from == datetime(2026, 12, 6, 0, tzinfo=UTC)
    assert first.valid_to == datetime(2026, 12, 6, 1, tzinfo=UTC)
    assert first.temperature_c == 26.1
    assert first.wind_speed_kmh == 8.2
    assert first.wind_gust_kmh == 18.4
    assert first.precipitation_mm == 0.0
    assert first.weather_code == 1

    third = batch.records[2]
    assert third.precipitation_mm is None, "missing/null precipitation must not become 0"
    assert third.weather_code is None, "missing/null weather code must not become 0"

    for record in batch.records:
        assert record.provider == "open-meteo"
        assert record.source_record_id is None
        assert record.fetched_at == _FIXED_FETCHED_AT
        assert record.ingestion_run_id == "run-placeholder"
        assert record.mode is Mode.LIVE
        assert record.valid_from.minute == 0
        assert record.valid_from.second == 0
        assert record.valid_from.microsecond == 0
        assert record.valid_to == record.valid_from + timedelta(hours=1)

    current = batch.current["amazon-01"]
    assert current.observed_at == datetime(2026, 12, 6, 0, tzinfo=UTC)
    assert current.temperature_c == 26.1
    assert current.wind_speed_kmh == 8.2
    assert current.wind_gust_kmh == 18.4
    assert current.precipitation_mm == 0.0
    assert current.weather_code == 1
    assert current.fetched_at == _FIXED_FETCHED_AT
    assert current.provider == "open-meteo"
    assert current.mode is Mode.LIVE


def test_invalid_timestamps_are_skipped_and_reported_as_partial() -> None:
    payload = copy.deepcopy(_SUCCESS_FIXTURE["response"])
    payload[0]["hourly"]["time"][1] = "not-a-timestamp"
    points = [
        ForecastPoint("amazon-01", -3.1, -60.0),
        ForecastPoint("amazon-02", 3.2, -60.1),
    ]

    batch = _run_fetch(lambda _request: httpx.Response(200, json=payload), points)

    assert len(batch.records) == 7
    assert [record.valid_from.hour for record in batch.records[:3]] == [0, 2, 3]
    assert batch.partial is True
    assert batch.health is SourceHealth.PARTIAL
    assert len(batch.errors) == 1
    assert batch.errors[0].code == "invalid_timestamp"
    assert batch.errors[0].point_ids == ("amazon-01",)


def test_hourly_records_are_sorted_and_offset_timestamps_convert_to_utc_hours() -> None:
    location = copy.deepcopy(_SUCCESS_FIXTURE["response"][0])
    hourly = location["hourly"]
    for key in (
        "time",
        "temperature_2m",
        "wind_speed_10m",
        "wind_gusts_10m",
        "precipitation",
        "weather_code",
    ):
        hourly[key] = list(reversed(hourly[key]))
    hourly["time"] = [
        "2026-12-06T07:00:00+05:00",
        "2026-12-06T05:00:00+05:00",
        "2026-12-06T08:00:00+05:00",
        "2026-12-06T06:00:00+05:00",
    ]

    batch = _run_fetch(
        lambda _request: httpx.Response(200, json=location),
        [ForecastPoint("amazon-01", -3.1, -60.0)],
    )

    assert [record.valid_from.hour for record in batch.records] == [0, 1, 2, 3]
    assert batch.records[0].valid_from == datetime(2026, 12, 6, 0, tzinfo=UTC)


def test_parse_provider_timestamp_floors_and_rejects_invalid_values() -> None:
    assert parse_provider_timestamp("2026-12-06T00:30:00Z") == datetime(2026, 12, 6, 0, tzinfo=UTC)
    assert parse_provider_timestamp("2026-12-06T05:30:00+05:30") == datetime(
        2026, 12, 6, 0, tzinfo=UTC
    )
    assert parse_provider_timestamp("2026-12-06T00:00") == datetime(2026, 12, 6, 0, tzinfo=UTC)
    assert parse_provider_timestamp("not-a-timestamp") is None
    assert parse_provider_timestamp(123) is None


def test_repeated_fetch_is_deterministic() -> None:
    points = _points(2)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_response_json(2))

    first = _run_fetch(handler, points)
    second = _run_fetch(handler, points)

    assert first.records == second.records
    assert dict(first.current) == dict(second.current)
    assert first.errors == second.errors
    assert first.fetched_at == second.fetched_at


def test_replay_mode_is_stamped_on_every_record() -> None:
    batch = _run_fetch(
        lambda _request: httpx.Response(200, json=_response_json(1)),
        [ForecastPoint("pt-00", -3.1, -60.0)],
        mode=Mode.REPLAY,
    )

    assert batch.mode is Mode.REPLAY
    assert len(batch.records) == 4
    assert all(record.mode is Mode.REPLAY for record in batch.records)


# -- failure handling ---------------------------------------------------------


def test_retries_500_then_succeeds() -> None:
    calls = 0
    delays: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(500, text="temporary provider failure")
        return httpx.Response(200, json=_response_json(1))

    async def record_sleep(delay: float) -> None:
        delays.append(delay)

    batch = _run_fetch(
        handler,
        [ForecastPoint("pt-00", -3.1, -60.0)],
        sleep=record_sleep,
        backoff_base=0.5,
    )

    assert calls == 3
    assert len(delays) == 2
    assert delays[1] > delays[0] > 0
    assert len(batch.records) == 4
    assert batch.errors == ()
    assert batch.requests_made == 3


def test_retries_429_then_succeeds() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, text="rate limited")
        return httpx.Response(200, json=_response_json(1))

    batch = _run_fetch(handler, [ForecastPoint("pt-00", -3.1, -60.0)])

    assert calls == 2
    assert len(batch.records) == 4
    assert batch.errors == ()


def test_retries_timeout_then_succeeds() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise httpx.ReadTimeout("simulated timeout", request=request)
        return httpx.Response(200, json=_response_json(1))

    batch = _run_fetch(handler, [ForecastPoint("pt-00", -3.1, -60.0)])

    assert calls == 3
    assert len(batch.records) == 4
    assert batch.errors == ()


def test_does_not_retry_client_errors() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(400, json={"error": True, "reason": "bad request"})

    batch = _run_fetch(handler, [ForecastPoint("pt-00", -3.1, -60.0)])

    assert calls == 1
    assert batch.records == ()
    assert batch.current == {}
    assert batch.partial is False
    assert batch.health is SourceHealth.FAILED
    assert len(batch.errors) == 1
    error = batch.errors[0]
    assert error.code == "http_400"
    assert error.retryable is False
    assert error.attempts == 1


def test_retries_are_bounded_and_report_attempts() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, text="unavailable")

    batch = _run_fetch(
        handler,
        [ForecastPoint("pt-00", -3.1, -60.0)],
        max_attempts=3,
    )

    assert calls == 3
    assert batch.records == ()
    assert batch.health is SourceHealth.FAILED
    assert batch.requests_made == 3
    error = batch.errors[0]
    assert error.code == "http_5xx"
    assert error.retryable is True
    assert error.attempts == 3
    assert error.point_ids == ("pt-00",)


@pytest.mark.parametrize(
    "base_url",
    [
        "http://api.open-meteo.com/v1",
        "https://evil.example/v1",
        "https://api.open-meteo.com.evil.example/v1",
        "https://api.open-meteo.com:8443/v1",
        "https://user:secret@api.open-meteo.com/v1",
        "https://api.open-meteo.com/v1/forecast?target=http://169.254.169.254/",
        "https://api.open-meteo.com/redirect",
        "https://api.open-meteo.com/v1/../../latest",
    ],
)
def test_rejects_non_allowlisted_base_urls(base_url: str) -> None:
    with pytest.raises(ValueError):
        OpenMeteoForecastProvider(base_url=base_url)


def test_partial_batch_commits_successes_and_lists_failed_points() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        count = len(request.url.params["latitude"].split(","))
        if count == 5:
            return httpx.Response(500, text="second batch unavailable")
        return httpx.Response(200, json=_response_json(count))

    points = _points(25)
    batch = _run_fetch(handler, points)

    assert calls == 4  # one success + three attempts for the failed batch
    assert batch.requests_made == 4
    assert batch.partial is True
    assert batch.health is SourceHealth.PARTIAL
    assert len(batch.records) == 80
    assert {record.point_id for record in batch.records} == {point.id for point in points[:20]}

    assert len(batch.errors) == 1
    error = batch.errors[0]
    assert error.code == "http_5xx"
    assert error.point_ids == tuple(point.id for point in points[20:])


def test_malformed_payload_is_a_structured_error_not_partial_garbage() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_MALFORMED_FIXTURE["response"])

    points = [
        ForecastPoint("amazon-01", -3.1, -60.0),
        ForecastPoint("amazon-02", 3.2, -60.1),
    ]
    batch = _run_fetch(handler, points)

    assert calls == 1
    assert batch.records == ()
    assert batch.current == {}
    assert batch.partial is False
    assert batch.health is SourceHealth.FAILED
    assert len(batch.errors) == 1
    error = batch.errors[0]
    assert error.code == "invalid_payload"
    assert error.retryable is False
    assert "hourly.time" in error.message


def test_invalid_json_returns_structured_error_without_retry() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=b"{not valid json")

    batch = _run_fetch(handler, [ForecastPoint("pt-00", -3.1, -60.0)])

    assert calls == 1
    assert batch.records == ()
    assert batch.errors[0].code == "invalid_json"
    assert batch.health is SourceHealth.FAILED


def test_response_size_cap_rejects_without_retry() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=b"{}", headers={"content-type": "application/json"})

    batch = _run_fetch(
        handler,
        [ForecastPoint("pt-00", -3.1, -60.0)],
        max_response_bytes=1,
    )

    assert calls == 1
    assert batch.records == ()
    assert batch.errors[0].code == "response_too_large"


def test_empty_points_makes_no_request() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request should be made for an empty point list")

    batch = _run_fetch(handler, [])

    assert batch.requests_made == 0
    assert batch.records == ()
    assert batch.errors == ()
    assert batch.health is SourceHealth.UNKNOWN


# -- fixture hygiene ----------------------------------------------------------


def test_fixtures_are_labelled_synthetic_with_provenance() -> None:
    for fixture in (_SUCCESS_FIXTURE, _MALFORMED_FIXTURE):
        metadata = fixture["_fixture"]
        assert metadata["label"] == "SYNTHETIC"
        assert metadata["synthetic"] is True
        assert metadata["source"] == "open-meteo"
        assert metadata["mode"] in {"LIVE", "REPLAY"}
        assert metadata["valid_from"] < metadata["valid_to"]
        assert (
            "shape recorded from the public Open-Meteo forecast API documentation"
            in (metadata["notes"][0])
        )
        assert "values are synthetic" in metadata["notes"][0]
