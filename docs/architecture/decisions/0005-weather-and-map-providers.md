# ADR-0005 — Weather and Map Providers

**Status:** proposed · **Date:** 2026-12-06

## Context

The demo focuses on Asia, South America and the Gulf of Mexico. It needs free forecast data, a free basemap and, where feasible, official warnings. Open-Meteo provides hourly forecasts and 72h horizons without a key. OpenWeatherMap's free plan provides Weather Maps 1.0 tiles but not One Call alerts. Official warning coverage outside Europe/US is fragmented.

## Decision

- **Forecast:** Open-Meteo `/v1/forecast` — current + hourly 72h, batched by region, server-side only, 60-minute default refresh.
- **Map overlay/secondary:** OpenWeatherMap Weather Maps 1.0 raster tiles (precipitation, clouds, wind, temperature) with a server-side tile cache (TTL ≥ 3 h) and 10-minute current-condition refresh where used. No One Call alerts on the free plan.
- **Basemap:** MapLibre GL JS + OpenFreeMap Liberty style.
- **Warnings:** provider-agnostic adapter. Use an accessible free official/official-grade source for the selected regions where available (GDACS, national CAP feeds); otherwise use clearly labelled replay fixtures. Never relabel internal alerts as official.
- **Attribution:** Open-Meteo (CC BY 4.0), OpenWeather, OpenFreeMap/OpenMapTiles/OSM, warning provider, POWO/WCVP and Species+ as applicable.

## Consequences

Positive:

- Zero provider cost for the demo.
- Hourly 72h forecast quality from Open-Meteo.
- OWM fills the one gap Open-Meteo cannot: map raster overlays.
- Provider adapters are replaceable.

Negative:

- Open-Meteo free tier is non-commercial only.
- OWM free plan lacks alerts and updates map tiles every 3 h.
- Warning coverage is incomplete and must be disclosed.
- Multiple attributions must be maintained.

Mitigations: document terms, cache aggressively, display coverage limits, keep replay fixtures, record provider limitations in `docs/specs/07`.

## Alternatives

- OWM as primary forecast: rejected (3-hourly, 5-day free data; 60/min).
- Paid weather/map provider: rejected (zero-cost constraint).
- MeteoAlarm/NWS: not applicable to the selected regions.
- MapTiler free: viable, but non-commercial and logo requirement; OpenFreeMap preferred.
