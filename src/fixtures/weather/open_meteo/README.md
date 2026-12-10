# Weather fixtures — Open-Meteo

**Provenance: `SYNTHETIC`.** These payloads are hand-authored for the
deterministic demo and test suite. They are **not** live observations, **not**
recorded provider traffic, and must never be presented as current weather.

- **Shape / source:** mirrors the documented `GET https://api.open-meteo.com/v1/forecast`
  response for a multi-location request (`specs/07` §3). Multi-location
  responses are JSON arrays aligned with the requested `latitude`/`longitude`
  order. `timezone=UTC`, `wind_speed_unit=kmh`, `precipitation_unit=mm`.
- **Metadata:** every file has a top-level `_fixture` block with `source`,
  `mode`, `fetched_at`, `valid_from`, `valid_to`, a `SYNTHETIC` label and a
  “shape recorded from public API docs; values synthetic” note. The provider
  response body is under `response`.
- **Fetch date:** 2026-12-06 (synthetic construction date; no network call was
  made). `hourly.time` values are also 2026-12-06 in UTC.
- **Attribution:** real Open-Meteo data would be “Weather data by
  Open-Meteo.com (CC BY 4.0)”. These fixtures contain no provider data.
- **Personal data:** none. Coordinates are broad, representative operational
  points (Amazon basin, Borneo), not sensitive specimen or site locations.

## Files

| File | Purpose |
|---|---|
| `forecast_multi_location.json` | Two locations, six hourly rows each, all values present. Exercises field mapping, ordering and provenance. |
| `forecast_multi_location_missing.json` | Two locations, four hourly rows each, with `null` values in temperature, gust, precipitation and weather code. Exercises explicit `UNKNOWN`/`None` handling (never zero). |

## Units

| Variable | Unit |
|---|---|
| `temperature_2m` | °C |
| `wind_speed_10m`, `wind_gusts_10m` | km/h |
| `precipitation` | mm |
| `weather_code` | WMO code (0–99) |

Do not edit these files for live ingestion. Live payloads are fetched by the
T1-06 HTTP client and normalized through the same `normalize.py` path.
