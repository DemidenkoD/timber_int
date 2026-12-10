"""Tile proxy orchestration: cache, single-flight and the account-wide budget.

One request may fan out to a whole viewport of tiles, and every browser tab
asks again. Without coalescing, one pan would spend the entire free-tier
60 calls/minute budget (``docs/specs/07`` §4). This module therefore:

* serves a fresh cached tile without any upstream call;
* **single-flights** concurrent misses for the same ``(layer, z, x, y)`` — one
  leader fetches, followers wait for its result;
* takes one token per *upstream attempt* from a non-blocking token bucket
  (capacity 60, refill 1/s). On exhaustion it serves a cached last-good tile or
  reports ``rate_limited`` — it never spins, sleeps or retries in the request;
* on ``429``/``5xx``/timeout serves a stale cached tile when one exists, and
  otherwise raises :class:`~app.integrations.owm.types.OWMUpstreamError` so the
  route returns a status the UI turns into "overlay unavailable".

No new infrastructure: state is in-process plus the filesystem
(:mod:`app.map_tiles.cache`), which is what NFR-09/C-18 allow.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from app.integrations.owm.health import OWMTileHealth, build_tile_health
from app.integrations.owm.provider import OWMTileProvider
from app.integrations.owm.types import (
    ATTRIBUTION,
    ATTRIBUTION_URL,
    MAX_ZOOM,
    MIN_ZOOM,
    TILE_CONTENT_TYPE,
    TILE_SIZE,
    UPSTREAM_CALLS_PER_MINUTE,
    OWMUpstreamError,
    TileErrorReason,
    TileKey,
    TileNotConfigured,
    validate_tile_request,
)

from .cache import CachedTile, TileCache

TileSource = Literal["upstream", "cache", "stale-cache"]

#: How long a coalesced follower waits for the leader before it answers from
#: cache/stale. Longer than one timeout+retry, short enough not to hang a tile.
DEFAULT_FLIGHT_WAIT_SECONDS = 20.0


class TokenBucket:
    """Non-blocking token bucket for the account-wide free-tier budget."""

    def __init__(
        self,
        *,
        capacity: int = UPSTREAM_CALLS_PER_MINUTE,
        period_seconds: float = 60.0,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
            raise ValueError("capacity must be an integer >= 1")
        if period_seconds <= 0:
            raise ValueError("period_seconds must be positive")
        self._capacity = float(capacity)
        self._refill_per_second = capacity / float(period_seconds)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._tokens = self._capacity
        self._updated = self._now()
        self._lock = threading.Lock()

    @property
    def capacity(self) -> int:
        return int(self._capacity)

    def try_acquire(self) -> bool:
        """Take one token; return ``False`` immediately when the budget is spent."""

        with self._lock:
            now = self._now()
            elapsed = max(0.0, (now - self._updated).total_seconds())
            self._updated = now
            self._tokens = min(self._capacity, self._tokens + elapsed * self._refill_per_second)
            if self._tokens < 1.0:
                return False
            self._tokens -= 1.0
            return True

    def remaining(self) -> int:
        with self._lock:
            return max(0, int(self._tokens))

    def _now(self) -> datetime:
        value = self._clock()
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise ValueError("rate-limit clock must return a timezone-aware datetime")
        return value.astimezone(UTC)


@dataclass(frozen=True)
class TileResult:
    """A servable tile plus its provenance label."""

    data: bytes
    content_type: str
    source: TileSource
    fetched_at: datetime
    age_seconds: float


@dataclass(frozen=True)
class OWMTileManifest:
    """Contract consumed by the frontend map (T1-18)."""

    provider: str
    product: str
    layers: tuple[str, ...]
    tile_url_template: str
    tile_size: int
    min_zoom: int
    max_zoom: int
    attribution: str
    attribution_url: str
    cache_ttl_seconds: int
    health: OWMTileHealth


@dataclass
class _Counters:
    cache_hits: int = 0
    cache_misses: int = 0
    coalesced_requests: int = 0
    rate_limited: int = 0
    upstream_ok: int = 0


class OWMTileService:
    """Cache + single-flight + token bucket around one tile provider."""

    def __init__(
        self,
        provider: OWMTileProvider,
        cache: TileCache,
        *,
        limiter: TokenBucket | None = None,
        clock: Callable[[], datetime] | None = None,
        flight_wait_seconds: float = DEFAULT_FLIGHT_WAIT_SECONDS,
    ) -> None:
        if flight_wait_seconds <= 0:
            raise ValueError("flight_wait_seconds must be positive")
        self._provider = provider
        self._cache = cache
        self._clock = clock or (lambda: datetime.now(UTC))
        self._limiter = limiter or TokenBucket(clock=self._clock)
        self._flight_wait_seconds = float(flight_wait_seconds)
        self._lock = threading.Lock()
        self._flights: dict[TileKey, threading.Event] = {}
        self._counters = _Counters()
        self._last_reason: TileErrorReason | None = None

    # -- public API -----------------------------------------------------------

    def get_tile(self, layer: str, z: int, x: int, y: int) -> TileResult:
        """Serve one tile from cache or upstream (single-flight per key)."""

        key = validate_tile_request(layer, z, x, y)
        if not self._provider.configured:
            # Never emit a placeholder: an unknown-looking image would read as
            # weather. The client shows "overlay unavailable" instead.
            raise TileNotConfigured()

        cached = self._cache.lookup(key, now=self._now())
        if cached is not None:
            self._count("cache_hits")
            return self._cached_result(cached, source="cache")

        self._count("cache_misses")
        event, is_leader = self._join_flight(key)
        if not is_leader:
            event.wait(self._flight_wait_seconds)
            return self._follower_result(key)
        try:
            return self._fetch(key)
        finally:
            self._leave_flight(key, event)

    @property
    def cache_ttl_seconds(self) -> int:
        """Freshness window used for ``Cache-Control`` on tile responses."""

        return self._cache.ttl_seconds

    def health(self) -> OWMTileHealth:
        stats = self._provider.stats()
        cache_stats = self._cache.stats()
        with self._lock:
            counters = _Counters(
                cache_hits=self._counters.cache_hits,
                cache_misses=self._counters.cache_misses,
                coalesced_requests=self._counters.coalesced_requests,
                rate_limited=self._counters.rate_limited,
                upstream_ok=self._counters.upstream_ok,
            )
        return build_tile_health(
            configured=self._provider.configured,
            cache_entries=cache_stats.entries,
            cache_bytes=cache_stats.bytes,
            memory_entries=cache_stats.memory_entries,
            cache_hits=counters.cache_hits,
            cache_misses=counters.cache_misses,
            coalesced_requests=counters.coalesced_requests,
            ttl_seconds=self._cache.ttl_seconds,
            stats=stats,
            now=self._now(),
        )

    def manifest(self, *, tile_url_template: str) -> OWMTileManifest:
        health = self.health()
        return OWMTileManifest(
            provider=health.provider,
            product=health.product,
            layers=health.layers,
            tile_url_template=tile_url_template,
            tile_size=TILE_SIZE,
            min_zoom=MIN_ZOOM,
            max_zoom=MAX_ZOOM,
            attribution=ATTRIBUTION,
            attribution_url=ATTRIBUTION_URL,
            cache_ttl_seconds=self._cache.ttl_seconds,
            health=health,
        )

    # -- fetch paths ----------------------------------------------------------

    def _fetch(self, key: TileKey) -> TileResult:
        now = self._now()
        stale = self._cache.lookup(key, now=now, allow_expired=True)

        if not self._limiter.try_acquire():
            self._count("rate_limited")
            self._note_reason("rate_limited")
            if stale is not None:
                return self._cached_result(stale, source="stale-cache")
            raise OWMUpstreamError("rate_limited")

        try:
            data, _content_type = self._provider.get_tile(key.layer, key.z, key.x, key.y)
        except TileNotConfigured:
            raise
        except OWMUpstreamError as exc:
            self._note_reason(exc.reason)
            if stale is not None:
                # Last-good, explicitly labelled: the UI keeps the overlay and
                # shows a staleness note instead of a hole in the map.
                return self._cached_result(stale, source="stale-cache")
            raise

        stored = self._cache.put(key, data, now=self._now())
        self._count("upstream_ok")
        return self._cached_result(stored, source="upstream")

    def _follower_result(self, key: TileKey) -> TileResult:
        cached = self._cache.lookup(key, now=self._now())
        if cached is not None:
            self._count("cache_hits")
            return self._cached_result(cached, source="cache")
        stale = self._cache.lookup(key, now=self._now(), allow_expired=True)
        if stale is not None:
            return self._cached_result(stale, source="stale-cache")
        with self._lock:
            reason = self._last_reason or "upstream_error"
        raise OWMUpstreamError(reason)

    def _cached_result(self, cached: CachedTile, *, source: TileSource) -> TileResult:
        now = self._now()
        return TileResult(
            data=cached.data,
            content_type=TILE_CONTENT_TYPE,
            source=source,
            fetched_at=cached.stored_at,
            age_seconds=round(cached.age_seconds(now), 3),
        )

    # -- single-flight --------------------------------------------------------

    def _join_flight(self, key: TileKey) -> tuple[threading.Event, bool]:
        with self._lock:
            event = self._flights.get(key)
            if event is not None:
                self._counters.coalesced_requests += 1
                return event, False
            event = threading.Event()
            self._flights[key] = event
            return event, True

    def _leave_flight(self, key: TileKey, event: threading.Event) -> None:
        with self._lock:
            self._flights.pop(key, None)
        event.set()

    # -- misc -----------------------------------------------------------------

    def _count(self, field: str) -> None:
        with self._lock:
            setattr(self._counters, field, getattr(self._counters, field) + 1)

    def _note_reason(self, reason: TileErrorReason) -> None:
        with self._lock:
            self._last_reason = reason

    def _now(self) -> datetime:
        value = self._clock()
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise ValueError("service clock must return a timezone-aware datetime")
        return value.astimezone(UTC)


__all__ = [
    "DEFAULT_FLIGHT_WAIT_SECONDS",
    "OWMTileManifest",
    "OWMTileService",
    "TileResult",
    "TileSource",
    "TokenBucket",
]
