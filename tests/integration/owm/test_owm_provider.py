"""OWM tile provider contract tests (no network, synthetic bytes).

Covers the allow-list, zoom/tile validation, the "reject before any outbound
call" rule, timeout/retry bounds, error classification and the guarantee that
the API key never appears in an exception message or a log record.
"""

from __future__ import annotations

import logging

import httpx
import pytest
from owm_helpers import SYNTHETIC_TILE_A, TEST_API_KEY, ManualClock, UpstreamStub

from app.integrations.owm.provider import (
    ALLOWED_HOST,
    OWMTileProvider,
    normalize_base_url,
)
from app.integrations.owm.types import (
    MAX_ZOOM,
    OWMUpstreamError,
    TileNotConfigured,
    TileRequestError,
    validate_tile_request,
)


def _provider(
    stub: UpstreamStub,
    *,
    api_key: str | None = TEST_API_KEY,
    max_attempts: int = 2,
    timeout: float = 1.0,
) -> OWMTileProvider:
    client = httpx.Client(transport=httpx.MockTransport(stub))
    return OWMTileProvider(
        api_key=api_key,
        client=client,
        clock=ManualClock(),
        sleep=lambda _seconds: None,
        backoff_seconds=0.0,
        max_attempts=max_attempts,
        timeout=timeout,
    )


def test_valid_tile_hits_allow_listed_endpoint() -> None:
    stub = UpstreamStub()
    provider = _provider(stub)

    data, content_type = provider.get_tile("clouds_new", 3, 1, 2)

    assert data == SYNTHETIC_TILE_A
    assert content_type == "image/png"
    assert stub.count == 1
    request = stub.calls[0]
    assert request.url.host == ALLOWED_HOST
    assert request.url.path == "/map/clouds_new/3/1/2.png"
    # The key is sent as a query parameter and nowhere else.
    assert request.url.params.get("appid") == TEST_API_KEY
    assert TEST_API_KEY not in request.url.path
    assert request.headers["accept"] == "image/png"


@pytest.mark.parametrize(
    "layer",
    ["temperature_2m", "precipitation", "clouds", "", "../map/clouds_new", "CLOUDS_NEW"],
)
def test_unknown_layer_rejected_before_any_call(layer: str) -> None:
    stub = UpstreamStub()
    provider = _provider(stub)

    with pytest.raises(TileRequestError) as excinfo:
        provider.get_tile(layer, 0, 0, 0)

    assert excinfo.value.code == "INVALID_TILE_REQUEST"
    assert stub.count == 0


@pytest.mark.parametrize(
    ("layer", "z", "x", "y"),
    [
        ("clouds_new", -1, 0, 0),
        ("clouds_new", MAX_ZOOM + 1, 0, 0),
        ("clouds_new", 2, 4, 0),
        ("clouds_new", 2, 0, 4),
        ("clouds_new", 2, -1, 0),
        ("clouds_new", 1, 0, 2),
    ],
)
def test_invalid_zoom_or_coordinates_rejected(layer: str, z: int, x: int, y: int) -> None:
    stub = UpstreamStub()
    provider = _provider(stub)

    with pytest.raises(TileRequestError):
        provider.get_tile(layer, z, x, y)

    assert stub.count == 0


@pytest.mark.parametrize("key", [None, "", "   "])
def test_missing_key_is_not_configured_and_makes_no_call(key: str | None) -> None:
    stub = UpstreamStub()
    provider = _provider(stub, api_key=key)

    assert provider.configured is False
    with pytest.raises(TileNotConfigured) as excinfo:
        provider.get_tile("wind_new", 0, 0, 0)
    assert excinfo.value.code == "OWM_NOT_CONFIGURED"
    assert stub.count == 0


def test_429_is_not_retried() -> None:
    stub = UpstreamStub(status=429)
    provider = _provider(stub, max_attempts=3)

    with pytest.raises(OWMUpstreamError) as excinfo:
        provider.get_tile("temp_new", 1, 0, 0)

    assert excinfo.value.reason == "rate_limited"
    assert stub.count == 1


