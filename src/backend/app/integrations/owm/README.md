# OWM Weather Maps 1.0 adapter (`app.integrations.owm`)

Server-side adapter for the raster map overlay. Contract authority is
`docs/specs/07` §4; provider facts were re-checked with context7
(OpenWeatherMap documentation) before implementation.

## Contract

```http
GET https://tile.openweathermap.org/map/{layer}/{z}/{x}/{y}.png?appid=<KEY>
```

| Item | Value | Source |
|---|---|---|
| Layers | `precipitation_new`, `clouds_new`, `wind_new`, `temp_new`, `pressure_new` | specs/07 §4; context7 |
| Tile size | 256 px PNG | specs/07 §4; context7 |
| Free tier | 60 calls/min, 1,000,000 calls/month, account-wide | context7 (free plan page) |
| Tile refresh | ~3 h; cache TTL ≥ 3 h | specs/07 §4 (spec is the authority) |
| Attribution | `Weather data © OpenWeather`, link required | specs/07 §4, §11 |
| Not available on free plan | One Call government alerts | specs/07 §2 |

Zoom is bounded `0..12` locally (cost guard); `x`/`y` must satisfy
`0 <= x,y < 2**z`. Unknown layers and out-of-range coordinates are rejected
before any cache or network access.

## Modules

| Module | Responsibility |
|---|---|
| `types.py` | Layer allow-list, `TileKey`, validation, secret-free error classes, attribution, limits |
| `provider.py` | Allow-listed HTTPS transport: timeout, ≤3 attempts, size cap, no redirects, error classification, counters |
| `health.py` | `OK` / `STALE` / `FAILED` / `UNKNOWN` overlay-health snapshot |

Caching, single-flight and the token bucket live in `app.map_tiles`.

## Safety notes

- The `appid` is only ever placed in the request query by `httpx`; it is never
  logged, returned or embedded in an exception message. `httpx` and `httpcore`
  loggers are pinned to `WARNING` at import because their `INFO` line contains
  the full URL.
- No placeholder image is ever produced: an unavailable overlay is an HTTP
  status, not a fake weather picture.
