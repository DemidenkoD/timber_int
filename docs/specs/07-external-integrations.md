# 07 — External Integrations

**Status:** approved at G1 (2026-12-06) · **Version:** 0.1 · **Date:** 2026-12-06

> **v0.2 amendment (2026-12-07):** §5.6 adds the official-warning event-type → hazard-class/impact-tier map required by D-61. Provider contracts, polling and normalisation are unchanged; G2 re-acceptance is pending.

## 1. Principles

- Server-side calls only. No provider key or provider call in the browser.
- Every record stores `source`, `source_record_id`, `fetched_at`, `valid_from`, `valid_to`, `ingestion_run_id`, `mode`.
- Normalize at the adapter boundary; domain code never parses provider formats.
- Fail visibly: `OK`, `STALE`, `PARTIAL`, `FAILED`, `UNKNOWN` are distinct states.
- No scraping where an official feed exists. No paid provider in the demo path (`C-03`, `NFR-08`). Note: Teczka A7 envisages open and optionally paid weather APIs (~1,000–1,500 events/year) for a future production rollout; for the academic demo, only free-tier/open sources are permitted (`D-38`).
- Out-of-region wildfire edge cases (e.g., Teczka A7 Oregon wildfires / bigleaf maple) are not polled as live operational regions (`D-05`); where exercised in stress fixtures, they enter via replay fixtures, GDACS, or optional NASA EONET disaster-overlay adapters (`D-38`).
- Respect terms, attribution, rate limits and `User-Agent` requirements.
- Provider contracts are versioned and testable with checked-in fixtures.

## 2. Provider matrix

| Provider | Use | Auth | Free limits / terms | Refresh | MVP |
|---|---|---|---|---|---|
| **Open-Meteo** | Current + hourly 72h forecast | None | 600/min, 5,000/h, 10,000/day, 300k/month; non-commercial free; CC BY 4.0 | 60 min (min 15) | **Yes** |
| **OpenWeatherMap Weather Maps 1.0** | Raster map overlays | API key | 60/min, 1M/month; ODbL; attribution; tiles update ~3 h | Tile cache ≥3 h; current/map calls 10 min | **Yes** |
| **Brazil INMET** | Official warnings | None | Public domain; cite INMET | 15 min | **Yes** |
| **Mexico SMN/CONAGUA** | Official warnings | None | CC BY 4.0; polygons | 15 min | **Yes** |
| **China CMA via WMO SWIC mirror** | Official warnings | None | Free reuse; cite CMA/WMO; Chinese only | 15 min | **Yes** |
| **India NDMA SACHET** | Official disaster/met warnings | None | Government of India; cite NDMA/IMD | 15 min | **Yes** |
| **Malaysia MET (`data.gov.my`)** | Official warnings | None | 4 req/min; CC BY 4.0 | 15 min | **Yes** |
| **GDACS** | Global disaster overlay | None | 100 records/request; cite GDACS | 15 min | **Yes** |
| Thailand TMD | Official warnings | None | Public domain | 15 min | Stretch |
| Indonesia BMKG | Official warnings | None | Public domain; browser-like UA | 15 min | Stretch |
| Belize NMS | Official warnings | None | Public domain | 15 min | Stretch |
| Colombia IDEAM | Official warnings | None | Verify reachability | 15 min | Optional |
| Vietnam NCHMF | Official warnings | None | Unreliable from test networks | 15 min | Fixture only |
| Peru / Bolivia / Guatemala / Honduras | No machine-readable feed found | — | HTML only; legacy CAP dead since 2018 | — | **UNKNOWN + fixture** |
| OpenWeatherMap One Call | Government alerts | Key + card | Not on free plan | — | **No** |
| NASA EONET | Context only | None | Open data | 30 min | Optional |
| Kew WCVP / POWO | Taxonomy + broad distribution | None | WCVP CC BY 3.0; POWO citation | Seed-time | **Yes (curated)** |
| Species+ | CITES references | Free token | Non-commercial; no redistribution | Manual/curated | Optional |
| OpenFreeMap | Basemap | None | Free; attribution; offline limits | CDN | **Yes** |

