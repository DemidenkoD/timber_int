"""OpenWeatherMap Weather Maps 1.0 tile provider (server-side only).

One job: turn a validated :class:`TileKey` into PNG bytes, using the
allow-listed endpoint from ``docs/specs/07`` §4. No caching, no rate budget and
no HTTP surface live here — :mod:`app.map_tiles` owns those — so the provider
stays a thin, testable transport.

Safety properties:

* the base URL is fixed to ``https://tile.openweathermap.org/map``; no caller
  can pass a URL, so there is no SSRF surface;
* the ``appid`` is only ever placed in the request query by httpx and is never
  logged, returned, or embedded in an exception message;
* ``httpx``/``httpcore`` loggers are pinned to ``WARNING`` at import time
  because their ``INFO`` request line contains the full URL (and therefore the
  key);
* bounded attempts (2), fixed timeout, hard response-size cap, no redirects;
* failures collapse into a small set of machine-safe reasons
  (:data:`~app.integrations.owm.types.TileErrorReason`).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from pydantic import SecretStr

from .types import (
    TILE_CONTENT_TYPE,
    OWMUpstreamError,
    TileErrorReason,
    TileKey,
    TileNotConfigured,
    validate_tile_request,
)

DEFAULT_BASE_URL = "https://tile.openweathermap.org/map"
ALLOWED_HOST = "tile.openweathermap.org"
DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_MAX_ATTEMPTS = 2
DEFAULT_BACKOFF_SECONDS = 0.25
DEFAULT_MAX_RESPONSE_BYTES = 1_000_000
DEFAULT_USER_AGENT = "TimberIntelligenceDemo/0.1 (student project; contact=owner@example.invalid)"

# ``httpx`` logs ``HTTP Request: GET <url with ?appid=...>`` at INFO and
# ``httpcore`` logs request details at DEBUG. Both would write the provider key
# into the log stream, so this module — the only caller in the app — keeps them
# at WARNING (C-11, ``docs/specs/07`` §12).
_HTTP_LOGGERS = ("httpx", "httpcore")
for _logger_name in _HTTP_LOGGERS:
    logging.getLogger(_logger_name).setLevel(logging.WARNING)


def normalize_base_url(base_url: str) -> str:
    """Validate the fixed allow-listed tile origin and return the map root."""

    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("OWM base URL must be a non-empty string")
    candidate = base_url.strip().rstrip("/")
    expected = DEFAULT_BASE_URL
    if candidate not in (expected, f"https://{ALLOWED_HOST}"):
        raise ValueError("OWM base URL must target https://tile.openweathermap.org/map")
    return expected


@dataclass(frozen=True)
class ProviderStats:
    """Counters for the health read model; never contains the key."""

    upstream_calls: int = 0
    successes: int = 0
    failures: int = 0
    rate_limited: int = 0
    last_success_at: datetime | None = None
    last_error_at: datetime | None = None
    last_error_class: str | None = None
    last_status_code: int | None = None


class OWMTileProvider:
    """Synchronous Weather Maps 1.0 tile client.

    Args:
        api_key: Server-side key (``SecretStr`` from settings, or a plain
            string in tests). ``None``/empty means "not configured"; every
            call then raises :class:`TileNotConfigured` without I/O.
        base_url: Allow-listed map root only.
        timeout: Per-attempt timeout in seconds.
        max_attempts: Total attempts (1..3). ``429``, ``4xx`` and ``401`` are
            never retried; timeouts, transport errors and ``5xx`` are.
        client: Optional injected ``httpx.Client`` (tests, pooling). The caller
            owns its lifecycle.
        max_response_bytes: Hard cap on a tile body.
        clock: Injectable UTC clock (deterministic tests).
        sleep: Injectable blocking sleep between retries.
    """

    def __init__(
        self,
        api_key: str | SecretStr | None = None,
        base_url: str = DEFAULT_BASE_URL,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        client: httpx.Client | None = None,
        user_agent: str = DEFAULT_USER_AGENT,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
        clock: Callable[[], datetime] | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout must be a positive number of seconds")
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int):
            raise ValueError("max_attempts must be an integer")
        if not 1 <= max_attempts <= 3:
            raise ValueError("max_attempts must be between 1 and 3")
        if max_response_bytes < 1:
            raise ValueError("max_response_bytes must be positive")
        if backoff_seconds < 0:
            raise ValueError("backoff_seconds must be >= 0")
        if not isinstance(user_agent, str) or not user_agent.strip():
            raise ValueError("user_agent must be a non-empty string")

        self._map_root = normalize_base_url(base_url)
        self._api_key = _secret_value(api_key)
        self._timeout = float(timeout)
        self._max_attempts = max_attempts
        self._max_response_bytes = int(max_response_bytes)
        self._user_agent = user_agent.strip()
        self._backoff = float(backoff_seconds)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._sleep = sleep or time.sleep

        self._owns_client = client is None
        self._client = client
        self._lock = threading.Lock()
        self._stats = ProviderStats()

    # -- configuration --------------------------------------------------------

    @property
    def configured(self) -> bool:
        """True when a non-empty API key is available."""

        return bool(self._api_key)

    # -- lifecycle ------------------------------------------------------------

    def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self) -> OWMTileProvider:
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.aclose()

    # -- health ---------------------------------------------------------------

    def stats(self) -> ProviderStats:
        with self._lock:
            return self._stats

    def endpoint_for(self, key: TileKey) -> str:
        """Fully qualified upstream URL *without* the key (safe for logs).

        Used only by the proxy's own diagnostics; the request is issued with
        ``appid`` supplied as a query parameter, never by string building.
        """

        return f"{self._map_root}/{key.layer}/{key.z}/{key.x}/{key.y}.png"

    # -- request --------------------------------------------------------------

    def get_tile(self, layer: str, z: int, x: int, y: int) -> tuple[bytes, str]:
        """Return ``(png_bytes, content_type)`` for one tile.

        Raises:
            TileRequestError: invalid layer/zoom/coordinates (no I/O).
            TileNotConfigured: no API key (no I/O).
            OWMUpstreamError: provider failure after bounded attempts.
        """

        key = validate_tile_request(layer, z, x, y)
        if not self.configured:
            raise TileNotConfigured()

        url = self.endpoint_for(key)
        headers = {"User-Agent": self._user_agent, "Accept": TILE_CONTENT_TYPE}
        last_reason: TileErrorReason = "upstream_error"
        for attempt in range(1, self._max_attempts + 1):
            retryable = False
            try:
                # Streaming keeps the response-size cap enforceable: an error
                # body is never buffered in full either.
                with self._client_for_request().stream(
                    "GET", url, params={"appid": self._api_key}, headers=headers
                ) as response:
                    status = response.status_code
                    if status == 200:
                        payload = self._read_body(response)
                        media_type = _media_type(response)
                        if payload is None or not media_type.startswith("image/"):
                            last_reason, retryable = "invalid_payload", False
                            self._note_failure(last_reason, status_code=status)
                        else:
                            self._note_success(status)
                            return payload, media_type or TILE_CONTENT_TYPE
                    else:
                        last_reason, retryable = _classify_status(status)
                        self._note_failure(last_reason, status_code=status)
            except httpx.TimeoutException:
                last_reason, retryable = "timeout", True
                self._note_failure(last_reason, status_code=None)
            except httpx.TransportError:
                last_reason, retryable = "transport_error", True
                self._note_failure(last_reason, status_code=None)

            if not retryable or attempt >= self._max_attempts:
                break
            if self._backoff:
                self._sleep(self._backoff)

        raise OWMUpstreamError(last_reason)

    def _client_for_request(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                timeout=httpx.Timeout(self._timeout),
                follow_redirects=False,
                headers={"User-Agent": self._user_agent, "Accept": TILE_CONTENT_TYPE},
            )
        return self._client

    def _read_body(self, response: httpx.Response) -> bytes | None:
        """Read a tile body, returning ``None`` when empty or over the cap."""

        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_bytes():
            total += len(chunk)
            if total > self._max_response_bytes:
                return None
            chunks.append(chunk)
        return b"".join(chunks) if chunks else None

    # -- counters -------------------------------------------------------------

    def _note_success(self, status_code: int) -> None:
        now = self._clock()
        with self._lock:
            self._stats = ProviderStats(
                upstream_calls=self._stats.upstream_calls + 1,
                successes=self._stats.successes + 1,
                failures=self._stats.failures,
                rate_limited=self._stats.rate_limited,
                last_success_at=now,
                last_error_at=self._stats.last_error_at,
                last_error_class=self._stats.last_error_class,
                last_status_code=status_code,
            )

    def _note_failure(self, reason: TileErrorReason, *, status_code: int | None) -> None:
        now = self._clock()
        with self._lock:
            self._stats = ProviderStats(
                upstream_calls=self._stats.upstream_calls + 1,
                successes=self._stats.successes,
                failures=self._stats.failures + 1,
                rate_limited=self._stats.rate_limited + (1 if reason == "rate_limited" else 0),
                last_success_at=self._stats.last_success_at,
                last_error_at=now,
                last_error_class=reason,
                last_status_code=status_code,
            )


def _classify_status(status: int) -> tuple[TileErrorReason, bool]:
    """Map a non-200 status to a failure class and whether it may be retried."""

    if status == 429:
        return ("rate_limited", False)
    if status in (401, 403):
        return ("invalid_key", False)
    if status == 404:
        return ("not_found", False)
    if status >= 500:
        return ("upstream_error", True)
    return ("upstream_error", False)


def _secret_value(value: str | SecretStr | None) -> str | None:
    if isinstance(value, SecretStr):
        secret = value.get_secret_value().strip()
        return secret or None
    if isinstance(value, str):
        return value.strip() or None
    if value is None:
        return None
    raise TypeError("api_key must be a string, SecretStr or None")


def _media_type(response: httpx.Response) -> str:
    """Normalized ``Content-Type`` media type (lower-case, no parameters)."""

    raw = response.headers.get("content-type", "")
    return raw.split(";", 1)[0].strip().lower()


__all__ = [
    "ALLOWED_HOST",
    "DEFAULT_BASE_URL",
    "DEFAULT_MAX_ATTEMPTS",
    "DEFAULT_MAX_RESPONSE_BYTES",
    "DEFAULT_TIMEOUT_SECONDS",
    "DEFAULT_USER_AGENT",
    "OWMTileProvider",
    "ProviderStats",
    "normalize_base_url",
]
