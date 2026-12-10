---
name: Warning Feed Adapters
description: Implement official warning adapters for Brazil, Mexico, China, India and Malaysia — normalization, coverage gaps, health states and fixtures.
---

# Warning Feed Adapters

Use this skill for T1-08 and any warning-source change.

## MVP adapters (zero key)

| Region | Provider | Endpoint | Format | Notes |
|---|---|---|---|---|
| SAM-AMZ | Brazil INMET | `https://apiprevmet3.inmet.gov.br/avisos/ativos` | GeoJSON | Best geometry; also `/avisos/rss` for CAP semantics. |
| LAT-GULF | Mexico SMN | `https://smn.conagua.gob.mx/tools/PHP/feedsmn/cap.php` | Atom → CAP | Polygons; CC BY 4.0. |
| CHN-YUN | China CMA (WMO mirror) | `https://severeweather.wmo.int/v2/cap-alerts/cn-cma-xx/rss.xml` | CAP RSS | Chinese only; high volume; aggregate. |
| IND-WGH | India NDMA SACHET | `https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml` | CAP index | Zero-key; disaster-wide. IMD API optional. |
| SEA-ISL | Malaysia MET | `https://api.data.gov.my/weather/warning` | JSON | ≤4 req/min; CC BY 4.0. |
| Global | GDACS | `https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH` | GeoJSON | Disaster overlay, not official met warning. |

Stretch: Thailand TMD, Indonesia BMKG, Belize NMS.

Fixtures / `UNKNOWN`: Peru, Bolivia, Guatemala, Vietnam (and Colombia until reachable).

## Normalization

Keep: provider, `source_record_id`, `alert_type`, severity, urgency, certainty, headline, description, `area_geojson`, `valid_from`, `valid_to`, status (`ACTIVE`/`UPDATED`/`CANCELLED`/`EXPIRED`), `cap_url`, language, fetched-at, ingestion run, mode.

Rules:

- Missing geometry → `null` + `PARTIAL`; never drop.
- Missing `expires` → `UNKNOWN`; do not assume active forever.
- Dedup on `provider + source_record_id`; updates preserve history.
- No relabelling: internal alerts stay internal; official warnings stay official.
- China: aggregate county-level warnings; cap map rendering.
- GDACS is labelled “disaster alert”, not “official meteorological warning”.

## Health states

`OK` / `STALE` / `PARTIAL` / `FAILED` / `UNKNOWN` per feed. Show the state and coverage per region. `UNKNOWN` means “coverage unavailable”, never “no hazard”.

## Polling

- 15 min default, staggered.
- Malaysia ≤4/min; conditional GET where possible.
- `User-Agent: TimberIntelligenceDemo/0.1 (student project; contact=<owner>)`.
- Timeout 15 s; max 3 attempts; circuit breaker per feed.
- No scraping of HTML-only providers.

## Attribution

Issuing authority: INMET, SMN/CONAGUA, CMA/WMO, NDMA/IMD, MET Malaysia, GDACS. Show `cap_url` where available.

## Testing

- One fixture per adapter with a warning, a cancellation, and a missing-geometry case.
- Test dedup/update/expire.
- Test health transitions.
- Test `UNKNOWN` rendering for gap regions.
- No live calls in CI.