def test_5xx_is_retried_only_up_to_the_attempt_bound() -> None:
    stub = UpstreamStub(status=503)
    provider = _provider(stub, max_attempts=2)

    with pytest.raises(OWMUpstreamError) as excinfo:
        provider.get_tile("temp_new", 1, 0, 0)

    assert excinfo.value.reason == "upstream_error"
    assert stub.count == 2


def test_timeout_is_retried_then_reported() -> None:
    stub = UpstreamStub(raise_timeout=True)
    provider = _provider(stub, max_attempts=2)

    with pytest.raises(OWMUpstreamError) as excinfo:
        provider.get_tile("wind_new", 1, 0, 0)

    assert excinfo.value.reason == "timeout"
    assert stub.count == 2


@pytest.mark.parametrize(
    ("status", "reason"),
    [(401, "invalid_key"), (403, "invalid_key"), (404, "not_found")],
)
def test_client_errors_are_classified_and_not_retried(status: int, reason: str) -> None:
    stub = UpstreamStub(status=status)
    provider = _provider(stub, max_attempts=3)

    with pytest.raises(OWMUpstreamError) as excinfo:
        provider.get_tile("pressure_new", 1, 0, 0)

    assert excinfo.value.reason == reason
    assert stub.count == 1


def test_non_image_payload_is_rejected() -> None:
    stub = UpstreamStub(body=b'{"message": "quota"}', content_type="application/json")
    provider = _provider(stub)

    with pytest.raises(OWMUpstreamError) as excinfo:
        provider.get_tile("clouds_new", 1, 0, 0)

    assert excinfo.value.reason == "invalid_payload"


def test_oversized_body_is_rejected() -> None:
    stub = UpstreamStub(body=b"x" * 2048)
    client = httpx.Client(transport=httpx.MockTransport(stub))
    provider = OWMTileProvider(
        api_key=TEST_API_KEY,
        client=client,
        max_response_bytes=1024,
        sleep=lambda _seconds: None,
    )

    with pytest.raises(OWMUpstreamError) as excinfo:
        provider.get_tile("clouds_new", 1, 0, 0)

    assert excinfo.value.reason == "invalid_payload"


def test_error_messages_never_contain_the_key() -> None:
    stub = UpstreamStub(status=401)
    provider = _provider(stub)

    with pytest.raises(OWMUpstreamError) as excinfo:
        provider.get_tile("clouds_new", 1, 0, 0)

    assert TEST_API_KEY not in str(excinfo.value)
    assert TEST_API_KEY not in excinfo.value.message


def test_key_never_reaches_log_records(caplog: pytest.LogCaptureFixture) -> None:
    stub = UpstreamStub()
    provider = _provider(stub)

    with caplog.at_level(logging.DEBUG):
        provider.get_tile("clouds_new", 1, 0, 0)

    assert stub.count == 1
    rendered = "\n".join(record.getMessage() for record in caplog.records)
    assert TEST_API_KEY not in rendered


def test_base_url_is_allow_listed() -> None:
    assert normalize_base_url("https://tile.openweathermap.org/map") == (
        "https://tile.openweathermap.org/map"
    )
    for bad in (
        "http://tile.openweathermap.org/map",
        "https://evil.example/map",
        "https://tile.openweathermap.org/map/../../other",
        "https://tile.openweathermap.org.evil.example/map",
        "",
    ):
        with pytest.raises(ValueError):
            normalize_base_url(bad)


def test_provider_stats_record_success_and_failure() -> None:
    stub = UpstreamStub()
    provider = _provider(stub)

    provider.get_tile("clouds_new", 1, 0, 0)
    stats = provider.stats()
    assert stats.upstream_calls == 1
    assert stats.successes == 1
    assert stats.last_error_class is None

    stub.status = 429
    with pytest.raises(OWMUpstreamError):
        provider.get_tile("clouds_new", 1, 0, 1)

    stats = provider.stats()
    assert stats.failures == 1
    assert stats.rate_limited == 1
    assert stats.last_error_class == "rate_limited"
    assert stats.last_status_code == 429


def test_validate_tile_request_accepts_zoom_bounds() -> None:
    lowest = validate_tile_request("clouds_new", 0, 0, 0)
    assert lowest.z == 0
    top = validate_tile_request("clouds_new", MAX_ZOOM, (1 << MAX_ZOOM) - 1, 0)
    assert top.z == MAX_ZOOM
