"""Open-Meteo forecast provider (server-side, allow-listed, fixture-testable).

Contract: ``GET https://api.open-meteo.com/v1/forecast`` with comma-separated
latitude/longitude lists (``specs/07`` §3). No API key is required. The adapter
batches at most :data:`MAX_POINTS_PER_REQUEST` points per request, retries only
transient failures, and returns structured errors instead of fabricated values.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx

from .normalize import (
    FORECAST_VARIABLES,
    NormalizationError,
    normalize_forecast_response,
)
from .types import (
    PROVIDER_NAME,
    BatchError,
    CurrentConditions,
    ForecastBatch,
    ForecastPoint,
    ForecastRecord,
    Mode,
    coerce_mode,
)

DEFAULT_BASE_URL = "https://api.open-meteo.com/v1"
DEFAULT_USER_AGENT = "TimberIntelligenceDemo/0.1 (student project; contact=owner@example.invalid)"
DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_MAX_ATTEMPTS = 3
MAX_POINTS_PER_REQUEST = 20
MAX_FORECAST_HOURS = 384
DEFAULT_MAX_RESPONSE_BYTES = 2_000_000

_ALLOWED_HOST = "api.open-meteo.com"
_ALLOWED_PATHS = ("", "/v1", "/v1/forecast")


def _normalize_base_url(base_url: str) -> str:
    """Validate the allow-listed origin and return a request base.

    Only ``https://api.open-meteo.com`` (optionally ``/v1`` or the full
    ``/v1/forecast`` endpoint) is accepted. Userinfo, query strings, fragments,
    alternate ports, look-alike hosts and non-HTTPS schemes are rejected to
    prevent SSRF and accidental data exfiltration.
    """

    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("Open-Meteo base URL must be a non-empty string")
    candidate = base_url.strip()
    try:
        parsed = urlsplit(candidate)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Open-Meteo base URL is not a valid URL") from exc

    if parsed.scheme != "https":
        raise ValueError("Open-Meteo base URL must use https")
    if parsed.hostname != _ALLOWED_HOST:
        raise ValueError(f"Open-Meteo base URL must target {_ALLOWED_HOST!r}")
    if port not in (None, 443):
        raise ValueError("Open-Meteo base URL must not use a custom port")
    if parsed.username or parsed.password:
        raise ValueError("Open-Meteo base URL must not contain credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("Open-Meteo base URL must not contain a query or fragment")

    path = parsed.path.rstrip("/")
    if path not in _ALLOWED_PATHS:
        raise ValueError("Open-Meteo base URL path must be '', '/v1' or '/v1/forecast'")
    if path == "/v1/forecast":
        return f"https://{_ALLOWED_HOST}{path}"
    return f"https://{_ALLOWED_HOST}/v1"


def _endpoint_for(base_url: str) -> str:
    return base_url if base_url.endswith("/forecast") else f"{base_url}/forecast"


def _format_coord(value: float) -> str:
    return f"{float(value):.6f}"


def split_points_into_batches(
    points: Sequence[ForecastPoint],
    *,
    batch_size: int = MAX_POINTS_PER_REQUEST,
) -> tuple[tuple[ForecastPoint, ...], ...]:
    """Split points into ordered batches without exceeding the provider cap."""

    if (
        isinstance(batch_size, bool)
        or not isinstance(batch_size, int)
        or not 1 <= batch_size <= MAX_POINTS_PER_REQUEST
    ):
        raise ValueError(f"batch_size must be between 1 and {MAX_POINTS_PER_REQUEST}")
    ordered = tuple(points)
    return tuple(
        ordered[start : start + batch_size] for start in range(0, len(ordered), batch_size)
    )


@dataclass(frozen=True)
class _ChunkOutcome:
    """Internal per-batch result; never leaves the adapter."""

    requests: int
    records: tuple[ForecastRecord, ...] = ()
    current: Mapping[str, CurrentConditions] = field(default_factory=dict)
    error: BatchError | None = None
    warning: BatchError | None = None


class OpenMeteoForecastProvider:
    """Async Open-Meteo forecast adapter.

    Args:
        base_url: Allow-listed origin (default ``https://api.open-meteo.com``).
        timeout: Per-request timeout in seconds.
        max_attempts: Total HTTP attempts per batch (1..N); only transient
            failures (timeout, transport error, 429, 5xx) are retried.
        client: Optional injected ``httpx.AsyncClient`` (tests, shared pool).
            When supplied the caller owns its lifecycle.
        user_agent: Required attribution/contact header. The exact contact
            string remains open decision OD-??; override in configuration.
        max_response_bytes: Hard cap on a provider response body.
        backoff_base: Exponential-backoff base in seconds; set ``0`` in tests.
        max_points_per_request: Batch size, capped at 20 by the provider limit.
        sleep: Injectable awaitable sleep used between retries (tests).
        clock: Injectable UTC clock used for ``fetched_at``.
        rng: Injectable random source for jitter (tests).
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        client: httpx.AsyncClient | None = None,
        user_agent: str = DEFAULT_USER_AGENT,
        *,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        backoff_base: float = 0.5,
        max_points_per_request: int = MAX_POINTS_PER_REQUEST,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        clock: Callable[[], datetime] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout must be a positive number of seconds")
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError("max_attempts must be an integer >= 1")
        if not 1 <= max_points_per_request <= MAX_POINTS_PER_REQUEST:
            raise ValueError(
                f"max_points_per_request must be between 1 and {MAX_POINTS_PER_REQUEST}"
            )
        if max_response_bytes < 1:
            raise ValueError("max_response_bytes must be positive")
        if backoff_base < 0:
            raise ValueError("backoff_base must be >= 0")
        if not isinstance(user_agent, str) or not user_agent.strip():
            raise ValueError("user_agent must be a non-empty string")

        self._base_url = _normalize_base_url(base_url)
        self._endpoint = _endpoint_for(self._base_url)
        self._timeout = float(timeout)
        self._max_attempts = max_attempts
        self._user_agent = user_agent.strip()
        self._max_response_bytes = max_response_bytes
        self._backoff_base = float(backoff_base)
        self._max_points_per_request = max_points_per_request
        self._sleep = sleep or asyncio.sleep
        self._clock = clock or (lambda: datetime.now(UTC))
        self._rng = rng or random.Random()

        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(self._timeout),
            follow_redirects=False,
            headers={"User-Agent": self._user_agent, "Accept": "application/json"},
        )

    @property
    def endpoint(self) -> str:
        """Fully qualified forecast endpoint used for requests."""

        return self._endpoint

    async def aclose(self) -> None:
        """Close the internally created HTTP client (no-op for injected clients)."""

        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> OpenMeteoForecastProvider:
        return self

    async def __aexit__(self, *_exc_info: object) -> None:
        await self.aclose()

    async def fetch(
        self,
        points: Sequence[ForecastPoint],
        horizon_hours: int = 72,
        mode: Mode = Mode.LIVE,
        *,
        ingestion_run_id: str | None = None,
    ) -> ForecastBatch:
        """Fetch, normalize and provenance-stamp a forecast batch."""

        resolved_points = self._validate_points(points)
        horizon = self._validate_horizon(horizon_hours)
        resolved_mode = self._validate_mode(mode)
        fetched_at = self._now()

        if not resolved_points:
            return ForecastBatch(
                records=(),
                current={},
                partial=False,
                errors=(),
                fetched_at=fetched_at,
                source=PROVIDER_NAME,
                mode=resolved_mode,
            )

        records: list[ForecastRecord] = []
        current: dict[str, CurrentConditions] = {}
        errors: list[BatchError] = []
        requests_made = 0

        for chunk in split_points_into_batches(
            resolved_points,
            batch_size=self._max_points_per_request,
        ):
            outcome = await self._fetch_chunk(
                chunk,
                horizon_hours=horizon,
                mode=resolved_mode,
                fetched_at=fetched_at,
                ingestion_run_id=ingestion_run_id,
            )
            requests_made += outcome.requests
            records.extend(outcome.records)
            current.update(outcome.current)
            if outcome.error is not None:
                errors.append(outcome.error)
            if outcome.warning is not None:
                errors.append(outcome.warning)

        return ForecastBatch(
            records=tuple(records),
            current=current,
            partial=bool(errors) and bool(records),
            errors=tuple(errors),
            fetched_at=fetched_at,
            source=PROVIDER_NAME,
            mode=resolved_mode,
            requests_made=requests_made,
        )

    # -- request construction -------------------------------------------------

    def _build_params(
        self, points: Sequence[ForecastPoint], horizon_hours: int
    ) -> dict[str, str | int]:
        variables = ",".join(FORECAST_VARIABLES)
        return {
            "latitude": ",".join(_format_coord(point.lat) for point in points),
            "longitude": ",".join(_format_coord(point.lon) for point in points),
            "current": variables,
            "hourly": variables,
            "forecast_hours": horizon_hours,
            "wind_speed_unit": "kmh",
            "precipitation_unit": "mm",
            "timezone": "UTC",
        }

    def _request_headers(self) -> dict[str, str]:
        return {"User-Agent": self._user_agent, "Accept": "application/json"}

    # -- fetch/retry ----------------------------------------------------------

    async def _fetch_chunk(
        self,
        chunk: tuple[ForecastPoint, ...],
        *,
        horizon_hours: int,
        mode: Mode,
        fetched_at: datetime,
        ingestion_run_id: str | None,
    ) -> _ChunkOutcome:
        point_ids = tuple(point.id for point in chunk)
        params = self._build_params(chunk, horizon_hours)
        headers = self._request_headers()
        last_error = BatchError(
            code="request_failed",
            message="request did not complete",
            point_ids=point_ids,
        )
        attempt = 0

        for attempt in range(1, self._max_attempts + 1):
            try:
                response = await self._client.get(
                    self._endpoint,
                    params=params,
                    headers=headers,
                )
            except httpx.TimeoutException:
                last_error = BatchError(
                    code="timeout",
                    message="Open-Meteo request timed out",
                    point_ids=point_ids,
                    retryable=True,
                    attempts=attempt,
                )
            except httpx.TransportError as exc:
                last_error = BatchError(
                    code="transport_error",
                    message=f"Open-Meteo transport error: {type(exc).__name__}",
                    point_ids=point_ids,
                    retryable=True,
                    attempts=attempt,
                )
            else:
                status = response.status_code
                if status == 200:
                    return self._parse_success(
                        response,
                        chunk=chunk,
                        mode=mode,
                        fetched_at=fetched_at,
                        ingestion_run_id=ingestion_run_id,
                        attempt=attempt,
                    )
                if status == 429:
                    last_error = BatchError(
                        code="http_429",
                        message="Open-Meteo rate limit reached",
                        point_ids=point_ids,
                        retryable=True,
                        attempts=attempt,
                    )
                elif 500 <= status <= 599:
                    last_error = BatchError(
                        code="http_5xx",
                        message=f"Open-Meteo provider error ({status})",
                        point_ids=point_ids,
                        retryable=True,
                        attempts=attempt,
                    )
                elif 400 <= status <= 499:
                    # Validation/auth-class failures will not improve on retry.
                    return _ChunkOutcome(
                        requests=attempt,
                        error=BatchError(
                            code=f"http_{status}",
                            message=f"Open-Meteo rejected the request ({status})",
                            point_ids=point_ids,
                            retryable=False,
                            attempts=attempt,
                        ),
                    )
                else:
                    return _ChunkOutcome(
                        requests=attempt,
                        error=BatchError(
                            code="unexpected_status",
                            message=f"Open-Meteo returned unexpected status {status}",
                            point_ids=point_ids,
                            retryable=False,
                            attempts=attempt,
                        ),
                    )

            if attempt < self._max_attempts:
                await self._sleep(self._backoff_delay(attempt))

        return _ChunkOutcome(requests=attempt, error=last_error)

    def _parse_success(
        self,
        response: httpx.Response,
        *,
        chunk: tuple[ForecastPoint, ...],
        mode: Mode,
        fetched_at: datetime,
        ingestion_run_id: str | None,
        attempt: int,
    ) -> _ChunkOutcome:
        point_ids = tuple(point.id for point in chunk)

        declared_length = response.headers.get("content-length")
        if declared_length is not None:
            try:
                if int(declared_length) > self._max_response_bytes:
                    return self._size_error(point_ids, attempt)
            except ValueError:
                pass
        if len(response.content) > self._max_response_bytes:
            return self._size_error(point_ids, attempt)

        try:
            payload = response.json()
        except ValueError:
            return _ChunkOutcome(
                requests=attempt,
                error=BatchError(
                    code="invalid_json",
                    message="Open-Meteo response was not valid JSON",
                    point_ids=point_ids,
                    retryable=False,
                    attempts=attempt,
                ),
            )

        try:
            result = normalize_forecast_response(
                payload,
                points=chunk,
                fetched_at=fetched_at,
                mode=mode,
                ingestion_run_id=ingestion_run_id,
            )
        except NormalizationError as exc:
            return _ChunkOutcome(
                requests=attempt,
                error=BatchError(
                    code="invalid_payload",
                    message=f"Open-Meteo payload rejected: {exc.message}",
                    point_ids=point_ids,
                    retryable=False,
                    attempts=attempt,
                ),
            )

        if not result.records:
            code = "invalid_timestamp" if result.skipped_records else "invalid_payload"
            message = (
                "Open-Meteo payload contained no valid hourly timestamps"
                if code == "invalid_timestamp"
                else "Open-Meteo payload contained no hourly records"
            )
            return _ChunkOutcome(
                requests=attempt,
                error=BatchError(
                    code=code,
                    message=message,
                    point_ids=point_ids,
                    retryable=False,
                    attempts=attempt,
                ),
            )

        warning = None
        if result.skipped_records:
            warning = BatchError(
                code="invalid_timestamp",
                message=(
                    f"skipped {result.skipped_records} hourly record(s) with invalid timestamps"
                ),
                point_ids=result.skipped_point_ids,
                retryable=False,
                attempts=attempt,
            )

        return _ChunkOutcome(
            requests=attempt,
            records=result.records,
            current={item.point_id: item for item in result.current},
            warning=warning,
        )

    def _size_error(self, point_ids: tuple[str, ...], attempt: int) -> _ChunkOutcome:
        return _ChunkOutcome(
            requests=attempt,
            error=BatchError(
                code="response_too_large",
                message="Open-Meteo response exceeded the configured size cap",
                point_ids=point_ids,
                retryable=False,
                attempts=attempt,
            ),
        )

    # -- validation/clock -----------------------------------------------------

    @staticmethod
    def _validate_points(points: Sequence[ForecastPoint]) -> tuple[ForecastPoint, ...]:
        resolved = tuple(points)
        seen: set[str] = set()
        for point in resolved:
            if not isinstance(point, ForecastPoint):
                raise TypeError("points must contain ForecastPoint instances")
            if point.id in seen:
                raise ValueError(f"duplicate forecast point id: {point.id!r}")
            seen.add(point.id)
        return resolved

    @staticmethod
    def _validate_horizon(horizon_hours: int) -> int:
        if isinstance(horizon_hours, bool) or not isinstance(horizon_hours, int):
            raise TypeError("horizon_hours must be an integer")
        if not 1 <= horizon_hours <= MAX_FORECAST_HOURS:
            raise ValueError(f"horizon_hours must be between 1 and {MAX_FORECAST_HOURS}")
        return horizon_hours

    @staticmethod
    def _validate_mode(mode: Mode | str) -> Mode:
        return coerce_mode(mode)

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            raise ValueError("clock must return a timezone-aware datetime")
        return value.astimezone(UTC)

    def _backoff_delay(self, attempt: int) -> float:
        base = self._backoff_base * (2 ** (attempt - 1))
        jitter = self._rng.uniform(0.0, self._backoff_base * 0.25)
        return base + jitter


__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_MAX_ATTEMPTS",
    "DEFAULT_TIMEOUT_SECONDS",
    "DEFAULT_USER_AGENT",
    "MAX_FORECAST_HOURS",
    "MAX_POINTS_PER_REQUEST",
    "OpenMeteoForecastProvider",
    "split_points_into_batches",
]