## 3. Open-Meteo contract

### Request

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

- Batch by region (6 points) or up to 20–30 points. Keep batches modest; per-location weighting is not documented.
- Use `timezone=UTC` for persistence; convert for display.
- Store `time` as UTC; `valid_from` aligned to the hour.
- `weather_code` is WMO code; map to label in the UI.
- Current values are "current"; hourly values are forecast. Label them separately.

### Limits and terms

- 600 requests/min, 5,000/hour, 10,000/day; 300,000/month listed.
- More than 10 variables or more than 2 weeks of data counts as multiple calls.
- Free tier is **non-commercial**; educational use is allowed. Document this limitation.
- Attribution: “Weather data by Open-Meteo.com (CC BY 4.0)”.
- No official warnings endpoint; do not look for one.

### Normalization

`WeatherForecast` row per point/hour:

| Field | Source |
|---|---|
| `temperature_c` | `temperature_2m` |
| `wind_speed_kmh` | `wind_speed_10m` |
| `wind_gust_kmh` | `wind_gusts_10m` |
| `precipitation_mm` | `precipitation` |
| `weather_code` | `weather_code` |
| `valid_from` | `hourly.time[i]` |
| `source` | `open-meteo` |
| `mode` | request mode |

### Failure handling

- Timeout 10 s; max 3 attempts with backoff.
- On failure, keep last-good rows; mark feed `STALE` with age.
- Partial batch: commit successful locations with `PARTIAL`; record failed coordinates.
- Manual refresh: rate-limited (e.g. 1 per 5 min per admin) and audited.

## 4. OpenWeatherMap contract

### Use

Only **Weather Maps 1.0** raster overlays and optional current-condition badges. Do **not** use One Call alerts (not available on the free plan).

```http
GET https://tile.openweathermap.org/map/{layer}/{z}/{x}/{y}.png?appid=<KEY>
```

Layers: `precipitation_new`, `clouds_new`, `wind_new`, `temp_new`, `pressure_new`.

### Limits and caching

- Free: 60 calls/min, 1,000,000/month; account-wide.
- Tiles update about every 3 hours; cache TTL ≥ 3 h.
- Server-side tile proxy/cache is mandatory. Do not let each browser fetch OWM directly.
- On 429: serve cached tile if present; otherwise hide the layer and show a status note.
- Attribution: visible “Weather data © OpenWeather” with link.

### MapLibre integration

Add a raster source and layer:

```json
{
  "type": "raster",
  "tiles": ["/api/v1/map-tiles/owm/{layer}/{z}/{x}/{y}.png"],
  "tileSize": 256,
  "attribution": "Weather data © OpenWeather"
}
```

The API proxies to OWM with the server key and caches by `(layer, z, x, y)`.

## 5. Official warnings

### 5.1 Coverage by region

| Region | Sources | Gaps / state |
|---|---|---|
| `SAM-AMZ` | Brazil INMET (GeoJSON `ativos` + RSS/CAP) | Peru, Bolivia: `UNKNOWN` (HTML only). Colombia IDEAM optional/unverified; labelled fixture covers the gap until verified (D-18). |
| `LAT-GULF` | Mexico SMN (Atom→CAP, polygons), Belize NMS (CAP RSS) | Guatemala and Honduras: `UNKNOWN` (no CAP feed). Honduras is in the region's sourcing scope (D-38) but has no warning provider, so its hazard state renders `UNKNOWN`, never "no hazard". |
| `IND-WGH` | India NDMA SACHET (CAP index) | IMD CAP feed stale (last build 2026-09-27); optional IMD API key. |
| `CHN-YUN` | China CMA via WMO SWIC mirror (CAP RSS) | Chinese only; very high volume; aggregate/dedupe. |
| `SEA-ISL` | Malaysia `data.gov.my` (JSON), GDACS overlay; TMD/BMKG stretch | Vietnam: `UNKNOWN` (unreliable feed). |

