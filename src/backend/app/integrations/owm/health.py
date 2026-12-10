"""Health/coverage read model for the OWM tile overlay (P1-03, AC-08, C-09).

The map overlay is optional (``docs/specs/07`` §6): when it is unavailable the
basemap and every other layer must keep working, and the UI must say so. This
module therefore reports an explicit state, never a boolean:

* ``OK``      — a tile was fetched successfully inside the cache TTL.
* ``STALE``   — only older cached tiles remain (served, but flagged).
* ``FAILED``  — the last attempt failed and there is no cached tile to serve.
* ``UNKNOWN`` — no key configured, or nothing fetched yet. No data is not an
  all-clear (C-09).

The payload never contains the provider key, the upstream URL or a query
string; only a machine-safe failure class (:data:`TileErrorReason`).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from .provider import ProviderStats
from .types import (
    ALLOWED_LAYERS,
    ATTRIBUTION,
    ATTRIBUTION_URL,
    MAX_ZOOM,
    MIN_ZOOM,
    PRODUCT_NAME,
    PROVIDER_NAME,
    TILE_SIZE,
    UPSTREAM_CALLS_PER_MINUTE,
)

STATE_OK = "OK"
STATE_STALE = "STALE"
STATE_FAILED = "FAILED"
STATE_UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class OWMTileHealth:
    """Normalized overlay-health snapshot (provider-format-free, secret-free)."""

    provider: str
    product: str
    state: str
    configured: bool
    layers: tuple[str, ...]
    tile_size: int
    min_zoom: int
    max_zoom: int
    attribution: str
    attribution_url: str
    cache_ttl_seconds: int
    cache_entries: int
    cache_bytes: int
    memory_entries: int
    cache_hits: int
    cache_misses: int
    coalesced_requests: int
    upstream_calls: int
    upstream_failures: int
    rate_limited: int
    upstream_limit_per_minute: int
    last_success_at: datetime | None
    last_error_at: datetime | None
    last_error_class: str | None
    last_status_code: int | None
    generated_at: datetime


def _state(
    *,
    configured: bool,
    last_success_at: datetime | None,
    last_error_at: datetime | None,
    cache_entries: int,
    ttl_seconds: int,
    now: datetime,
) -> str:
    if not configured:
        return STATE_UNKNOWN
    if cache_entries == 0 and last_success_at is None:
        # A failure with nothing to serve is FAILED; a silent start is UNKNOWN.
        return STATE_FAILED if last_error_at is not None else STATE_UNKNOWN
    if last_success_at is None:
        return STATE_FAILED if last_error_at is not None else STATE_UNKNOWN
    if last_error_at is not None and last_error_at > last_success_at:
        # The newest attempt failed. Cached tiles are last-good, not current.
        return STATE_STALE
    age = (now - last_success_at).total_seconds()
    if age > ttl_seconds:
        return STATE_STALE
    return STATE_OK


def build_tile_health(
    *,
    configured: bool,
    cache_entries: int,
    cache_bytes: int,
    memory_entries: int,
    cache_hits: int,
    cache_misses: int,
    coalesced_requests: int,
    ttl_seconds: int,
    stats: ProviderStats,
    now: datetime | None = None,
) -> OWMTileHealth:
    """Compose the health snapshot from provider counters and cache statistics."""

    generated_at = now or datetime.now(UTC)
    if generated_at.tzinfo is None:
        raise ValueError("now must be timezone-aware UTC")
    generated_at = generated_at.astimezone(UTC)

    state = _state(
        configured=configured,
        last_success_at=stats.last_success_at,
        last_error_at=stats.last_error_at,
        cache_entries=cache_entries,
        ttl_seconds=ttl_seconds,
        now=generated_at,
    )
    return OWMTileHealth(
        provider=PROVIDER_NAME,
        product=PRODUCT_NAME,
        state=state,
        configured=configured,
        layers=ALLOWED_LAYERS,
        tile_size=TILE_SIZE,
        min_zoom=MIN_ZOOM,
        max_zoom=MAX_ZOOM,
        attribution=ATTRIBUTION,
        attribution_url=ATTRIBUTION_URL,
        cache_ttl_seconds=ttl_seconds,
        cache_entries=cache_entries,
        cache_bytes=cache_bytes,
        memory_entries=memory_entries,
        cache_hits=cache_hits,
        cache_misses=cache_misses,
        coalesced_requests=coalesced_requests,
        upstream_calls=stats.upstream_calls,
        upstream_failures=stats.failures,
        rate_limited=stats.rate_limited,
        upstream_limit_per_minute=UPSTREAM_CALLS_PER_MINUTE,
        last_success_at=stats.last_success_at,
        last_error_at=stats.last_error_at,
        last_error_class=stats.last_error_class,
        last_status_code=stats.last_status_code,
        generated_at=generated_at,
    )


__all__ = [
    "STATE_FAILED",
    "STATE_OK",
    "STATE_STALE",
    "STATE_UNKNOWN",
    "OWMTileHealth",
    "build_tile_health",
]
