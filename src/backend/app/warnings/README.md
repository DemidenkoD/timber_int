# Warning persistence and feed health (T1-08)

**Status:** Phase 1 implementation. No AI, no network in tests, no scheduler.
Adapters in `app/integrations/warnings/` fetch and normalize provider payloads;
this package owns the database side and never parses a provider format
(`specs/07` §1, §8).

## Public API

| Function | Purpose |
|---|---|
| `ingest_warning_batch(session, batch, region_code=None, mode=None, now=None)` | Idempotent, mode-scoped upsert of one normalized `WarningBatch`; creates one `ingestion_runs` row and one `warning_versions` row per material change. |
| `ingest_warning_feed` / `ingest_warning_feed_async` | Fetch one adapter for a region, then persist it. The worker owns cadence, stagger and single-flight (T1-06). |
| `sweep_expired_warnings(session, mode=..., now=..., limit=200)` | Bounded, idempotent `EXPIRED` materialization for the worker. |
| `get_official_alert`, `list_current_alerts`, `list_alert_versions`, `latest_alert_version` | Mode-scoped read helpers. |
| `alerts_for_region`, `region_by_id` | Geometry-intersection lookup of the open warnings that touch a region (latest version only). |
| `read_warning_health` | Per-provider `OK`/`STALE`/`PARTIAL`/`FAILED`/`UNKNOWN` with last success, age, error summary and coverage gaps. |

## Persistence rules

- **Dedup key:** `mode + provider + source_record_id` (`specs/03` §7). A
  re-fetch updates provenance (`fetched_at`, `ingestion_run_id`, `raw_json`)
  but writes no row and no version when every material field is identical
  (AC-03).
- **Material change:** `severity`, `urgency`, `certainty`, `headline`,
  `description`, `area_geojson`, `valid_from`, `valid_to`, or an effective
  status transition (ADR-0011 §2). Every version writes exactly one `SYSTEM`
  `audit_logs` row (`warning.ingested` / `warning.updated` /
  `warning.cancelled` / `warning.expired`).
- **Statuses:** `ACTIVE`, `UPDATED`, `CANCELLED`, `EXPIRED`. Provider
  cancellation/expiry wins; a provider revision sets `UPDATED`; an identical
  payload after cancellation does not silently resurrect the row.
- **Unknown expiry:** `valid_to IS NULL` is persisted and displayed as
  `UNKNOWN`; expiry is never invented (C-09, ADR-0011 §7).
- **Geometry:** provider geometry is validated before storage. Missing or
  invalid geometry becomes `null` and the warning is kept as `PARTIAL`, never
  dropped (`specs/03` §11).
- **Provenance:** provider, source record ID, fetched-at, valid-from/to,
  ingestion run and mode are stored on the current row and each version
  (C-08).
- **Mode isolation:** every query filters `mode`; LIVE and REPLAY never
  cross-read or cross-write (C-04).
- **No deletes:** history is append-only and the `warning_versions` FK is
  `RESTRICT`, so a warning with history cannot be deleted silently. Linked
  cases are owned by T1-13/T1-15 and are never touched here.

## Feed health

`UNKNOWN` means **no verified coverage** for that provider/region, never "no
warnings". The rendered wording includes
"Absence of feed data does not mean absence of hazard." `STALE` is computed
from the last data-bearing run against `2 x cadence` (default cadence 15 min,
`specs/07` §5.4-§5.5).

## Tests

`tests/integration/warnings_persistence/` — deterministic synthetic fixtures in
`src/fixtures/warnings/persistence/`, no network. Run with a PostGIS
`DATABASE_URL`:

```bash
cd src/backend && DATABASE_URL=... python -m pytest ../../tests/integration/warnings_persistence -q
```

Without `DATABASE_URL` the DB-backed tests skip cleanly.
