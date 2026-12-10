"""Hardened HTTP client shared by the warning adapters.

Server-side only, allow-listed base URLs, no user-supplied URL, bounded retry,
15 s default timeout, conditional GET and a hard response-size cap
(``specs/07`` §1, §5.5, §12). The client never follows redirects and never
retries 4xx responses other than ``429``.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx

DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BACKOFF_BASE = 0.5
DEFAULT_MAX_RESPONSE_BYTES = 2_000_000
DEFAULT_USER_AGENT = "TimberIntelligenceDemo/0.1 (student project; contact=owner@example.invalid)"


class UnsafeURLError(ValueError):
    """Raised before any request when a URL is outside the allow-list."""

    def __init__(self, message: str, *, code: str = "unsafe_url") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class AllowedURL:
    """One allow-listed HTTPS origin and its permitted path prefixes."""

    host: str
    path_prefixes: tuple[str, ...] = ("",)
    scheme: str = "https"

    def __post_init__(self) -> None:
        if not isinstance(self.host, str) or not self.host.strip():
            raise ValueError("AllowedURL.host must be a non-empty string")
        if self.scheme != "https":
            raise ValueError("AllowedURL.scheme must be 'https'")
        if not isinstance(self.path_prefixes, tuple) or not self.path_prefixes:
            raise ValueError("AllowedURL.path_prefixes must be a non-empty tuple")
        for prefix in self.path_prefixes:
            if not isinstance(prefix, str) or not prefix.startswith("/"):
                raise ValueError("AllowedURL path prefixes must start with '/'")


def _normalise_host(host: str) -> str:
    return host.rstrip(".").lower()


def _validate_path(path: str, prefix: str) -> bool:
    if prefix in ("", "/"):
        return True
    prefix = prefix.rstrip("/")
    return path == prefix or path.startswith(f"{prefix}/")


def validate_url(url: str, allowed: Sequence[AllowedURL]) -> str:
    """Validate ``url`` against the allow-list and return it unchanged.

    Rejects non-HTTPS schemes, credentials, custom ports, fragments, dot
    segments and look-alike hosts before a request is made.
    """

    if not isinstance(url, str) or not url.strip():
        raise UnsafeURLError("URL must be a non-empty string")
    candidate = url.strip()
    try:
        parsed = urlsplit(candidate)
        port = parsed.port
    except ValueError as exc:
        raise UnsafeURLError("URL is not valid") from exc

    if parsed.scheme != "https":
        raise UnsafeURLError("URL must use https")
    if parsed.username or parsed.password:
        raise UnsafeURLError("URL must not contain credentials")
    if port not in (None, 443):
        raise UnsafeURLError("URL must not use a custom port")
    if parsed.fragment:
        raise UnsafeURLError("URL must not contain a fragment")
    host = _normalise_host(parsed.hostname or "")
    if not host:
        raise UnsafeURLError("URL must include a host")

    decoded_path = unquote(parsed.path or "")
    if "\\" in decoded_path:
        raise UnsafeURLError("URL path must not contain backslashes")
    if any(segment in {".", ".."} for segment in decoded_path.split("/")):
        raise UnsafeURLError("URL path must not contain dot segments")

    for entry in allowed:
        if host != _normalise_host(entry.host):
            continue
        if any(_validate_path(decoded_path, prefix) for prefix in entry.path_prefixes):
            return candidate
    raise UnsafeURLError(f"URL host/path is not allow-listed: {host}")


def is_url_allowed(url: str, allowed: Sequence[AllowedURL]) -> bool:
    """Non-raising form of :func:`validate_url` used by tests and adapters."""

    try:
        validate_url(url, allowed)
    except UnsafeURLError:
        return False
    return True


@dataclass(frozen=True)
class HttpError:
    """Structured request failure; adapter code maps it to a warning error."""

    code: str
    message: str
    retryable: bool = False
    attempts: int = 1
    status_code: int | None = None


@dataclass(frozen=True)
class HttpResult:
    """One final HTTP outcome (a success, ``304`` or a typed failure)."""

    url: str
    status_code: int
    content: bytes = b""
    text: str = ""
    headers: Mapping[str, str] = field(default_factory=dict)
    etag: str | None = None
    last_modified: str | None = None
    not_modified: bool = False
    attempts: int = 1
    error: HttpError | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.status_code in (200, 304)

    @property
    def success(self) -> bool:
        return self.error is None and self.status_code == 200


class _BodyTooLarge(Exception):
    """Internal signal: the streamed body exceeded the configured cap."""


async def _read_capped(response: httpx.Response, max_bytes: int) -> bytes:
    declared = response.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > max_bytes:
                raise _BodyTooLarge
        except ValueError:
            pass
    chunks: list[bytes] = []
    total = 0
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        if total > max_bytes:
            raise _BodyTooLarge
        chunks.append(chunk)
    return b"".join(chunks)


def _decode(content: bytes) -> str:
    return content.decode("utf-8-sig", errors="replace")


class HttpFetcher:
    """Async allow-listed fetcher with bounded retry and conditional GET.

    Args:
        allowed: Origins/path prefixes this fetcher may call.
        timeout: Per-request timeout in seconds (default 15).
        max_attempts: Total attempts per request; timeouts, transport errors,
            ``429`` and ``5xx`` are retried, other 4xx are not.
        client: Optional injected ``httpx.AsyncClient`` (tests, shared pool).
        user_agent: Required attribution/contact header.
        max_response_bytes: Hard cap for a provider response body.
        backoff_base: Exponential-backoff base; use ``0`` in tests.
        sleep: Injectable awaitable sleep (tests never wait).
        clock: Injectable UTC clock, reserved for adapters/ingestion.
        rng: Injectable random source for jitter.
    """

    def __init__(
        self,
        allowed: Sequence[AllowedURL],
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        client: httpx.AsyncClient | None = None,
        user_agent: str = DEFAULT_USER_AGENT,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        clock: Callable[[], datetime] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        if not allowed:
            raise ValueError("at least one allowed URL is required")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout must be a positive number of seconds")
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError("max_attempts must be an integer >= 1")
        if max_response_bytes < 1:
            raise ValueError("max_response_bytes must be positive")
        if backoff_base < 0:
            raise ValueError("backoff_base must be >= 0")
        if not isinstance(user_agent, str) or not user_agent.strip():
            raise ValueError("user_agent must be a non-empty string")

        self._allowed = tuple(allowed)
        self._timeout = float(timeout)
        self._max_attempts = max_attempts
        self._user_agent = user_agent.strip()
        self._max_response_bytes = int(max_response_bytes)
        self._backoff_base = float(backoff_base)
        self._sleep = sleep or asyncio.sleep
        self._clock = clock
        self._rng = rng or random.Random()
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(self._timeout),
            follow_redirects=False,
            headers={"User-Agent": self._user_agent},
        )

    @property
    def client(self) -> httpx.AsyncClient:
        return self._client

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> HttpFetcher:
        return self

    async def __aexit__(self, *_exc_info: object) -> None:
        await self.aclose()

    async def get(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        accept: str | None = None,
        etag: str | None = None,
        last_modified: str | None = None,
        request_guard: Callable[[], Awaitable[None]] | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> HttpResult:
        """Perform a conditional GET, retrying only transient failures."""

        try:
            validate_url(url, self._allowed)
        except UnsafeURLError as exc:
            return HttpResult(
                url=url,
                status_code=0,
                error=HttpError(code=exc.code, message=str(exc)),
            )

        headers: dict[str, str] = {"User-Agent": self._user_agent}
        if accept:
            headers["Accept"] = accept
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        if extra_headers:
            headers.update(extra_headers)

        last_error = HttpError(code="request_failed", message="request did not complete")
        for attempt in range(1, self._max_attempts + 1):
            if request_guard is not None:
                await request_guard()
            try:
                async with self._client.stream(
                    "GET",
                    url,
                    params=params,
                    headers=headers,
                    timeout=self._timeout,
                    follow_redirects=False,
                ) as response:
                    status = response.status_code
                    if status == 304:
                        return HttpResult(
                            url=url,
                            status_code=status,
                            headers=self._headers(response),
                            etag=response.headers.get("etag"),
                            last_modified=response.headers.get("last-modified"),
                            not_modified=True,
                            attempts=attempt,
                        )
                    if status == 200:
                        try:
                            content = await _read_capped(response, self._max_response_bytes)
                        except _BodyTooLarge:
                            return HttpResult(
                                url=url,
                                status_code=status,
                                attempts=attempt,
                                error=HttpError(
                                    code="response_too_large",
                                    message="provider response exceeded the size cap",
                                    attempts=attempt,
                                    status_code=status,
                                ),
                            )
                        return HttpResult(
                            url=url,
                            status_code=status,
                            content=content,
                            text=_decode(content),
                            headers=self._headers(response),
                            etag=response.headers.get("etag"),
                            last_modified=response.headers.get("last-modified"),
                            attempts=attempt,
                        )
                    if status == 429:
                        last_error = HttpError(
                            code="http_429",
                            message="provider rate limit reached",
                            retryable=True,
                            attempts=attempt,
                            status_code=status,
                        )
                    elif 500 <= status <= 599:
                        last_error = HttpError(
                            code="http_5xx",
                            message=f"provider error ({status})",
                            retryable=True,
                            attempts=attempt,
                            status_code=status,
                        )
                    elif 300 <= status <= 399:
                        return HttpResult(
                            url=url,
                            status_code=status,
                            attempts=attempt,
                            error=HttpError(
                                code="http_redirect",
                                message=f"provider returned redirect ({status})",
                                attempts=attempt,
                                status_code=status,
                            ),
                        )
                    else:
                        return HttpResult(
                            url=url,
                            status_code=status,
                            attempts=attempt,
                            error=HttpError(
                                code=f"http_{status}",
                                message=f"provider rejected the request ({status})",
                                attempts=attempt,
                                status_code=status,
                            ),
                        )
            except httpx.TimeoutException:
                last_error = HttpError(
                    code="timeout",
                    message="provider request timed out",
                    retryable=True,
                    attempts=attempt,
                )
            except httpx.TransportError as exc:
                last_error = HttpError(
                    code="transport_error",
                    message=f"provider transport error: {type(exc).__name__}",
                    retryable=True,
                    attempts=attempt,
                )

            if attempt < self._max_attempts:
                await self._sleep(self._backoff_delay(attempt))

        return HttpResult(url=url, status_code=0, attempts=attempt, error=last_error)

    @staticmethod
    def _headers(response: httpx.Response) -> dict[str, str]:
        return {key.lower(): value for key, value in response.headers.items()}

    def _backoff_delay(self, attempt: int) -> float:
        base = self._backoff_base * (2 ** (attempt - 1))
        jitter = self._rng.uniform(0.0, self._backoff_base * 0.25)
        return base + jitter


__all__ = [
    "DEFAULT_BACKOFF_BASE",
    "DEFAULT_MAX_ATTEMPTS",
    "DEFAULT_MAX_RESPONSE_BYTES",
    "DEFAULT_TIMEOUT_SECONDS",
    "DEFAULT_USER_AGENT",
    "AllowedURL",
    "HttpError",
    "HttpFetcher",
    "HttpResult",
    "UnsafeURLError",
    "is_url_allowed",
    "validate_url",
]
