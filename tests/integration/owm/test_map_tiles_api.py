"""HTTP contract tests for the tile proxy and manifest (P1-03, AC-02).

The upstream provider is an ``httpx.MockTransport`` stub: no network, no API
key, no database. Every byte returned is a synthetic fixture.
"""

from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from owm_helpers import SYNTHETIC_TILE_A, SYNTHETIC_TILE_B, TEST_API_KEY, UpstreamStub

from app.auth.tokens import InvalidAccessToken, create_access_token, decode_access_token
from app.integrations.owm.types import ALLOWED_LAYERS, ATTRIBUTION
from app.map_tiles.service import OWMTileService

TILE_URL = "/api/v1/map-tiles/owm/clouds_new/3/1/2.png"
MANIFEST_URL = "/api/v1/map-tiles/owm"
TTL_SECONDS = 10_800


def _tile_url(
    layer: str = "clouds_new",
    z: int = 3,
    x: int = 1,
    y: int = 2,
) -> str:
    return f"/api/v1/map-tiles/owm/{layer}/{z}/{x}/{y}.png"


def test_valid_tile_is_proxied_once_then_served_from_cache(
    client: TestClient, upstream: UpstreamStub
) -> None:
    first = client.get(TILE_URL)
    second = client.get(TILE_URL)

    assert first.status_code == 200
    assert first.headers["content-type"] == "image/png"
    assert first.content == SYNTHETIC_TILE_A
    assert first.headers["x-owm-tile-source"] == "upstream"
    assert first.headers["cache-control"] == f"public, max-age={TTL_SECONDS}"
    assert first.headers["x-owm-tile-fetched-at"].endswith("Z")

    assert second.status_code == 200
    assert second.content == SYNTHETIC_TILE_A
    assert second.headers["x-owm-tile-source"] == "cache"
    assert second.headers["cache-control"].startswith("public, max-age=")

    # One upstream call for two browser requests.
    assert upstream.count == 1


def test_different_tile_key_is_a_cache_miss(client: TestClient, upstream: UpstreamStub) -> None:
    assert client.get(_tile_url(z=3, x=1, y=2)).status_code == 200
    assert client.get(_tile_url(z=3, x=2, y=2)).status_code == 200
    assert upstream.count == 2


@pytest.mark.parametrize(
    "url",
    [
        _tile_url(layer="temperature_2m"),
        _tile_url(layer="clouds"),
        _tile_url(z=-1),
        _tile_url(z=13),
        _tile_url(z=2, x=4),
        _tile_url(z=2, y=4),
    ],
)
def test_invalid_requests_are_rejected_before_any_upstream_call(
    client: TestClient, upstream: UpstreamStub, url: str
) -> None:
    response = client.get(url)

    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_TILE_REQUEST"
    assert upstream.count == 0


def test_rate_limited_with_cached_tile_serves_the_cached_tile(
    client: TestClient, upstream: UpstreamStub, clock
) -> None:
    assert client.get(TILE_URL).status_code == 200
    assert upstream.count == 1

    clock.advance(TTL_SECONDS + 1)
    upstream.status = 429

    response = client.get(TILE_URL)

    assert response.status_code == 200
    assert response.content == SYNTHETIC_TILE_A
    assert response.headers["x-owm-tile-source"] == "stale-cache"
    assert upstream.count == 2


def test_rate_limited_without_cache_is_overlay_unavailable(
    client: TestClient, upstream: UpstreamStub
) -> None:
    upstream.status = 429

    response = client.get(TILE_URL)

    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["code"] == "OWM_OVERLAY_UNAVAILABLE"
    # Not an image and not a placeholder PNG.
    assert not response.content.startswith(b"\x89PNG")
    assert TILE_URL not in response.text


def test_timeout_without_cache_is_overlay_unavailable(
    client: TestClient, upstream: UpstreamStub
) -> None:
    upstream.raise_timeout = True

    response = client.get(TILE_URL)

    assert response.status_code == 503
    assert response.json()["code"] == "OWM_OVERLAY_UNAVAILABLE"
    # Bounded attempts, then stop: the provider default is 2.
    assert upstream.count == 2


def test_missing_key_returns_503_and_unknown_health(
    build_service, make_client, upstream: UpstreamStub
) -> None:
    service = build_service(upstream, api_key=None)
    client = make_client(service)

    response = client.get(TILE_URL)

    assert response.status_code == 503
    assert response.json()["code"] == "OWM_NOT_CONFIGURED"
    assert not response.content.startswith(b"\x89PNG")
    assert upstream.count == 0

    manifest = client.get(MANIFEST_URL)
    assert manifest.status_code == 200
    health = manifest.json()["health"]
    assert health["state"] == "UNKNOWN"
    assert health["configured"] is False


def test_ttl_expiry_triggers_exactly_one_refetch(
    client: TestClient, upstream: UpstreamStub, clock
) -> None:
    assert client.get(TILE_URL).content == SYNTHETIC_TILE_A
    upstream.body = SYNTHETIC_TILE_B

    clock.advance(TTL_SECONDS + 1)
    response = client.get(TILE_URL)

    assert response.status_code == 200
    assert response.content == SYNTHETIC_TILE_B
    assert response.headers["x-owm-tile-source"] == "upstream"
    assert upstream.count == 2


