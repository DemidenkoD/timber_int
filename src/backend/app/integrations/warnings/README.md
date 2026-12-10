# Warning adapters (T1-08a)

**Status:** Phase 1 implementation. Deterministic, no AI, no database, no
FastAPI imports and no live provider call in tests. DB upsert/dedup, ingestion
runs, scheduler locking, last-good snapshots and `STALE` age calculation are
deferred to **T1-08b**.

## Modules

| Module | Responsibility |
|---|---|
| `types.py` | Canonical `WarningRecord`, `WarningBatch`, `FeedHealth`, `AlertStatus`, `WarningCategory`, `WarningProvider` protocol |
| `cap.py` | Hardened CAP 1.1/1.2, Atom and RSS parser; polygon/circle geometry; per-item error isolation |
| `http.py` | Allow-listed async HTTP, 15 s timeout, bounded retry, conditional GET, size cap, SSRF guard |
| `base.py` | Shared adapter base, conditional-GET state, batch/health helpers, dedupe |
| `ratelimit.py` | Injectable sliding-window limiter (Malaysia 4/min) |
| `inmet.py` | Brazil INMET GeoJSON `avisos/ativos` |
| `smn_mx.py` | Mexico SMN/CONAGUA Atom feed -> linked CAP documents |
| `cma_wmo.py` | China CMA CAP RSS via WMO SWIC; aggregate by capurl/areadesc |
| `ndma_sachet.py` | India NDMA SACHET CAP index (HTML index or RSS variant) |
| `malaysia_met.py` | Malaysia MET `data.gov.my` JSON, 4 req/min |
| `gdacs.py` | GDACS GeoJSON disaster overlay, <=100 per page |
| `coverage.py` | Region -> provider mapping and explicit `UNKNOWN`/`STALE` gaps |
| `registry.py` | Six P0 adapters, regions, attribution and factory lookup |

Domain code imports from `app.integrations.warnings` only; it never parses
provider XML/JSON.

## Provider contracts

| Adapter | Endpoint | Cache / cadence | Region |
|---|---|---|---|
| `inmet` | `https://apiprevmet3.inmet.gov.br/avisos/ativos` | 15 min | `SAM-AMZ` |
| `smn_mx` | `https://smn.conagua.gob.mx/tools/PHP/feedsmn/cap.php` + CAP links | 15 min (<=20 CAP docs/cycle) | `LAT-GULF` |
| `cma_wmo` | `https://severeweather.wmo.int/v2/cap-alerts/cn-cma-xx/rss.xml` | 15 min; <=100 records | `CHN-YUN` |
| `ndma_sachet` | `https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml` | 15 min; <=100 index items | `IND-WGH` |
| `malaysia_met` | `https://api.data.gov.my/weather/warning/` | 15 min; **4 req/min** | `SEA-ISL` |
| `gdacs` | `https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH` | 15 min; **<=100/page** | overlay |

The trailing slash on the Malaysia URL avoids the provider's `301`; redirects
are not followed. `GDACS` is registered as an overlay for all five regions and
is **never** counted as national coverage.

## Common HTTP contract (`http.py`)

- Server-side only; base URLs and path prefixes are allow-listed. No
  user-supplied URL is fetched. Non-HTTPS, credentials, custom ports,
  fragments, dot segments, look-alike hosts and unlisted paths are rejected
  before the request (SSRF guard).
- `User-Agent: TimberIntelligenceDemo/0.1 (student project; contact=<owner>)`
  (`DEFAULT_USER_AGENT`; override from configuration).
- Timeout **15 s**. At most **3 attempts**. Retries only timeout, transport
  error, `429` and `5xx`; other `4xx`, `3xx` and malformed payloads are not
  retried.
- Conditional GET: `ETag`/`Last-Modified` are stored per adapter instance and
  sent on the next fetch of the primary feed. `304` returns an empty batch with
  `not_modified=true` and `health=OK`; T1-08b reuses last-good rows.
- Response body is capped (default 2 MB) using streamed reads.
- XML hardening: reject `DOCTYPE`/`ENTITY`, cap bytes, cap nesting depth and
  cap item count before `xml.etree.ElementTree` parses. Python 3.12 does not
  expand external entities; the extra checks close entity-expansion and
  large-token gaps without a third-party XML library.

## Normalization rules

- `WarningRecord` keeps provider, original `source_record_id`, type, CAP
  severity/urgency/certainty, headline/description, geometry, validity,
  status, CAP link, original language, `fetched_at`, `mode`, optional
  `raw_json`, attribution and `category`.
- **Missing geometry -> `area_geojson = null` + `PARTIAL`; the record is kept.**
- **Missing `expires` -> `valid_to = null` (UNKNOWN expiry); never active
  forever.**
- Original IDs are preserved. Updates reuse `provider + source_record_id`
  (`WarningRecord.dedup_key`); adapters never delete prior history.
- `AlertStatus` is `ACTIVE`, `UPDATED`, `CANCELLED` or `EXPIRED`. `EXPIRED` is
  set when the provider expiry is at/before `fetched_at`.
- CAP `polygon` is converted to GeoJSON `Polygon`/`MultiPolygon`; CAP `circle`
  becomes a 32-point geodesic approximation. Invalid geometry is reported and
  nulled without dropping the warning.
