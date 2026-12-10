# Open-Meteo forecast adapter and ingestion (T1-06a / T1-06)

**Status:** Phase 1 implementation, deterministic, no AI. The adapter
(`T1-06a`) plus the ingestion job, idempotent DB upsert, APScheduler worker,
advisory lock and integration-health endpoint (`T1-06`) are implemented.

## Contract

```http
GET https://api.open-meteo.com/v1/forecast
  ?latitude=<lat1>,<lat2>,...
  &longitude=<lon1>,<lon2>,...
  &current=temperature_2m,wind_speed_10m,wind_gusts_10m,precipitation,weather_code
  &hourly=temperature_2m,wind_speed_10m,wind_gusts_10m,precipitation,weather_code
  &forecast_hours=72
  &wind_speed_unit=kmh
  &precipitation_unit=mm
  &timezone=UTC
```

- No API key. Server-side calls only; the browser never talks to Open-Meteo.
- `timezone=UTC` is mandatory. `valid_from` is persisted on the UTC hour and
  `valid_to = valid_from + 1 hour` (`specs/03` §11).
- `current` values are labelled separately from hourly forecast values. They
  are not observations and must not be rendered as radar or a continuous field.

## Provider limits and terms (`specs/07` §3)

| Limit | Value |
|---|---|
| Requests | 600/min, 5,000/hour, 10,000/day, 300,000/month (listed) |
| Batch size | Up to 20 points per request in this adapter (well inside the documented 20–30 range) |
| Variable cost | More than 10 variables or more than 2 weeks of data counts as multiple calls |
| Auth | None |
| Free tier | **Non-commercial**; educational/demo use only. Document this limitation. |
| Attribution | **“Weather data by Open-Meteo.com (CC BY 4.0)”** — must remain visible wherever values are shown |

The adapter does not self-throttle globally; the worker scheduler enforces the
60-minute default (minimum 15), and batching keeps a 30-point seed set at two
requests per cycle. Timeout/retry bounds in the adapter keep a failing provider
from consuming the refresh cycle, and the worker circuit breaker opens after
three consecutive FAILED runs.

## Public API

- `OpenMeteoForecastProvider` — async HTTP provider.
  - `base_url` defaults to `https://api.open-meteo.com/v1`.
  - `timeout=10.0`, `max_attempts=3`.
  - `fetch(points, horizon_hours=72, mode=Mode.LIVE, ingestion_run_id=None)`.
  - Injectable `client`, `sleep`, `clock` and `rng` for deterministic tests.
- `FixtureForecastProvider` — deterministic fixture-backed provider for tests
  and replay; never opens a socket, and returns the same canonical
  `ForecastBatch`/`ForecastRecord` types as the live HTTP path.
- `normalize_forecast_response` — the single pure normalizer. Domain code
  imports normalized types, never provider JSON.
- `ForecastBatch.health` — `OK`, `PARTIAL`, `FAILED` or `UNKNOWN`.
  `STALE` is computed by the ingestion/health read model from the age of the last-good snapshot.

Modules: `types.py` (canonical model/protocol), `normalize.py` (pure mapping),
`provider.py` (HTTP + batching/retries), `fixture_provider.py` (replay/tests),
`ingest.py` (`IngestionRun` lifecycle + idempotent `WeatherForecast` upsert),
`health.py` (integration-health read model) and `routes.py`
(`GET /api/v1/integrations/open-meteo/health`). The worker job lives in
`app/worker/forecast_job.py`; scheduler/signal handling in
`app/worker/scheduler.py` and `app/worker/main.py`. There is no second protocol
or batch module.

## Failure handling

| Condition | Behaviour |
|---|---|
| Timeout / transport error | Retry up to 3 attempts with exponential backoff + jitter (injectable sleep; tests never wait) |
| `429` / `5xx` | Retry with the same bounded policy |
| `4xx` validation/auth | **No retry**; structured `http_4xx` error |
| Invalid JSON | No retry; structured `invalid_json` error |
| Unexpected shape | No retry; structured `invalid_payload` error; the whole chunk is rejected rather than committing partial garbage |
| Response > 2 MB | Structured `response_too_large` error; no retry |
| One batch fails after retries | Successful batches are upserted; the run is `PARTIAL`; `errors` carry the failed point IDs and codes |
| All batches fail | No records, structured errors, run `FAILED`; values are never fabricated |
| Invalid hourly timestamp | Record skipped, reported via `invalid_timestamp`; if some rows survive the run is `PARTIAL` |
| Database batch failure | That batch is rolled back, the error is recorded and other batches continue |

