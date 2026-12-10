# Map tile proxy and cache (`app.map_tiles`)

The browser never calls OpenWeatherMap. `docs/specs/07` §4 requires a
server-side proxy/cache, so every raster tile is fetched by the API, cached by
`(layer, z, x, y)` and served from `/api/v1/map-tiles`.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/map-tiles/owm/{layer}/{z}/{x}/{y}.png` | PNG tile (proxied or cached) |
| `GET` | `/api/v1/map-tiles/owm` | Manifest for the MapLibre source |

Both require an authenticated principal with `admin`, `specialist` or
`manager`. Region scope is **not** applied: a raw tile is geographic, not
partitioned by region and carries no per-region business records.

### Manifest contract (consumed by T1-18)

```json
{
  "provider": "openweathermap",
  "product": "Weather Maps 1.0",
  "layers": ["precipitation_new", "clouds_new", "wind_new", "temp_new", "pressure_new"],
  "tile_url_template": "/api/v1/map-tiles/owm/{layer}/{z}/{x}/{y}.png",
  "tile_size": 256,
  "min_zoom": 0,
  "max_zoom": 12,
  "attribution": "Weather data © OpenWeather",
  "attribution_url": "https://openweathermap.org/",
  "cache_ttl_seconds": 10800,
  "health": { "state": "OK | STALE | FAILED | UNKNOWN", "...": "..." }
}
```

The corresponding MapLibre source is exactly the snippet in specs/07 §4:

```json
{
  "type": "raster",
  "tiles": ["/api/v1/map-tiles/owm/{layer}/{z}/{x}/{y}.png"],
  "tileSize": 256,
  "attribution": "Weather data © OpenWeather"
}
```

### Tile response headers

| Header | Meaning |
|---|---|
| `Cache-Control: public, max-age=<remaining ttl>` | Browser/CDN freshness |
| `X-OWM-Tile-Source` | `upstream` \| `cache` \| `stale-cache` |
| `X-OWM-Tile-Fetched-At` | UTC ISO-8601 store time |
| `X-OWM-Tile-Age-Seconds` | Age of the served bytes |

### Failure statuses

| Status | Code | UI behaviour |
|---|---|---|
| `401` | `UNAUTHORIZED` | redirect to login |
| `422` | `INVALID_TILE_REQUEST` | programming error; layer hidden |
| `503` | `OWM_NOT_CONFIGURED` | hide overlay, note "not configured" |
| `503` | `OWM_OVERLAY_UNAVAILABLE` | hide overlay, status note; basemap stays |

No failure returns an image, so a status can never be mistaken for weather.

## Cache design

- **Two tiers**: bounded in-process LRU (`memory_entries`, default 512) in front
  of PNG files on disk. No Redis, no database table, no extra service
  (NFR-09, C-18).
- **Layout**: `<root>/<layer>/<z>/<x>/<y>.png`. Paths are built from validated
  integers and an allow-listed layer only — no request string ever reaches the
  filesystem, so traversal is impossible.
- **Directory**: `OWM_TILE_CACHE_DIR` if set, otherwise
  `<os temp dir>/timber-intelligence/owm-tiles`.
- **TTL**: `settings.owm_tile_cache_ttl_seconds`, clamped to the ≥3 h floor
  (`MIN_TTL_SECONDS = 10800`). Expired entries are not fresh; they are only
  served as `stale-cache` when upstream fails.
- **Disk cap**: `DEFAULT_MAX_DISK_BYTES` = 64 MiB; oldest entries are evicted
  first. Writes are atomic (`os.replace`).
- **Single-flight**: concurrent misses for the same key produce one upstream
  call; followers wait for the leader and then read the cache.
- **Budget**: a non-blocking token bucket (capacity 60, refill 1/s) spends one
  token per upstream attempt. On exhaustion a cached/stale tile is served or
  `OWM_OVERLAY_UNAVAILABLE` is returned — never a sleep, spin or retry loop.

## Settings follow-ups (owned elsewhere)

- `OWM_TILE_CACHE_DIR` is read from the environment in `routes.py` because
  `app/core/settings.py` is owned by another task; it should become a typed
  setting (and be documented in `.env.example`).
- The cache directory should be a Compose volume if tiles must survive a
  restart; it is a pure cache, so a temp-dir default is safe either way.
- `app/api/router.py` (`FEATURE_ROUTER_MODULES`) must list
  `app.map_tiles.routes`; the module-level `router` is ready.
