---
name: MapLibre Region Map
description: Build or review the MapLibre + OpenFreeMap regional map — layers, time selector, OWM overlay, warning polygons, attribution and accessibility.
---

# MapLibre Region Map

Use this skill for T1-03/T1-07/T1-18 and any map change.

## Base

- MapLibre GL JS.
- OpenFreeMap Liberty: `https://tiles.openfreemap.org/styles/liberty`.
- No key. Attribution: “OpenFreeMap © OpenMapTiles Data from OpenStreetMap”.
- Do not bulk-download or prefetch tiles beyond OpenFreeMap limits.

## Layers

| Layer | Source | Notes |
|---|---|---|
| Region polygons | PostGIS → GeoJSON | Broad operational geometry; labelled approximate. |
| Monitoring points | API | Current + forecast summary; stale badge. |
| Official warnings | API | Provider polygon if available; else region marker `AREA UNKNOWN`. |
| Internal alerts | API | Distinct from official warnings. |
| Species presence | API | Broad region-level only; never exact coordinates. |
| Contractor coverage | API | Region-level. |
| Cases | API | Status/priority marker; cluster if needed. |

## Time selector

`NOW`, `+24h`, `+48h`, `+72h`, anchored to the selected reference time. Show UTC and local time. Switching updates point summaries and alert validity; it does not fabricate a continuous field.

## OWM overlay

Use a server proxy, never the key in the browser:

```json
{
  "type": "raster",
  "tiles": ["/api/v1/map-tiles/owm/{layer}/{z}/{x}/{y}.png"],
  "tileSize": 256,
  "attribution": "Weather data © OpenWeather"
}
```

Layers: `precipitation_new`, `clouds_new`, `wind_new`, `temp_new`, `pressure_new`. Cache ≥3 h. On 429/outage, hide the layer and show a note; basemap remains.

## Honesty rules

- Do not present sampled point forecasts as radar or a continuous field.
- Do not draw a fake polygon for a warning without geometry.
- Label current vs forecast vs observed.
- Show `STALE`/`PARTIAL`/`UNKNOWN` clearly; no all-clear from missing data.

## Accessibility

- Keyboard navigation and focus states.
- Legend with text + icon, not colour alone.
- List/table alternative for all map information.
- AA contrast; reduced motion.
- Screen-reader labels for points and warnings.

## Performance

- Server-side tile cache; limit concurrent tile requests.
- Paginate/cluster large warning sets (China).
- Lazy-load the map; keep initial render ≤3 s on a normal connection.
- Do not fetch weather directly from the browser.

## Testing

- Layer toggles and time selector.
- Stale/partial/unknown banners.
- OWM outage hides overlay without breaking the map.
- List alternative matches map data.
- No key in the built bundle.