The worker records an `IngestionRun` for every attempt (`RUNNING` →
`SUCCESS`/`PARTIAL`/`FAILED`). Last-good rows are never deleted; the health
endpoint reports their age and an explicit `STALE`/`FAILED`/`NO_DATA` state.
The scheduler is single-flight via PostgreSQL session-level advisory lock key
`0x746D62725F6F6D65` (`8389469924228033893`, ASCII `tmbr_ome`).

## Security

- Base URLs are allow-listed to `https://api.open-meteo.com` (root, `/v1` or
  `/v1/forecast` only). Non-HTTPS, custom ports, userinfo, query strings,
  fragments, look-alike hosts and path traversal are rejected before any
  request is made.
- Redirects are disabled for internally created clients.
- No user-supplied URL is ever fetched.
- Response bodies are capped; JSON parse failures become structured errors.
- No secret is required or logged. The exact `User-Agent` contact string is an
  open decision; override `user_agent` from configuration.

## Provenance and normalization

Every `ForecastRecord` / `CurrentConditions` carries `provider="open-meteo"`,
`source_record_id` (the provider supplies no per-row ID, so it is `None`),
`fetched_at`, `valid_from`/`valid_to`, `ingestion_run_id` (assigned by the ingestion job)
and `mode` (`LIVE`/`REPLAY`). Domain code never parses provider formats.

Mapping (`specs/07` §3):

| Normalized field | Open-Meteo variable |
|---|---|
| `temperature_c` | `temperature_2m` |
| `wind_speed_kmh` | `wind_speed_10m` |
| `wind_gust_kmh` | `wind_gusts_10m` |
| `precipitation_mm` | `precipitation` |
| `weather_code` | `weather_code` (WMO, 0–99) |

Missing or `null` values become `None`; they are **never** coerced to `0`.
Deterministic ordering is point order, then ascending `valid_from`.

## What is NOT ingested

- **No alerts/warnings.** Open-Meteo has no official warning endpoint; do not
  look for one. Official warnings come from the warning adapters (T1-08).
- No OpenWeatherMap One Call alerts; OWM is only a map-tile/current provider.
- No radar, interpolated field or synthetic observation is produced from point
  forecasts.

## Fixtures

`src/fixtures/weather/open_meteo_success.json` and
`src/fixtures/weather/open_meteo_malformed.json` are deterministic synthetic
samples with a top-level `_fixture` block (`source`, `mode`, `fetched_at`,
`valid_from`, `valid_to`, `SYNTHETIC` label and notes). Their shape follows the
public API documentation; **the values are synthetic** and are never live data.
`src/fixtures/weather/open_meteo/` contains the two-location protocol fixtures used
by the fixture provider and replay tests; their response body sits under
`response` beneath the same `_fixture` provenance block.

Use `FixtureForecastProvider` (or the raw fixtures via
`normalize_forecast_response`) for unit, integration and replay work. Do not
edit fixtures for live ingestion; live payloads go through the same
normalization path.

## Tests

From `src/backend` (the no-DB subset skips database tests cleanly):

```bash
uv run --extra dev pytest ../../tests/integration -q
DATABASE_URL=postgresql+psycopg://timber:timber@127.0.0.1:5433/timber_w2_test \
  uv run --extra dev pytest ../../tests/integration -q
```

No live network, provider key or shared database is required. HTTP is mocked
with `respx`/`MockTransport`; the clock, sleep and provider are injected.

## Remaining / out of this task

- Manual-refresh rate limit and audit (admin surface, T1-15).
- Persistence of `current` conditions: the normalized values exist but the
  Phase 1 schema has no current-conditions table, so only hourly rows are
  stored. No migration is created by this task.
- Replay ingestion wiring: a REPLAY tick without an injected fixture provider
  is skipped rather than calling the live provider (C-04); T1-19 owns replay.
