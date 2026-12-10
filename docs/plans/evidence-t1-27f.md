# T1-27f — GDACS point repair, live run evidence

**Date:** 2026-12-06 · **Mode:** LIVE · **Owner decision:** ADR-0018 §5
(repair by refetch, append-only version).

## Why

The 76 ingested GDACS rows were stored with `area_geojson` JSON `null` and
`region_id = NULL` because the adapter dropped `Point` geometry (fixed in
`baseline`). The only honest repair is the next provider refetch through the
normal ingestion path: it appends a warning version per repaired row and never
rewrites history.

## Before (running stack on the pre-fix images, 2026-12-06)

| Metric | Value |
|---|---|
| GDACS rows | 76 |
| Rows with `area_geojson->>'type' = 'Point'` | 0 |
| Rows with a `region_id` | 0 |
| `warning_versions` rows for GDACS | 76 |
| Region vertices (CHN-YUN / IND-WGH / LAT-GULF / SAM-AMZ / SEA-ISL) | 15 / 11 / 8 / 8 / 13 |

## Change applied

1. `./app.sh start` rebuilt api/worker/web from the committed tree and reported
   `stack healthy`.
2. `./app.sh seed load` — idempotent: updated the five region geometries in
   place (same ids/codes, widened by the measured ADR-0018 §7 offset) and
   loaded 7 rule-threshold rows. `seed load complete … regions=5
   monitoring_points=30 … demand=11`.
3. One scheduled-equivalent warnings ingestion in the worker container
   (`run_warning_ingestion_job(mode="LIVE")`): GDACS fetched 76 records,
   `PARTIAL` for one provider `invalid_validity` (a GDACS `todate` equal to
   `fromdate`), 76 upserted, then the post-ingest pipeline ran.

## After

| Metric | Value |
|---|---|
| GDACS rows | 76 |
| Rows with a `Point` geometry | **76** |
| Rows with a `region_id` | **17** |
| `warning_versions` rows for GDACS | **152** (one appended per repaired row) |
| Assigned by region | CHN-YUN 2, IND-WGH 6, LAT-GULF 1, SAM-AMZ 4, SEA-ISL 4 |
| Region vertices | 19 / 16 / 11 / 12 / 26 |

The 17/59 split matches the ADR-0018 §7.2 measurement and the QA fixture
(`src/fixtures/warnings/gdacs_live_points_2026-12-06.json`). The other 59 events
are genuinely out of theatre (Europe, Africa, Pacific) and remain explicitly
unassigned; they appear only through the global overlay count.

## Second run (idempotency)

A second identical ingestion changed nothing: `warning_versions` stayed **152**
and the point count stayed **76**. The GDACS result was `created=0, updated=0,
unchanged` with the same `PARTIAL` provider code, proving the repair path
appends once and does not duplicate.

## Raw output

`/tmp/opencode/evidence-t127f/before.txt` and `after-ingest.txt` hold the exact
`psql` output. This file is the durable summary; the raw files are disposable.

## Context-only and quick-open, verified live

The same pipeline run created **0** cases for the regions with assigned GDACS
events (`cases_created=()` for LA
T-GULF and every other region), even though LAT-GULF has an
`ACTIVE` demand and one assigned overlay event — the D-56 exclusion holds on the
live stack, not only in tests.

From the running API (`admin` operator, LIVE), `POST /api/v1/cases` with the
assigned event's `alert_id` returned `201` for a case in LAT-GULF, with
`priority_score = 0.0`, `score_state = UNKNOWN` and one linked alert
`('gdacs', 'OFFICIAL_CONTEXT', <warning region id>)`. The warning's own
`region_id` was unchanged; the case's detail exposed it through
`linked_alerts[]`. No priority, eligibility, compliance or owner was set by the
action.
