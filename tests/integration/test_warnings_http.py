"""Allow-listed HTTP contract: retry, conditional GET, size cap and SSRF."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.integrations.warnings import (
    AllowedURL,
    HttpFetcher,
    UnsafeURLError,
    is_url_allowed,
    validate_url,
)

ALLOWED = (AllowedURL("example.test", ("/api",)),)
URL = "https://example.test/api/v1/warnings"


async def _no_sleep(_seconds: float) -> None:
    return None


def _fetch(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    url: str = URL,
    max_attempts: int = 3,
    max_response_bytes: int = 1_000_000,
    sleep: Any = None,
    **get_kwargs: Any,
) -> Any:
    async def _run() -> Any:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            fetcher = HttpFetcher(
                ALLOWED,
                client=client,
                max_attempts=max_attempts,
                max_response_bytes=max_response_bytes,
                backoff_base=0.0,
                sleep=sleep or _no_sleep,
            )
            return await fetcher.get(url, **get_kwargs)

    return asyncio.run(_run())


def test_allowlist_accepts_exact_origin_and_path_prefix() -> None:
    assert validate_url(URL, ALLOWED) == URL
    assert validate_url("https://example.test/api", ALLOWED)
    assert is_url_allowed(URL, ALLOWED) is True


@pytest.mark.parametrize(
    "candidate",
    [
        "http://example.test/api/v1",
        "https://user:pass@example.test/api/v1",
        "https://example.test:8443/api/v1",
        "https://example.test.evil/api/v1",
        "https://evil.test/api/v1",
        "https://example.test/other",
        "https://example.test/api/../secret",
        "https://example.test/api%2F..%2Fsecret",
        "https://example.test/api/v1#fragment",
    ],
)
def test_ssrf_guard_rejects_unlisted_urls(candidate: str) -> None:
    assert is_url_allowed(candidate, ALLOWED) is False
    with pytest.raises(UnsafeURLError):
        validate_url(candidate, ALLOWED)


def test_unsafe_url_returns_error_without_sending_request() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text="should not happen")

    result = _fetch(handler, url="https://evil.test/api/v1")

    assert requests == []
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "unsafe_url"


def test_request_contract_headers_and_params() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text="ok")

    result = _fetch(
        handler,
        params={"eventlist": "TC", "pagesize": 100},
        accept="application/json",
    )

    assert result.ok is True
    assert result.text == "ok"
    request = seen[0]
    assert request.method == "GET"
    assert request.url.params["eventlist"] == "TC"
    assert request.url.params["pagesize"] == "100"
    assert request.headers["accept"] == "application/json"
    assert request.headers["user-agent"].startswith("TimberIntelligenceDemo/0.1 (")


def test_etag_and_last_modified_are_captured_and_sent() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(
            200,
            text="body",
            headers={
                "etag": '"v1"',
                "last-modified": "Sat, 05 Dec 2026 00:00:00 GMT",
            },
        )

    first = _fetch(handler)
    assert first.etag == '"v1"'
    assert first.last_modified == "Sat, 05 Dec 2026 00:00:00 GMT"

    second = _fetch(
        handler,
        etag='"v1"',
        last_modified="Sat, 05 Dec 2026 00:00:00 GMT",
    )
    assert second.not_modified is True
    assert second.ok is True
    assert seen[1].headers["if-none-match"] == '"v1"'
    assert seen[1].headers["if-modified-since"] == "Sat, 05 Dec 2026 00:00:00 GMT"


def test_429_is_retried_with_bounded_attempts() -> None:
    sleeps: list[float] = []
    calls = {"count": 0}

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(429)
        return httpx.Response(200, text="ok")

    result = _fetch(handler, sleep=sleep)

    assert result.ok is True
    assert result.attempts == 2
    assert calls["count"] == 2
    assert len(sleeps) == 1


def test_5xx_is_retried_and_exhaustion_is_typed() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(503)

    result = _fetch(handler, max_attempts=3)

    assert calls["count"] == 3
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "http_5xx"
    assert result.error.retryable is True
    assert result.attempts == 3


def test_4xx_is_not_retried() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(400)

    result = _fetch(handler)

    assert calls["count"] == 1
    assert result.error is not None
    assert result.error.code == "http_400"
    assert result.error.retryable is False


def test_timeout_is_retried_and_exhaustion_is_typed() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        raise httpx.ReadTimeout("synthetic timeout")

    result = _fetch(handler, max_attempts=3)

    assert calls["count"] == 3
    assert result.error is not None
    assert result.error.code == "timeout"
    assert result.error.retryable is True


def test_response_size_cap_is_enforced() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"x" * 100,
            headers={"content-length": "100"},
        )

    result = _fetch(handler, max_response_bytes=10)

    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "response_too_large"


def test_redirects_are_not_followed() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(301, headers={"location": "https://example.test/api/other"})

    result = _fetch(handler)

    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "http_redirect"
