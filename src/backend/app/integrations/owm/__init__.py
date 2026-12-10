"""OpenWeatherMap Weather Maps 1.0 overlay adapter (Phase 1, no AI).

Layers and contract follow ``docs/specs/07`` §4 and were re-checked with
context7 (OpenWeatherMap docs) for the endpoint, the five ``*_new`` layers,
256 px tiles and the free-tier 60 calls/minute budget.

* :class:`~app.integrations.owm.provider.OWMTileProvider` — allow-listed,
  timeout/retry-bounded PNG transport. It never caches and never counts a
  rate budget.
* ``types`` — validated :class:`TileKey`, layer allow-list, static attribution
  and the small set of secret-free error classes.
* ``health`` — ``OK``/``STALE``/``FAILED``/``UNKNOWN`` overlay-health snapshot.

Caching, single-flight coalescing, the account-wide token bucket and the HTTP
surface live in :mod:`app.map_tiles` (still in-process, no new service). Domain
code imports only these normalized types; it never sees a provider URL.
"""

from __future__ import annotations

from .health import (
    STATE_FAILED,
    STATE_OK,
    STATE_STALE,
    STATE_UNKNOWN,
    OWMTileHealth,
    build_tile_health,
)
from .provider import (
    DEFAULT_BASE_URL,
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_USER_AGENT,
    OWMTileProvider,
    ProviderStats,
    normalize_base_url,
)
from .types import (
    ALLOWED_LAYER_SET,
    ALLOWED_LAYERS,
    ATTRIBUTION,
    ATTRIBUTION_URL,
    MAX_ZOOM,
    MIN_ZOOM,
    PRODUCT_NAME,
    PROVIDER_NAME,
    TILE_CONTENT_TYPE,
    TILE_SIZE,
    UPSTREAM_CALLS_PER_MINUTE,
    OWMUpstreamError,
    TileErrorReason,
    TileKey,
    TileNotConfigured,
    TileRequestError,
    validate_tile_request,
)

__all__ = [
    "ALLOWED_LAYERS",
    "ALLOWED_LAYER_SET",
    "ATTRIBUTION",
    "ATTRIBUTION_URL",
    "DEFAULT_BASE_URL",
    "DEFAULT_MAX_ATTEMPTS",
    "DEFAULT_TIMEOUT_SECONDS",
    "DEFAULT_USER_AGENT",
    "MAX_ZOOM",
    "MIN_ZOOM",
    "PRODUCT_NAME",
    "PROVIDER_NAME",
    "STATE_FAILED",
    "STATE_OK",
    "STATE_STALE",
    "STATE_UNKNOWN",
    "TILE_CONTENT_TYPE",
    "TILE_SIZE",
    "UPSTREAM_CALLS_PER_MINUTE",
    "OWMTileHealth",
    "OWMTileProvider",
    "OWMUpstreamError",
    "ProviderStats",
    "TileErrorReason",
    "TileKey",
    "TileNotConfigured",
    "TileRequestError",
    "build_tile_health",
    "normalize_base_url",
    "validate_tile_request",
]