`GDACS` is a **disaster alert overlay**, not an official meteorological warning. It is labelled as such. It does not fill national coverage gaps, is excluded from automatic case correlation and priority, and a human may quick-open a manual investigation from one of its events (D-56).

### 5.2 Adapter priority

**MVP (P0):**

1. `inmet` — `https://apiprevmet3.inmet.gov.br/avisos/ativos` (GeoJSON) and `/avisos/rss` (semantics).
2. `smn_mx` — `https://smn.conagua.gob.mx/tools/PHP/feedsmn/cap.php` (Atom → CAP).
3. `cma_wmo` — `https://severeweather.wmo.int/v2/cap-alerts/cn-cma-xx/rss.xml`.
4. `ndma_sachet` — `https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml`.
5. `malaysia_met` — `https://api.data.gov.my/weather/warning` (JSON; max 4/min).
6. `gdacs` — `https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH`.

**Stretch (P1):** Thailand TMD, Indonesia BMKG, Belize NMS.

**Optional/verify (P2):** Colombia IDEAM, Vietnam NCHMF (both fixture-covered until reachability is verified, D-18).

**Fixtures:** Peru, Bolivia, Guatemala, Honduras, Vietnam, and any P2 feed. Fixtures are labelled `SYNTHETIC OFFICIAL-GRADE` and never presented as live.

### 5.3 Normalization

Normalized warning fields:

| Field | Source / rule |
|---|---|
| `provider` | Adapter ID. |
| `source_record_id` | CAP `identifier`, feed GUID, or provider ID. |
| `alert_type` | CAP `event` or mapped type. |
| `severity` | CAP `severity` (`Minor`, `Moderate`, `Severe`, `Extreme`, `Unknown`). |
| `urgency` | CAP `urgency`. |
| `certainty` | CAP `certainty`. |
| `headline` | CAP `headline`/title. |
| `description` | CAP `description`/summary. |
| `area_geojson` | CAP polygon/area, or a provider `Point` location, if present; else `null`. |
| `valid_from` / `valid_to` | CAP `onset`/`effective` and `expires`. |
| `status` | `ACTIVE`, `UPDATED`, `CANCELLED`, `EXPIRED`. |
| `cap_url` | Link to original CAP. |
| `language` | Original language; no machine translation in P1. |

Rules:

- Missing geometry is kept as `null` and marked `PARTIAL`; do not drop the warning.
- A provider `Point` is a valid stored geometry (a location, never an area): it is not `PARTIAL`, is never buffered, and is rendered as a marker. A `Point` is assigned to at most one region at ingestion by point-in-polygon; unassigned points stay `region_id = NULL` and are shown as global overlay context, never as this region's warning (D-55).
- Missing `expires` is `UNKNOWN`; persist `valid_to = NULL` rather than inventing an expiry, and never assume it is active forever (C-09, ADR-0011).
- Preserve original IDs; updates use the same `provider + source_record_id`.
- China: aggregate county-level warnings by `capurl`/`areadesc`; cap the map rendering to a manageable set.
- No warning is relabelled as an internal alert, and no internal alert is relabelled as official.

### 5.4 Feed health

Each feed has a health state:

| State | Meaning |
|---|---|
| `OK` | Last fetch succeeded; data within expected cadence. |
| `STALE` | Last successful data older than 2× cadence (e.g. IMD stale since 2026-09-27). |
| `PARTIAL` | Some records/areas failed or geometry missing. |
| `FAILED` | Fetch/parse failed; last-good retained. |
| `UNKNOWN` | No reliable feed for this region/provider. |

`UNKNOWN` is displayed as “official warning coverage: none/unverified”, not “no warnings”.

### 5.5 Polling

