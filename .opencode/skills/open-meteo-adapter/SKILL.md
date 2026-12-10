---
name: Open-Meteo Adapter
description: Implement or review the Open-Meteo forecast adapter — endpoint, fields, batching, limits, caching, normalization and failure handling.
---

# Open-Meteo Adapter

Use this skill for T1-06 and any forecast-ingestion change.

## Endpoint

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

## Rules

- Server-side only; never call from the browser.
- Batch by region (6 points) or up to 20–30 points. Keep batches modest; per-location weighting is undocumented.
- Persist UTC; display in the region timezone.
- `valid_from` aligned to the hour; `valid_to = valid_from + 1h`.
- Label current vs forecast vs observed distinctly.
- Store `source`, `fetched_at`, `ingestion_run_id`, `mode`.
- Upsert on `(point_id, provider, valid_from, mode)`; never duplicate.
- Keep last-good data on failure and mark it `STALE`.

## Field mapping

| Domain field | API variable |
|---|---|
| `temperature_c` | `temperature_2m` |
| `wind_speed_kmh` | `wind_speed_10m` |
| `wind_gust_kmh` | `wind_gusts_10m` |
| `precipitation_mm` | `precipitation` |
| `weather_code` | `weather_code` |
| `valid_from` | `hourly.time[i]` |

`weather_code` is WMO 0–99; map to a human label in the UI, not in the adapter.

## Limits and terms

- 600/min, 5,000/h, 10,000/day; 300,000/month listed.
- >10 variables or >2 weeks of data counts as multiple calls.
- Free tier is **non-commercial**; educational demo is allowed. Document it.
- Attribution: “Weather data by Open-Meteo.com (CC BY 4.0)”.
- No official warnings endpoint. Do not invent one.

## Scheduling

- Default every 60 min; configurable, minimum 15.
- Use a DB advisory lock so only one worker runs.
- Manual refresh: rate-limited and audited.
- Timeout 10 s; max 3 attempts; exponential backoff with jitter.
- Partial batch: commit successes, mark `PARTIAL`, record failed coordinates.

## Testing

- Fixture with 2 points, 72 hourly rows, missing values.
- Test upsert idempotency (run twice → same row count).
- Test stale fallback (provider error → last-good + `STALE`).
- Test partial batch.
- Test timezone conversion and unit values.
- No live calls in CI.

## Do not

- Add a paid provider.
- Poll per browser or per page load.
- Treat missing data as zero or all-clear.
- Scrape Open-Meteo HTML pages.
