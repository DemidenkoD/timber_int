"""Server-side OpenWeatherMap raster overlay: proxy, cache and manifest.

The browser never talks to ``tile.openweathermap.org`` (``docs/specs/07`` §4):
every tile passes through ``/api/v1/map-tiles/owm/{layer}/{z}/{x}/{y}.png`` and
is cached by ``(layer, z, x, y)`` for at least three hours.

* :class:`~app.map_tiles.cache.TileCache` — filesystem store with a bounded
  in-memory LRU in front; no Redis, no database table, no extra service.
* :class:`~app.map_tiles.service.OWMTileService` — cache lookup, single-flight
  coalescing, account-wide 60 calls/minute token bucket and stale-tile
  fallback.
* ``routes`` — the tile endpoint and the manifest consumed by the map
  (T1-18 owns the frontend).
"""

from __future__ import annotations

from .cache import (
    DEFAULT_MAX_DISK_BYTES,
    DEFAULT_MEMORY_ENTRIES,
    DEFAULT_TTL_SECONDS,
    CachedTile,
    TileCache,
    TileCacheStats,
)
from .service import (
    DEFAULT_FLIGHT_WAIT_SECONDS,
    OWMTileManifest,
    OWMTileService,
    TileResult,
    TileSource,
    TokenBucket,
)

__all__ = [
    "DEFAULT_FLIGHT_WAIT_SECONDS",
    "DEFAULT_MAX_DISK_BYTES",
    "DEFAULT_MEMORY_ENTRIES",
    "DEFAULT_TTL_SECONDS",
    "CachedTile",
    "OWMTileManifest",
    "OWMTileService",
    "TileCache",
    "TileCacheStats",
    "TileResult",
    "TileSource",
    "TokenBucket",
]