- National feeds: every 15 min, staggered; respect 4/min for Malaysia.
- GDACS: every 15 min, paginated ≤100.
- ETag/Last-Modified where available; conditional GET.
- `User-Agent`: `TimberIntelligenceDemo/0.1 (student project; contact=<owner>)`.
- Timeout 15 s; max 3 attempts; circuit breaker per feed.
- No browser calls; no scraping of HTML-only providers.

### 5.6 Event-type classification map

The impact lens (`D-61`, `BR-11`) needs a hazard class and an impact tier for an official warning, which carries no rule threshold. The map below is the **only** classification source for official warnings. It is applied to the normalized `alert_type` (CAP `event` or the adapter's mapped title), casefolded and accent-stripped.

Match order is fixed — first hit wins — so the result is deterministic:

| # | Keyword (any language form) | `hazard_class` | `impact_tier` |
|---|---|---|---|
| 1 | `cyclone`, `hurricane`, `typhoon`, `ciclone`, `tifon` | `STORM` | `IMPACTFUL` |
| 2 | `thunderstorm`, `tempestade`, `tempestad`, `ribut petir`, `storm` (not `sand`/`dust`) | `STORM` | `IMPACTFUL` |
| 3 | `gale`, `strong wind`, `vendaval`, `vento forte`, `viento fuerte`, `angin kencang` | `WIND` | `IMPACTFUL` |
| 4 | `flood`, `enchente`, `inundacion`, `banjir`, `flash flood` | `FLOOD` | `IMPACTFUL` |
| 5 | `intense rain`, `heavy rain`, `chuvas intensas`, `lluvias fuertes`, `hujan lebat` | `PRECIP` | `IMPACTFUL` |
| 6 | `wildfire`, `forest fire`, `incendio` | `OTHER` | `IMPACTFUL` |
| 7 | `rain`, `lluvia`, `chuva`, `hujan`, `drizzle` | `PRECIP` | `ADVISORY` |
| 8 | `wind`, `vento`, `viento`, `angin` | `WIND` | `ADVISORY` |
| 9 | any other event type | `UNKNOWN` | `ADVISORY` |

Rules:

- The map is data, not code: it lives in `src/fixtures/warnings/event_type_map.json`, is loaded by the warnings adapter layer, and a change is a new versioned fixture, not an inline edit.
- Rows 1–6 are the only paths to `IMPACTFUL` for an official warning. A label matching nothing (row 9) is `UNKNOWN`/`ADVISORY`: it stays visible in the hidden count and can be revealed with “show all”, and it is never promoted to `IMPACTFUL` on a guess.
- GDACS/disaster-overlay events are always context only (`D-56`): their `impact_tier` is `ADVISORY` regardless of the keyword, and they never trigger correlation or priority.
- `FIRE` is a seeded reference dimension for wildfire context, not a threshold hazard class: no internal rule emits `FIRE`, and an official wildfire maps to `OTHER` under row 6. Candidate susceptibility for such an alert is therefore `UNKNOWN` (with a reason), never a fabricated match.
- The map classifies presentation only. It never sets severity, urgency, certainty, priority, compliance or case state.
- Adding a language or provider event type means adding a keyword row and a fixture case, not editing the resolver's control flow.

## 6. Map and basemap

- **MapLibre GL JS** with **OpenFreeMap Liberty** style: `https://tiles.openfreemap.org/styles/liberty`.
- No key; attribution required: “OpenFreeMap © OpenMapTiles Data from OpenStreetMap”.
- Offline/download limits: ≤3,000 tiles, ≤50 MB, ≤4 parallel.
- OWM raster overlay is optional; if unavailable, the map remains usable.
- Warning polygons only where the provider supplies geometry; a provider point is drawn as a marker at its exact coordinates (never a buffered area); otherwise a region-level marker labelled `AREA UNKNOWN`.
- Global overlay events that are unassigned to any operational region are shown as a count plus a labelled marker, never counted as this region's warnings and never an all-clear.
- No fake radar, no interpolated field presented as observed.

## 7. Species and regulatory data

- **WCVP v16** (CC BY 3.0) for taxonomy and broad distribution; derive a small seed CSV with attribution.
- **POWO** citation for names; do not scrape POWO.
- **Species+** free token for CITES references; non-commercial, no redistribution. Display per species at runtime or cache privately; do not publish a bulk CITES dataset.
- **GBIF** optional, curated aggregation only; no exact protected-specimen coordinates.
- All references are informational, dated and marked “verify”; not legal advice.

## 8. Adapter interfaces

```python
class ForecastProvider(Protocol):
    async def fetch(self, points: list[Point], horizon_hours: int) -> ForecastBatch: ...

class WarningProvider(Protocol):
    async def fetch(self, region: Region) -> WarningBatch: ...

class MapTileProvider(Protocol):
    async def get_tile(self, layer: str, z: int, x: int, y: int) -> bytes: ...

class SpeciesProvider(Protocol):
    async def lookup(self, scientific_name: str) -> SpeciesReference: ...
```

`ForecastBatch`/`WarningBatch` include `records`, `partial`, `errors`, `fetched_at`, `source`. Adapters are registered in config and can be replaced by fixtures.

## 9. Refresh schedule

| Job | Default | Notes |
|---|---|---|
| Forecast ingestion | 60 min | Configurable, min 15; batch by region. |
| National warnings | 15 min | Staggered; Malaysia ≤4/min. |
| GDACS | 15 min | Paginated. |
| OWM tile cache | 3 h | Serve cached; refresh lazily. |
| OWM current/map badge | 10 min | Only if used; server-side cache. |
| Species/regulatory | seed/manual | Curated, dated. |

All jobs: idempotent, single-flight via DB advisory lock, bounded retries, timeout, last-good retention, ingestion run record, health update, audit.

## 10. Failure modes

| Failure | Behaviour |
|---|---|
| Provider timeout | Retry bounded; keep last-good; mark `STALE`; surface health. |
| Partial batch | Commit successes; mark `PARTIAL`; list failed points. |
| Invalid payload | Reject record, record error; do not insert partial garbage. |
| Rate limit | Back off; respect guidance; skip cycle; keep cache. |
| Provider retired/changed | Disable adapter pending review; show `FAILED`; use fixture/replay if available. |
| No feed for region | `UNKNOWN`; do not infer no hazard. |
| Map tiles unavailable | Hide overlay; basemap remains; status note. |

## 11. Attribution and terms

- Weather: “Weather data by Open-Meteo.com (CC BY 4.0)”.
- OWM: “Weather data © OpenWeather” with link.
- Map: OpenFreeMap/OpenMapTiles/OpenStreetMap.
- Warnings: issuing authority (INMET, SMN/CONAGUA, CMA/WMO, NDMA/IMD, MET Malaysia, GDACS).
- Species: POWO/WCVP and Species+ citations with access date.
- No provider logo or attribution may be removed.

## 12. Security

- Provider base URLs are allow-listed; no user-supplied URL is fetched.
- API keys only in server environment; never returned or logged.
- Response size limits; JSON/XML parser hardening (no external entities).
- HTML-only providers are not scraped; use official feeds.
- No AI provider receives raw provider payloads or documents.

## 13. Open decisions

- Warning adapter set: **resolved by D-18 (owner, 2026-12-06)** — the six P0 adapters (INMET, SMN, CMA/WMO, NDMA SACHET, Malaysia MET, GDACS), with labelled fixtures for gaps, including Colombia until its feed is verified.
- India: NDMA SACHET vs IMD API key.
- Whether Colombia IDEAM and Vietnam NCHMF are reachable from the deployment network (both are fixture-covered until verified, D-18).
- Whether to add Thailand/Indonesia/Belize in the MVP or stretch.
- OWM map layers to enable by default (precipitation + wind recommended).
- Exact `User-Agent` contact string.