def test_budget_exhaustion_never_spins_and_recovers_after_refill(
    build_service, make_client, upstream: UpstreamStub, clock
) -> None:
    service = build_service(upstream, capacity=1)
    client = make_client(service)

    assert client.get(_tile_url(z=3, x=1, y=2)).status_code == 200
    assert upstream.count == 1

    blocked = client.get(_tile_url(z=3, x=2, y=2))
    assert blocked.status_code == 503
    assert blocked.json()["code"] == "OWM_OVERLAY_UNAVAILABLE"
    assert upstream.count == 1

    clock.advance(60)
    recovered = client.get(_tile_url(z=3, x=2, y=2))
    assert recovered.status_code == 200
    assert upstream.count == 2


def test_concurrent_misses_are_single_flighted(
    service: OWMTileService, upstream: UpstreamStub
) -> None:
    upstream.delay_seconds = 0.05

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(service.get_tile, "clouds_new", 3, 1, 2) for _ in range(8)]
        results = [future.result() for future in futures]

    assert {result.data for result in results} == {SYNTHETIC_TILE_A}
    assert upstream.count == 1
    assert service.health().coalesced_requests >= 1


def test_unauthenticated_requests_are_rejected(anon_client: TestClient) -> None:
    assert anon_client.get(TILE_URL).status_code == 401
    manifest = anon_client.get(MANIFEST_URL)
    assert manifest.status_code == 401
    assert manifest.json()["code"] == "UNAUTHORIZED"


def test_manifest_issues_a_scoped_tile_cookie_for_raster_requests(
    client: TestClient, make_client, service: OWMTileService
) -> None:
    """MapLibre cannot attach the Bearer header; the manifest cookie can.

    The cookie is HttpOnly and path-scoped to the tile proxy, and the token is
    ``type=tile`` so it cannot be replayed against the rest of the API.
    """

    manifest = client.get(MANIFEST_URL)
    assert manifest.status_code == 200
    set_cookie = manifest.headers.get("set-cookie", "")
    assert "timber_tile=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Path=/api/v1/map-tiles" in set_cookie
    token = set_cookie.split("timber_tile=", 1)[1].split(";", 1)[0]

    cookie_only = make_client(service, authenticated=False)
    cookie_only.cookies.set("timber_tile", token, path="/api/v1/map-tiles")
    tile = cookie_only.get(TILE_URL)
    assert tile.status_code == 200
    assert tile.headers["content-type"] == "image/png"

    cookie_only.cookies.set("timber_tile", "not-a-jwt", path="/api/v1/map-tiles")
    assert cookie_only.get(TILE_URL).status_code == 401


def test_tile_access_uses_roles_from_the_bearer_token(service, make_client) -> None:
    """The real gate is exercised (no ``require_tile_access`` override)."""

    client = make_client(service, authenticated=False)
    specialist, _ = create_access_token(user_id=uuid.uuid4(), roles=("specialist",), region_ids=())
    auditor, _ = create_access_token(user_id=uuid.uuid4(), roles=("auditor",), region_ids=())

    allowed = client.get(TILE_URL, headers={"Authorization": f"Bearer {specialist}"})
    assert allowed.status_code == 200
    assert allowed.headers["content-type"] == "image/png"

    denied = client.get(TILE_URL, headers={"Authorization": f"Bearer {auditor}"})
    assert denied.status_code == 403
    assert denied.json()["code"] == "FORBIDDEN"


def test_tile_cookie_token_cannot_be_replayed_as_an_access_token(
    client: TestClient, make_client, service: OWMTileService
) -> None:
    manifest = client.get(MANIFEST_URL)
    assert manifest.status_code == 200
    set_cookie = manifest.headers.get("set-cookie", "")
    token = set_cookie.split("timber_tile=", 1)[1].split(";", 1)[0]

    with pytest.raises(InvalidAccessToken):
        decode_access_token(token)

    cookie_only = make_client(service, authenticated=False)
    replayed = cookie_only.get(TILE_URL, headers={"Authorization": f"Bearer {token}"})
    assert replayed.status_code == 401


def test_manifest_matches_the_spec_snippet(client: TestClient) -> None:
    response = client.get(MANIFEST_URL)

    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "openweathermap"
    assert body["product"] == "Weather Maps 1.0"
    assert body["layers"] == list(ALLOWED_LAYERS)
    assert body["tile_url_template"] == "/api/v1/map-tiles/owm/{layer}/{z}/{x}/{y}.png"
    assert body["tile_size"] == 256
    assert body["attribution"] == ATTRIBUTION == "Weather data © OpenWeather"
    assert body["attribution_url"].startswith("https://openweathermap.org")
    assert body["min_zoom"] == 0
    assert body["max_zoom"] == 12
    assert body["cache_ttl_seconds"] == TTL_SECONDS
    assert body["health"]["state"] == "UNKNOWN"
    assert body["health"]["upstream_limit_per_minute"] == 60
    assert response.headers["cache-control"] == "no-store"


def test_health_is_ok_after_a_successful_fetch(client: TestClient) -> None:
    assert client.get(TILE_URL).status_code == 200

    health = client.get(MANIFEST_URL).json()["health"]

    assert health["state"] == "OK"
    assert health["configured"] is True
    assert health["cache_entries"] == 1
    assert health["upstream_calls"] == 1
    assert health["last_error_class"] is None


def test_api_key_never_appears_in_responses_or_logs(
    client: TestClient, upstream: UpstreamStub, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        tile = client.get(TILE_URL)
        manifest = client.get(MANIFEST_URL)

    assert tile.status_code == 200
    assert manifest.status_code == 200
    assert upstream.count == 1

    haystacks = [tile.text, manifest.text, tile.content.decode("latin-1")]
    haystacks.extend(tile.headers.values())
    haystacks.extend(manifest.headers.values())
    haystacks.extend(record.getMessage() for record in caplog.records)

    for value in haystacks:
        assert TEST_API_KEY not in value