- No machine translation: CMA Chinese text is preserved (`zh-CN`), Malaysia
  Malay text is preserved (`ms-MY`), SMN Spanish (`es-MX`), INMET Portuguese
  (`pt-BR`), SACHET English (`en-IN`), GDACS English (`en`).

## Health semantics (`FeedHealth`)

| State | Meaning in this adapter set |
|---|---|
| `OK` | Fetch succeeded and no record is missing geometry/expiry detail |
| `STALE` | Computed by T1-08b from last-good age; used now for the retired IMD CAP feed gap |
| `PARTIAL` | Some records or geometry failed, or a record has no geometry (e.g. CMA/SACHET RSS, Malaysia) |
| `FAILED` | Fetch/parse failed and no records survived |
| `UNKNOWN` | No reliable feed for the region/provider; never "no hazard" |

`WarningBatch.health` is explicit. A successful national feed that returns zero
records is `OK` (the feed reports no current warnings); an unrecognised payload
is `FAILED`, not an empty `OK` batch.

## Coverage (`coverage.py`)

| Region | National providers | Explicit gaps |
|---|---|---|
| `SAM-AMZ` | `inmet` | Peru, Bolivia (`UNKNOWN`); Colombia unverified (`UNKNOWN`) |
| `LAT-GULF` | `smn_mx` | Guatemala (`UNKNOWN`) |
| `IND-WGH` | `ndma_sachet` | IMD CAP (`STALE`, last build 2026-09-27) |
| `CHN-YUN` | `cma_wmo` | none |
| `SEA-ISL` | `malaysia_met` + GDACS overlay | Vietnam (`UNKNOWN`); TMD/BMKG stretch |

`CoverageGap.banner` states **"Absence of feed data does not mean absence of
hazard."** `gap_batch()` produces an empty `UNKNOWN`/`STALE` batch so a gap can
never render as an all-clear.

## Limits and attribution

- National feeds every 15 min, staggered by T1-08b. Malaysia **<=4 req/min**
  enforced by `SlidingWindowRateLimiter` (injectable clock/sleep; no real waits
  in tests).
- GDACS page size **<=100**; paging stops when a page contains no new event IDs
  (the public API currently ignores `page`, so dedupe is the safety net).
- CMA high volume: aggregate by `(cap_url, area_description)` and cap the output
  at 100 records (`record_cap` error, `PARTIAL`).
- Attribution: INMET; SMN/CONAGUA (CC BY 4.0); CMA via WMO SWIC; NDMA SACHET;
  MET Malaysia / `data.gov.my` (CC BY 4.0); GDACS (disaster overlay).
  `WarningBatch.attribution` and `WarningRecord.provider_attribution` carry the
  string; `cap_url` links to the original CAP/report where available.

## Fixtures

`src/fixtures/warnings/` contains small synthetic payloads for every adapter plus a
malformed/partial feed and a coverage-gap marker. Each JSON file has a
`_fixture` block (`source`, `mode`, `fetched_at`, `valid_from`, `valid_to`,
`synthetic: true`, label, notes, attribution) and a provider-shaped `payload`
or `gaps` list. Labels are `SYNTHETIC OFFICIAL-GRADE`, `SYNTHETIC
DISASTER-OVERLAY`, `SYNTHETIC` or `SYNTHETIC GAP MARKER` as appropriate. See
`src/fixtures/warnings/README.md`.

## Tests

From the repository root:

```bash
uv run --no-project --with pytest --with httpx python -m pytest tests/integration -q
ruff check backend/app/integrations/warnings tests/integration
```

No live network, database, provider key or AI call. `httpx.MockTransport` serves
every request; clocks and sleeps are injected.

## Deferred to T1-08b

- DB `WeatherAlert`/`IngestionRun` upsert, dedup and history.
- `STALE` age calculation and last-good retention.
- Scheduler cadence/stagger and single-flight/advisory lock.
- Conditional-GET state persistence across processes (the adapter keeps only
  in-memory ETag/Last-Modified).
- Manual refresh authorization/audit and circuit-breaker state.
- Optional full CAP-document fetch for NDMA SACHET index entries and SMN
  entries beyond the per-cycle cap.

## Spec ambiguities / implementation notes

- INMET publishes `inicio`/`fim` as Brazil local wall-clock time without an
  offset; the adapter assumes `UTC-03:00` (Brazil has no DST since 2019). The
  `data_inicio`/`hora_inicio` fields are used only as a fallback.
- The public SACHET `rss_india.xml` currently returns an HTML CAP index, not
  RSS. The adapter accepts both and maps index entries to warnings with
  `area_geojson=null` and `severity=null` (`PARTIAL`, `cap_detail_unavailable`).
- SMN's Atom entries do not carry CAP fields inline; the adapter follows the
  linked CAP document (bounded) and falls back to the entry if that fetch fails.
- Malaysia's feed supplies no warning ID, so `source_record_id` is a
  deterministic SHA-256 prefix over issued/heading/validity.
- GDACS `page` is currently ignored by the upstream API; dedupe by
  `eventid/episodeid` prevents duplicate pages.
