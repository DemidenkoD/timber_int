# ADR-0018 — GDACS Point Events: Assignment, Correlation, Quick-Open and Region Widening

**Status:** accepted (owner, 2026-12-06). Owner answered §2-§7: overlay events are
**context only** (§6), the operational regions are **widened** (§7, now sized
from a measured PostGIS run), and the 76 existing rows are repaired **by
refetch** (§5). Two decisions were not covered and stay open: overlay
stale-notification suppression (OD-4, §11) and the `overlay.events` cap
(OD-5, §11).

**Basis:** `specs/00` C-04, C-06, C-08, C-09, C-16, C-18; `specs/03` §2.3, §5,
§6, §7, §11; `specs/04` P1-02, P1-03, P1-05, P1-10, P1-11, P1-13; `specs/07`
§5.1, §5.3, §5.4, §6, §8; ADR-0002, ADR-0004, ADR-0007, ADR-0011, ADR-0013,
ADR-0014, ADR-0017 §4. Code read at HEAD `baseline` (dirty files noted inline).

**Scope:** no table, endpoint, service, dependency or infrastructure is added.
The decisions change one adapter mapping, one validator, one derived field, one
correlation filter, one existing manual-case path, one seed geometry and three
read models. No Alembic revision.

**Numbering:** proposes `specs/12` entries **D-55** (assignment / storage /
coverage / repair), **D-56** (overlay = context, manual quick-open) and **D-57**
(widened operational regions). Numbers to be confirmed by the orchestrator; D-54
is the highest recorded.

---

## 1. Context

### 1.1 The defect

GDACS is the only warning provider whose live payload is point-shaped. In the
T1-18b live run every sampled feature carried
`geometry = {"type":"Point","coordinates":[lon,lat]}` and a degenerate
`bbox = [lon,lat,lon,lat]`
(`/tmp/opencode/evidence-t118b/gdacs-sample.txt`; 26 `ACTIVE` + 50 `EXPIRED`
GDACS rows, `SUMMARY.md:72`). Three behaviours compound:

1. **Adapter drops the point.** `_feature_geometry`
   (`src/backend/app/integrations/warnings/gdacs.py:72-80`) returns the provider
   geometry only for `Polygon`/`MultiPolygon`; a `Point` falls through to
   `_bbox_polygon` (`gdacs.py:49-69`), which rejects the degenerate bbox
   (`min_lon == max_lon` → `None`, `gdacs.py:60-61`). `area_geojson` becomes
   `None` (`gdacs.py:164`).
2. **The validator would refuse it anyway.** `validate_area_geometry` accepts
   only `Polygon`/`MultiPolygon` and a polygon-only `GeometryCollection`
   (`src/backend/app/warnings/geometry.py:26-27, 55-60`); a `Point` is nulled
   with `unsupported_geometry` (`warnings/ingest.py:354, 694-702`).
3. **Overlay rows are stored without a region.** `_normalized_values` sets
   `region_id = None` for every overlay (`warnings/ingest.py:375-376`), and the
   worker fetches GDACS once globally with `persist_region_code=None`
   (`src/backend/app/worker/warnings_job.py:71-74, 155-162`).

Consequences: the region read matches by `region_id` **or** by
`ST_Intersects(area, region.geometry)` (`warnings/queries.py:276-286`), so a row
with neither matches nothing; `RegionWarning.partial` is
`area_geojson is None` (`warnings/types.py:91-93`), so every GDACS row is
`PARTIAL`; and the adapter reports the feed `PARTIAL` because any record without
geometry makes it partial (`integrations/warnings/base.py:226-238`). The
coverage table therefore shows `gdacs: PARTIAL, open_warnings = 76` in every
region while the region list and map show none of them: the exact C-09 failure
mode, "data exists, the screen cannot show it, the count implies otherwise".

Control measurement (owner, 2026-12-06, PostGIS against the 76 live GDACS points
and the **base** seeded polygons): 14 points already fall strictly inside a
region (`ST_Contains`). The storage defect, not the geometry, is therefore the
primary cause; widening (§7) contributes the remaining in-theatre events, not a
rescue of an empty result.

The map today has one point layer, `warnings-area-unknown`
(`src/frontend/src/map/sync.ts:89-100`), used only for the AREA UNKNOWN fallback.
After this ADR that layer keeps its meaning and a **new** `warnings-point`
sub-layer carries real provider point events (§9). The marker layer stops being
an unknown-area fallback and becomes a first-class rendering path.

### 1.2 What the read path already does correctly

Visibility is geometry-first: `alerts_for_region` intersects the stored area with
the region polygon via `ST_MakeValid` + `ST_Intersects` in SRID 4326
(`warnings/queries.py:188-219, 271-286`). A stored `Point` passes that predicate
for a point inside (or on) a region. The missing piece is **storage**, not the
region query.

### 1.3 Coordinate system (verified)

| Fact | Evidence |
|---|---|
| Region geometry is `Geometry("MULTIPOLYGON", srid=4326)`, `NOT NULL`, GiST-indexed | `models/reference.py:61-64, 44` |
| Seed geometry loaded as `WKTElement(..., srid=4326)` | `seed/loader.py:156` |
| Admin-written geometry is `ST_SetSRID(ST_GeomFromGeoJSON(...), 4326)` | `regions/service.py:99-100` |
| Stored warning geometry read as `ST_SetSRID(ST_GeomFromGeoJSON(...), 4326)` | `warnings/queries.py:211-213` |
| GeoJSON is WGS 84 by definition in this repo | `regions/geometry.py:3-5` |
| Five seeded regions, all `REGION` level and `active` | `src/fixtures/seed/regions.json` |

Both sides are degrees in SRID 4326. No `geography` cast and no
`ST_Distance`/`<->` KNN operator is used, so no metres/degrees error and no
"nearest" semantics can appear.

### 1.4 Semantics that must not move

`specs/07` §5.1: GDACS is a disaster-alert overlay, "not an official
meteorological warning… does not fill national coverage gaps". Coverage
classification is registry-derived, not `region_id`-derived
(`warnings/queries.py:226-235`, `coverage.py:14-15, 57`), so assigning a region
cannot make an overlay national.

### 1.5 What the owner changed in this revision

1. Assignment exists for rendering and attribution, **not** for case generation.
2. A human may open a case from an overlay event by an explicit quick action.
3. Seeded operational polygons are widened by a measured outward offset (§7):
   +3 in-theatre assignments, 59 of the 76 live events stay explicitly
   unassigned because they are genuinely out-of-theatre.
4. The 76 existing rows are repaired by the next refetch (no data edit).

---

## 2. Decision 1 — Assignment rule

**A stored `Point` is assigned to a region by point-in-polygon against that
region's operational geometry in the same mode. Exactly one containing region →
that region. Zero or more than one → `region_id` stays `NULL` and the event is
*explicitly unassigned*. The system never assigns by proximity, nearest
centroid, bounding box, or first match. Assignment is attribution for display and
context; it is not a case trigger (§6).**

### 2.1 The rule

Given a point `(lon, lat)` parsed from a provider `Point` geometry, in `mode M`:

1. Candidates: `regions.mode = M`, `active = true`, `level = 'REGION'`,
   `ST_IsValid(geometry) = true`. The stored geometry is used as-is — no buffer,
   hull or simplification.
2. Contains iff
   `ST_Intersects(region.geometry, ST_SetSRID(ST_MakePoint(lon, lat), 4326))`.
3. Exactly one candidate → `region_id = that region`.
4. Zero candidates → unassigned, outcome `OUTSIDE_OPERATIONAL_REGIONS`.
5. Two or more → unassigned, outcome `AMBIGUOUS_OVERLAP`, candidate `code`s
   logged ordered by `code`.
6. A candidate with `ST_SRID(geometry) <> 4326` or `ST_IsValid = false` is
   skipped and the run records `REGION_GEOMETRY_INVALID` for its `code`. The
   point is never "repaired" into a region.

**Hierarchy.** `Region` supports `REGION`, `SUBREGION`, `TERRITORY`
(`models/enums.py:20-25`) but all seeded rows are `REGION` and the five
operational codes are top-level. Candidates are `REGION`-only: testing every
level would make a point inside a child and its parent ambiguous by
construction. When subregions become operational a separate ADR chooses the most
specific containing region.

### 2.2 Boundary behaviour

`ST_Intersects` is true when two geometries share any point, including a point on
a polygon boundary (PostGIS DE-9IM; `ST_Touches` documents point-on-boundary as
a true case — checked via context7 this session). Therefore:

- a point on the exterior boundary of **one** region is assigned to it (the
  operational approximation is treated as closed);
- a point on a shared edge/vertex of **two** regions is `AMBIGUOUS_OVERLAP` —
  unassigned, yet still visible in both region lists because the read query is
  also `ST_Intersects` (`warnings/queries.py:283`).

The read model shows "this event touches your region"; the assignment records
"this event belongs to exactly one region". A boundary point belongs to neither,
and saying so invents nothing.

### 2.3 Why overlap never picks a region

`specs/00` C-16 forbids invented operational data; the owner rejects "nearest
region" for the same reason. Overlap between operational polygons is not a
business fact here (the seeded five are disjoint, §7.4) so an overlap is a
**configuration defect**. Picking the lowest code would hide the defect on an
arbitrary basis. Ambiguity is surfaced, not resolved; `regions.code` ordering
only stabilises the logged candidate list.

### 2.4 Scope: which records the rule applies to

- **Overlay records with `Point` geometry** (GDACS today): the rule decides
  `region_id` (`warnings/ingest.py:375-376` becomes conditional).
- **National providers**: unchanged. `region_id` remains the region the adapter
  was asked to fetch (`specs/07` §8), because a national CAP area may cross the
  operational polygon and must not be re-attributed by geometry.
- **Overlay records with area geometry**: unchanged (`region_id = NULL`), shown
  by intersection. A cyclone polygon spanning two regions is a legitimate
  multi-region area; area assignment is a different question, not opened here.

### 2.5 Where the rule lives

One function in the `warnings` domain module (for example
`app.warnings.assignment.assign_point_region(session, *, lon, lat, mode)`),
called from `warnings/ingest.py` inside the ingestion transaction, for overlay
records with point geometry. It must not live in:

- the adapters (`integrations/warnings/gdacs.py`) — adapters are
  provider-format-only and fixture-replaceable (`specs/07` §1, §8);
- a DB trigger or generated column — the decision must be testable and visible
  in the ingestion outcome;
- the read path — a read must not re-decide assignment.

Batch bound: at most `DEFAULT_MAX_PAGES × DEFAULT_PAGE_SIZE` = 1,000 records
(`gdacs.py:29-30`) against 5 indexed region rows — negligible on the 4 GB host
(C-18). Region rows are loaded and validated **once per ingestion run**; the
containment test runs per point against that fixed snapshot, so a midpoint
geometry edit cannot split a batch.

---

## 3. Decision 2 — Storage

### 3.1 `Point` is a valid stored `area_geojson`

`weather_alerts.area_geojson` stays `JSONB NULL` (`models/weather.py:210`) and a
validated GeoJSON `Point` may be stored. This is not a new field: `specs/03` §11
already says "a valid geometry or null". The code is stricter than the spec
(`warnings/geometry.py:26-27`); this ADR relaxes the code.

Implementation shape (design, not code):

1. `validate_area_geometry` accepts `Point` with exactly one `[lon, lat]` inside
   the WGS 84 range (`_position`, `warnings/geometry.py:133-147`, already range-
   checks).
2. `_feature_geometry` returns the provider `Point` as-is; the bbox fallback
   applies **only when the provider supplies no usable geometry**
   (`gdacs.py:72-80`). A `Point` with a non-degenerate bbox is not promoted to a
   bbox rectangle — the fixture `EQ-900003` (`[0.5,0.5]` with bbox `[0,0,1,1]`)
   is exactly that fabricated-area case. A bbox remains usable when it is the
   provider's only extent (provider-supplied envelope, not our invention).
3. No buffer, radius, circle-to-polygon or "accuracy polygon" is ever
   synthesised. A drawn circle would be fabricated area.

### 3.2 `geometry_type` in the read model

| `geometry_type` | Meaning | `partial` |
|---|---|---|
| `Polygon` / `MultiPolygon` / `GeometryCollection` | Provider area (existing) | `false` |
| `Point` | Provider-reported exact location; **not** an area | `false` |
| `null` | No usable geometry: area and location `UNKNOWN` | `true` |

`geometry_type` is the GeoJSON top-level `type` of the stored object, computed in
the `warnings` read helper. `RegionWarning.partial` keeps its definition
(`area_geojson is None`, `warnings/types.py:91-93`), which now reads "no geometry
at all". `region_id` is added to the warning read model so a client can separate
"assigned to this region" from "intersects this region"; it is the existing
nullable column (`models/weather.py:198-203`), merely absent from the response
today (`integrations/warnings/routes.py:87-114`).

### 3.3 Provenance is untouched

Assignment changes no `source`, `source_record_id`, `fetched_at`, `valid_from`,
`valid_to` or `ingestion_run_id` (C-08). The point comes from the payload; the
validity mapping (`gdacs.py:126-131`) and unknown-expiry rule are unchanged; the
assignment happens inside the same transaction and does not alter the fetch
instant. A corrected geometry is material (`MATERIAL_FIELDS`,
`warnings/types.py:33-42`) and writes a `WarningVersion`; `region_id` is derived
and does not (§5).

### 3.4 Migration impact

**None.** `region_id` exists (`models/weather.py:198-203`), `area_geojson` is
`JSONB`, `warning_versions.area_geojson` is `JSONB`
(`models/weather.py:302`). The `provenance_all_or_none` check forbids `point_id`
on official alerts (`models/weather.py:169-184`) — which is precisely why the
location lives in `area_geojson` and why **`point_id` must not be reused** (it is
an FK to `monitoring_points` and the check would reject the write).

Rejected: renaming `area_geojson` to `geometry_geojson`. Correct in spirit,
but it touches the DDL, the `WarningVersion` snapshot, the adapter contract and
every read model for a naming benefit; `geometry_type` carries the same
information at zero risk.

---

## 4. Decision 3 — Coverage semantics and the unassigned surface

### 4.1 `PARTIAL` before and after

| | Before | After |
|---|---|---|
| Adapter health | `PARTIAL` on every GDACS fetch (`base.py:234-237`) | only for a record with no usable geometry, or a failed page |
| Row flag | `partial = true` on all GDACS rows (`types.py:91-93`) | `false` for a point event; `true` only when geometry is `null` |
| Coverage meaning | "some records/areas missing" (`health.py:40-46`) with 76 rows | unchanged wording, now truthful |

### 4.2 Unassigned events stay visible (C-09)

The region warnings response gains an `overlay` block reporting the global
overlay population and returning the events this region page does not otherwise
show.

| Field | Definition |
|---|---|
| `provider` | Overlay provider id (`gdacs`; `coverage.py:15`). |
| `total` | Overlay rows in `mode` matching the request's `status` filter. |
| `assigned_this_region` | Of `total`, rows with `region_id = <this region>`. |
| `unassigned_placed` | Of `total`, rows with `region_id IS NULL` **and** geometry. |
| `unassigned_unplaced` | Of `total`, rows with `region_id IS NULL` and no geometry (counted, never drawn). |
| `events` | The `unassigned_placed` rows whose geometry does **not** intersect this region (hence absent from `warnings`), capped (OD-5), deterministic order. |
| `events_truncated` | `true` when the cap clipped `events`. |
| `note` | Fixed C-09 wording naming the unassigned count and "absence is not an all-clear". |

`events` filtering is what makes the count honest: an unassigned polygon that
does intersect the region already appears in `warnings` and must not be
double-counted as "not shown here".

### 4.3 Coverage table becomes region-scoped for overlays

Today `open_warnings` counts every open row for the provider regardless of region
(`health.py:184-193`). With GDACS at 76 rows, every region shows 76 — the count
that made the defect look like a rendering bug. For overlay providers
`open_warnings` becomes the number **assigned to this region**; the global total
lives in the `overlay` block. National providers keep the provider-wide count
(their rows are single-region by construction); an unscoped health read keeps the
provider-wide count too.

`coverage_state` is unchanged: overlays stay outside the national aggregate
(`routes.py:245-247`) and cannot make a region look covered (`specs/07` §5.1).

---

## 5. Decision 4 — Repair of the 76 existing rows (owner-approved)

**No out-of-band backfill and no SQL data edit. The next scheduled GDACS
ingestion (≤15 min after deploy, or one operator-triggered run) repairs the rows
through the normal upsert path. The owner approved this on 2026-12-06.**

Why there is no alternative: GDACS `raw_json` keeps only
`eventtype/eventid/episodeid/alertlevel/fromdate/todate/country/iso3/iscurrent`
(`gdacs.py:177-191`); the coordinates are not in the row. A backfill script would
have to re-fetch the provider — at which point it is an ingestion run. Inventing
coordinates from `source_record_id`, the country code (`gdacs.py:172-174`) or a
region bbox would violate C-16.

Per row, the repair run:

1. Changes `area_geojson` `null → {"type":"Point", ...}`. `area_geojson` is
   material, so `_transition` yields `UPDATED` (`warnings/ingest.py:250-251`);
   the update path writes exactly one `WarningVersion` (`change_type = UPDATED`,
   `changed_fields = ["area_geojson"]`) and one `SYSTEM` audit row
   (`warning.updated`), preserving the previous `null` in history
   (`ingest.py:470-517`, ADR-0011 §2-§3).
2. Sets `region_id` for uniquely-contained points. `region_id` is not in
   `MATERIAL_FIELDS`, so no version is written; the update path already fills a
   null `region_id` (`ingest.py:465-467, 485-486`). It is a derived field: a pure
   function of `area_geojson` + region geometry + rule version, and the geometry
   change that enables it is itself versioned.
3. Writes nothing on a second run (same payload, same geometry, same
   assignment): zero versions, zero audit rows, `unchanged` counts. That is the
   existing AC-03 behaviour.

**Constitutional position (explicit).** The repair mutates `LIVE` rows and is
allowed because it is not a history rewrite: `weather_alerts` is the
current-state row by design (ADR-0011 §1), the prior state survives as a
`WarningVersion` and an audit row, and no provider fact (`fetched_at`, validity,
severity, source id) is altered. `warning_versions` and `audit_log` remain
append-only. Constraints for the implementation:

- no ad-hoc `UPDATE weather_alerts` outside the ingestion path;
- no deletion or rewriting of existing versions/audit rows;
- no re-assignment of rows when region geometry changes without a provider
  re-fetch (assignment is a snapshot at ingestion; §11 R3).

**Verification after the first post-deploy run** (read-only SQL): overlay rows
with `area_geojson->>'type' = 'Point'` > 0; `region_id IS NULL` count equals the
"outside/ambiguous/unplaced" count recorded by the run; each repaired row has
exactly one new `UPDATED` version; the second run reports
`created = 0, updated = 0`.

---

## 6. Decision 5 — Overlay events are context only; manual quick-open

Owner decision 1: "Overlay events are context only, never an automatic case
trigger — but a user may fast-open a case from one by quick action."

### 6.1 Automatic correlation: exclude overlay providers from triggers

Today `build_snapshot` loads every `OFFICIAL` alert in the region
(`src/backend/app/correlation/service.py:264-273`) and `rules.evaluate` groups
alerts by `trigger_group`; the first alert in a group becomes `TRIGGER`
(`correlation/rules.py:70-76, 212-219`). Assigning `region_id` would therefore
let an earthquake open a timber case — exactly the outcome the owner rejected.

**Rule:** the correlation snapshot excludes alerts whose provider is a
registered **overlay** provider. One definition is reused everywhere:

- the overlay set is the registry's (`DEFAULT_REGISTRY.overlay_ids()`; the same
  predicate already classifies rows in `warnings/queries.py:226-235`, and
  `coverage.py:15, 57` names `gdacs` as *the* overlay);
- **national CAP providers are unchanged** — they remain triggers as today;
- an unknown/unregistered provider is treated as non-overlay (current behaviour:
  it is an official warning), so the exclusion can never silently swallow a
  national warning because a registry entry was removed;
- the filter is on the provider, never on `region_id` (`region_id` is a derived
  field; excluding by it would be circular and would depend on the bug this ADR
  fixes).

### 6.2 Scoring: overlay links do not feed priority

"Context only" must hold in the score too. `_scoring_inputs` loads **every**
linked alert with its severity and urgency (`correlation/service.py:157-193`),
and `score_case` picks one alert by relationship rank and uses its severity and
urgency (`priority/scoring.py:301-343`, rank at `:72`). A linked overlay would
therefore move the deterministic score, which the owner forbade.

**Rule:** `_scoring_inputs` excludes overlay-provider alerts. A quick-open case
with an overlay link scores exactly like the same manual case without the link
(no alert inputs, or the demand component only). The event remains visible on the
case (link + audit), and a human who wants it reflected in triage uses the
existing `human_severity_override`, which never feeds the score (ADR-0013 §3).
This is a deliberate reading of P1-11 and needs the spec-lane line in §8.5.

### 6.3 The quick-open flow (reuses the existing manual endpoint)

There is no second creation path. The action is the existing
`POST /api/v1/cases` (`correlation/routes.py:170-190`; contract
`docs/contracts/openapi.yaml:474-484`), whose payload already accepts an
`alert_id` (`correlation/schemas.py:80-96`).

| Aspect | Decision |
|---|---|
| **Endpoint** | `POST /cases` only. No new route, no background/scheduled caller. `create_manual_case` keeps exactly one caller (the route), so no automatic path can appear. |
| **Roles** | The route's existing `WriteUser` set — `admin`, `specialist`, `manager` (`correlation/routes.py:46-48`) — with the normal server-side region scope (`resolve_region_for_user`, `service.py:729`). Hiding the button is not authorization (C-06). |
| **Mode** | LIVE only, as today (`service.py:728`). The action is hidden in REPLAY; manual creation never writes the REPLAY namespace (C-04). |
| **Region choice** | If the event has an assignment, the case region is that assignment (not user-editable — the human may not relabel an event). If `region_id` is `NULL`, the user **must** choose one of their permitted regions; the select starts empty, no default, no inference from the active tab. The event's own `region_id` stays `NULL`. |
| **Attaching an unassigned event** | `_load_manual_alert` currently requires `alert.region_id == case.region_id` (`correlation/service.py:675-691`). For a **manual** case only, an overlay alert with `region_id IS NULL` may be attached to the chosen region: the human is asserting relevance, the audit records the choice, and the event is not re-assigned. A national alert keeps the strict region match. |
| **Relationship** | Server-derived, not client-supplied: an attached **overlay** alert is linked as `OFFICIAL_CONTEXT`; a national alert keeps today's `TRIGGER` (`service.py:770-778`). `lead_time_hours` therefore stays `NULL` for a quick-open case with no national trigger (ADR-0013 §5; the manual endpoint already documents this, `service.py:723-725`). |
| **Event fields contributed** | The link row (`OpportunityAlert.alert_id`) plus the warning row it points at: `provider`, `source_record_id`, `alert_type`, `headline`, `severity`, `valid_from/valid_to`, `fetched_at`, and the point in `area_geojson`. Nothing is copied into a new column. |
| **Human input** | `reason` is mandatory (≥10 non-blank chars, `schemas.py:86-96`). The client prefills it from `"{alert_type}: {headline}"` for the user to edit; the server stores the submitted text verbatim and never synthesises one. `demand_id` stays optional as today. |
| **Not pre-filled / not changed** | No priority, eligibility, compliance or owner is set by the action. `_apply_priority` runs as for any manual case (`service.py:790`) but with the overlay excluded from its inputs (§6.2), so the score equals a manual case with no link. No compliance review is created; no eligibility check is bypassed; `owner_id` stays `NULL` until a transition assigns it (P1-13). |
| **Audit** | The existing `case.created` row (`service.py:792-806`) records actor, `region_id`, `case_key`, `dedup_key`, `alert_ids`, `demand_ids`, and `reason` (`_case_summary`, `service.py:112-136`). Add `alert_relationships` to that summary so "context, not trigger" is auditable. `actor_type = USER` (C-13). |

Worked example: an earthquake at `(-66.243, 7.036)` — one of the three events
the 0.75° offset brings inside — is assigned to `SAM-AMZ` after §7. A specialist
clicks "Open case" on the marker, keeps the prefilled
reason or rewrites it, and submits. A case is created in `SAM-AMZ`, linked to the
event as `OFFICIAL_CONTEXT`, with no automatic trigger, `lead_time_hours = NULL`,
and a score that ignores the earthquake. The audit shows the user, the event id,
the region and the reason.

### 6.4 Provenance on the case read

The case detail currently exposes only `trigger_alert_ids`
(`workflow/detail.py:86-90, 116`; `workflow/schemas.py:418-432`; contract
`openapi.yaml:1883-1910`). The quick-open case would show a bare UUID. Delta:
`CaseDetail` gains a read-only `linked_alerts` array
(`id, provider, source_record_id, headline, alert_type, relationship, region_id`),
derived by joining `OpportunityAlert` → `WeatherAlert`. **No new column**:
`OpportunityAlert` already models the link, and a `source_warning_id` column on
the case would duplicate it and could not express more than one alert. The
existing `trigger_alert_ids` name is kept (renaming it is out of scope); note
that it already returns every linked alert, not only triggers.

---

## 7. Decision 6 — Widen the operational regions (owner decision 2)

### 7.1 Principle

The region polygon is a **declared operational approximation**, labelled as such
(`GEOMETRY_NOTE`, `regions/geometry.py:22-24`) and used for monitoring and
sourcing scope, never as a legal boundary. Widening it outward within its own
theatre corrects the approximation's coverage; it does not move, create or
re-classify a hazard: the warning keeps the provider's exact point, provider,
source id, fetched-at and validity (C-08). Only the envelope that says "this
event is in our theatre" grows.

This is materially different from the rejected alternatives: stretching a region
by thousands of km to reach an out-of-theatre event (§7.2), buffering the *point*
(fabricated area), or a nearest-region rule (invented jurisdiction).

### 7.2 The recipe, measured against the 76 live points

**Method (owner-run, 2026-12-06, PostGIS on the five seeded LIVE geometries and
the 76 live GDACS `Point` features from `geteventlist/SEARCH`):**

```
ST_SimplifyPreserveTopology(ST_Buffer(geometry, 0.75), 0.15)
```

- `0.75` is **degrees in SRID 4326** (≈83 km at the equator; ≈73–78 km
  east–west at the 20–30°N latitudes of `CHN-YUN`/`IND-WGH`). It is a planar
  degree offset, not a geodesic distance, and must never be read as a legal or
  hazard-radius measure.
- `0.15` (≈17 km) simplification keeps the WKT fixture readable; it is part of
  the recipe, not cosmetic. Any future re-simplification must re-run the checks in
  §7.4, because both the buffer and the simplification can change a boundary.
- The result must be dumped as `MULTIPOLYGON` (wrap in `ST_Multi` if a buffered
  multipolygon collapses to a single polygon). The fixture parser accepts only
  `MultiPolygon` (`regions/geometry.py:83-84`) and the model column is
  `Geometry("MULTIPOLYGON", 4326)` (`models/reference.py:61-64`).

**Measured result:**

| Region | Points strictly inside, base | Points strictly inside, widened | Vertices after simplify |
|---|---|---|---|
| `CHN-YUN` | — | 2 | 19 |
| `IND-WGH` | — | 6 | 16 |
| `LAT-GULF` | — | 1 | 11 |
| `SAM-AMZ` | 3 | **4** | 12 |
| `SEA-ISL` | 3 | **4** | 26 |
| **Total** | **14** | **17** | — |

- **14 → 17** assignments out of the same 76 events: the widening adds exactly
  three in-theatre events (two of them `SAM-AMZ` and `SEA-ISL`, the third in a
  region the measurement does not itemise). **59 of 76 remain outside every
  operational region** (Europe, Africa, Pacific) and stay explicitly unassigned.
- This confirms §1.1: storage, not geometry, was the primary blocker. Widening is
  a coverage correction, not the fix that makes the data appear.
- The measurement used `ST_Contains` (strict interior); the rule in §2.1 uses
  `ST_Intersects` (boundary inclusive), which can only *add* assignments, never
  remove them. Expect **17**, and record **≥ 17** as the assertion: if any of the
  76 points happens to sit exactly on a buffered boundary, `ST_Intersects`
  assigns it and the QA fixture pins the exact set. Never adjust the polygon to
  make a count.

**Radius choice.** `ST_Buffer` at `0.5`, `0.75` and `1.0` degrees all produced
**0 pairwise overlaps**. `0.75` and `1.0` produce the same 17 assignments, so
`0.75` is the smallest radius that reaches the plateau; prefer it. `0.5` does
not, and buys nothing.

**Rejected method — radial vertex push.** Pushing each vertex outward from the
region centroid is **not** safe for these `MultiPolygon`/concave shapes:
`SEA-ISL` lost two assignments and `LAT-GULF`/`CHN-YUN` were visibly distorted.
The rule is an outward offset (buffer) followed by topology-preserving
simplification, not radial scaling.

### 7.3 Propagation, REPLAY and non-effects

- **One fixture.** `src/fixtures/seed/regions.json` (`geometry_wkt`, WKT,
  `MULTIPOLYGON`) is the single source (`seed/loader.py:148-160`). The widened
  WKT lands there.
- **LIVE.** `python -m app.seed load` upserts by the deterministic
  `region_seed_id(code, mode)` and **updates `geometry` in place**
  (`seed/loader.py:148-160`, `session.merge`). Region ids do not change, so every
  `region_id` FK (cases, demands, warnings, distributions, thresholds) stays
  valid.
- **REPLAY: yes, the same widened geometry.** REPLAY regions are seeded from the
  same fixture and re-created on replay reset with deterministic
  `region_seed_id(code, mode=REPLAY)` ids (`replay/service.py:392-396`), so S1/S2
  region lists cannot diverge from LIVE. Until the next replay reset, REPLAY
  keeps the old polygon — the reset is the propagation path, exactly as for the
  other seed data.
- **Monitoring points: unchanged.** Points carry an explicit `region_id`
  (`models/reference.py:81-86`; `seed/loader.py:165-176`); nothing derives a
  point's region from geometry (there is no `ST_Within`/`ST_Contains` on
  monitoring points anywhere in `src/backend/app`). Widening therefore moves no
  seeded point, changes no point count and changes no forecast target.
- **No case/warning migration.** Existing `weather_alerts.region_id` values and
  existing cases are untouched. The only data change is the provider refetch in
  §5.

### 7.4 Invariants (all must be tested)

1. Same `id`, `code`, `name`, `level`, `parent_id`, `timezone`, `mode` and
   `active` for all five regions; only `geometry` differs.
2. `ST_IsValid`, `ST_GeometryType = 'ST_MultiPolygon'`, `ST_SRID = 4326`, rings
   closed, ≥4 positions, non-zero area, bbox span < `MAX_SPAN_DEGREES`
   (`regions/geometry.py:20, 58-140`).
3. **Pairwise non-overlap**, per mode:
   `ST_Intersects(a.geometry, b.geometry)` is false for every `a.id < b.id`.
   Measured 0 of 10 pairs at 0.5°, 0.75° and 1.0°; the test is the authority and
   must re-run after any simplify-tolerance change.
4. Label preserved: `geometry_note` unchanged; every UI surface keeps saying
   "broad operational approximation, not a legal boundary".
5. No new region, and no non-operational (Europe/US) region introduced.
6. Assignment counts re-measured on the fixture: 17 of the 76 live points inside
   (or the fixture-based equivalent once the live set changes), 59 explicitly
   outside.

### 7.5 `AMBIGUOUS_OVERLAP` after widening

**Still reachable, by design, and still fail-closed.** The widened seed set has
zero pairwise intersections, so seed data cannot produce it. It remains reachable
through configuration: `POST /regions` and `PATCH /regions/{id}` let an admin add
or reshape a LIVE region (`regions/routes.py:144-181`, `regions/service.py:103-174`)
and neither checks overlap. A point inside two valid regions is still
`AMBIGUOUS_OVERLAP` with `region_id = NULL`, the candidate codes are logged, and
no region is chosen. The test in §10.2 uses two adjacent synthetic regions so the
branch is covered without touching the seed.

### 7.6 Region scope and access are unaffected (verified, not assumed)

Widening cannot change which regions a principal can reach:

- scope is operational and keyed by **region code** (D-53): `users.region_ids`
  stores UUIDs only as the storage form, and `expand_region_scope` resolves them
  to codes and returns the ids of every region carrying those codes in both
  namespaces (`auth/service.py:100-109`; `auth/dependencies.py:88,117-145`);
- `resolve_region_scope` grants LIVE region ids ordered by `Region.code`
  (`auth/service.py:85-97`) — ids, codes and rows are unchanged by a geometry
  edit;
- the **only** geometry predicate in the backend is the warning read,
  `ST_Intersects` in `warnings/queries.py:286`. No authorization, routing or
  token query derives scope from `Region.geometry`.

The widened geometry therefore changes warning *visibility* (which region page
shows an in-theatre event) and nothing about *access*. This is verified by grep
for `ST_Intersects|ST_Contains|ST_Within|ST_Covers|ST_DWithin` across
`src/backend/app`: one hit, the warning read. If a future change derives scope
from geometry, it is a blocker for widening and must be raised, not absorbed.

### 7.7 Side effect on the region warning read

`alerts_for_region` matches by `region_id` **or** geometry
(`warnings/queries.py:276-286`). A national warning whose polygon lies just
outside a border can therefore start appearing in a neighbouring region's list
after widening. It remains correctly attributed: the row carries its own
provider, `source_record_id` and (from §8.1) `region_id`, so the client shows
"assigned elsewhere, overlaps this region" rather than claiming ownership.
Correlation is by `region_id` (`correlation/service.py:264-273`) and is not
affected.

### 7.8 Cost, and why it is acceptable

An official warning within ~83 km of a region's approximation now maps to that
region: two coastal warnings can land in a region whose jurisdiction is
approximate. That is acceptable because:

- the polygon is declared a **broad operational approximation**, not a border,
  and is displayed as such (`regions/geometry.py:22-24`; the map layer says so at
  `src/frontend/src/map/layers.ts:22-25`);
- the assignment decides **which theatre's screens and counts show the event**,
  not legal jurisdiction, land tenure, ownership or permit competence;
- the error is bounded (≈83 km outward, one direction) and the provider's point,
  headline, source id and validity remain exact, so a reader can always see the
  true location;
- no two regions overlap, so an edge event can never fall ambiguous at a seam.

Tolerating under-assignment was rejected by the owner; buffering the point is
forbidden by C-16; stretching a region to an out-of-theatre event would be an
invented theatre. The 0.75° outward offset is the smallest measured change that
covers the observed in-theatre events.

---

## 8. API contract deltas (for the spec lane to apply)

### 8.1 Warning row (`WarningOut`)

| Delta | Type | Rule |
|---|---|---|
| `+ geometry_type` | `"Polygon" \| "MultiPolygon" \| "GeometryCollection" \| "Point" \| null` | GeoJSON type of `area_geojson`; `null` iff `area_geojson` is null. Never inferred from `partial`. |
| `+ region_id` | `uuid \| null` | Stored assignment; `null` = unassigned, **not** "irrelevant". |

`partial`, `state`, `stale`, `expiry_unknown`, `area_geojson`, `source`,
`fetched_at`, validity and `latest_version` are unchanged; `partial` is `false`
for a validated point.

### 8.2 Region warnings envelope

`RegionWarningsResponse` gains `overlay` (fields in §4.2). It is always present;
`events` empties when `include_overlay=false` while the counts stay populated.
Order: `valid_from` desc, then `source_record_id` asc; every `events[*].region_id`
is `null`; `overlay.events` and `warnings` are disjoint by `id`.

### 8.3 Coverage entry

`ProviderCoverageOut.open_warnings` for overlays becomes "assigned to this
region" (§4.3). No field added or removed; `national` stays `false` for overlays.

### 8.4 Quick-open (no new field required)

- `POST /cases` payload is **unchanged**: `region_id`, `demand_id?`, `alert_id?`,
  `reason` (`openapi.yaml:1633-1640`, `correlation/schemas.py:80-96`). No
  `alert_relationship` in the request — the server derives it (§6.3).
- `422` description widens: an `alert_id` from another mode, or a **national**
  alert from another region, stays `422`; an overlay alert with `region_id` null
  is accepted for any region in the caller's scope.
- Delta (recommended, one): `CaseDetail.linked_alerts[]` (§6.4), read-only, no
  database change.
- **Explicitly rejected:** a `source_warning_id` column on the case.
  `OpportunityAlert` already models the link; a second reference would be a
  second truth and could not express multi-alert cases.

### 8.5 Spec text this ADR cannot edit

- `specs/04` P1-10: "overlay providers (GDACS) are excluded from automatic
  trigger selection; a human may open a manual investigation from an overlay
  event, which is linked as `OFFICIAL_CONTEXT` and never as an automatic
  trigger."
- `specs/04` P1-11: overlay alerts are excluded from the automatic priority
  inputs; a human severity override remains the triage channel.
- `specs/04` P1-03: "official warning areas **or provider point locations**".
- `specs/07` §5.3/§6: a `Point` is a location, never buffered; a point event is
  rendered as a marker, not `AREA UNKNOWN`.
- `specs/03` §11: a `Point` is a valid geometry and is never expanded to an area;
  §5/§6: overlay = context, manual investigation may cite it.
- `specs/04` P1-02 / `specs/07`: the region geometry is an operational
  approximation that may be widened for coverage; changing it does not change
  region identity or scope.

---

## 9. Frontend rendering and the quick-open surface

MapLibre GL JS with the existing GeoJSON layers. No new dependency, no new layer
id, no new map source.

### 9.1 Map

| Geometry | Layer | Style |
|---|---|---|
| `Polygon`/`MultiPolygon`/`GeometryCollection` | existing `warnings-fill` + `warnings-outline` (`map/sync.ts:67-88`) | unchanged |
| `Point` (exact provider location, assigned or not) | **new** circle sub-layer `warnings-point`, filter `['all', ['==', ['geometry-type'], 'Point'], ['==', ['get', 'area_unknown'], false]]` | solid ring; overlay events get a distinct dashed/hollow variant via `is_global_overlay` |
| `null` geometry | existing `warnings-area-unknown`, filter gains `['==', ['get', 'area_unknown'], true]` | unchanged |

Notes:

- MapLibre filters accept `['get', ...]` and `['geometry-type']` expressions
  (checked via context7 this session); the feature builder already emits an
  `area_unknown` property (`map/features.ts` `groupFeatureCollections`).
- `isGeometry` currently accepts only `Polygon`/`MultiPolygon`
  (`map/features.ts:72-79`). It must accept `Point` **without** treating it as an
  unknown area, otherwise the API change is invisible and the row is relabelled
  `AREA UNKNOWN` with a fabricated offset marker at the region centre
  (`features.ts:175-204`).
- The marker's `circle-radius` is a screen-space symbol, not a geographic buffer;
  it is never used for hit-testing jurisdiction and is never called "affected
  area".
- The map stays region-scoped: out-of-theatre events are mostly off screen, so
  the count line, not the marker, is the honest global surface (R1).
- `MapFeatureInput` (`map/features.ts:48-56`) gains the `overlay.events` array;
  those features are appended after `warnings` with `isGlobalOverlay: true`, so
  the accessible table cannot drift from the map.

### 9.2 List (accessible equivalent)

The feature list feeds both map and table (`map/features.ts:147-150`).

- point event (assigned): kind `Official warning (point location)`; note
  `Provider-reported point at 7.036°N, 66.243°W · no area drawn`; **never**
  "AREA UNKNOWN".
- point event (unassigned overlay): kind `Global disaster overlay (unassigned)`;
  note `Not assigned to any operational region · shown as a global marker · not
  an all-clear for this region`.
- no geometry: count only, in the layer note
  (`N global event(s) have no location and cannot be placed (UNKNOWN)`); no row
  is invented at the centroid.
- `MapPage`'s current note covers only "no area geometry … AREA UNKNOWN"
  (`MapPage.tsx:441-459` @ HEAD); it gains a separate global-count line so a page
  with zero regional rows and N global events never reads as "no warnings".

### 9.3 Quick-open surface

- **Where:** the warning row actions in the map's accessible table
  (`map/components/FeatureTable.tsx`) and in `pages/AlertsPage.tsx`, plus the
  marker popup. One dialog component, reused; no new dependency.
- **Roles:** visible to `admin`, `specialist`, `manager` (the same set the API
  allows); the server still authorizes.
- **Mode:** hidden/disabled in REPLAY with an explicit note ("manual cases are
  LIVE only"), because `create_manual_case` is LIVE-only (`service.py:728`).
- **Form:** region (required; pre-filled and read-only when the event is
  assigned, empty and required when it is not — no default), optional demand,
  required reason (min 10 non-blank chars; prefilled with
  `"{alert_type}: {headline}"`, user-editable), submit.
- **Result:** `201` → navigate to `/cases/{id}`; `403`/`422` → show the server
  message verbatim, no optimistic case, no retry loop. The action is a single
  explicit mutation, never batched and never automatic.
- **Copy:** the dialog states that the event is linked as context, does not set
  priority or compliance, and does not start a scoring/approval path.

---

## 10. Testing strategy

All DB-level tests run against PostGIS. A pure-Python point-in-polygon is
rejected as a second definition: its boundary and invalid-geometry semantics
would drift from `ST_Intersects`.

### 10.1 Unit (no database)

| Test | Assertion |
|---|---|
| GDACS `Point` preserved | `area_geojson == {"type":"Point","coordinates":[...]}`, `has_geometry` true |
| `Point` + non-degenerate bbox | stays a `Point`; bbox is not promoted (fixture `EQ-900003`) |
| Null geometry + valid bbox | existing bbox-polygon behaviour unchanged |
| Null geometry + degenerate bbox | `area_geojson is None` (unplaced) |
| Validator | accepts `Point`; rejects `[lon]`, 3-tuples, NaN/Inf, out-of-range |
| Overlay exclusion predicate | `gdacs` → overlay; `inmet`/`smn_mx`/`cma_wmo`/`ndma_sachet`/`malaysia_met` → not overlay; unknown provider → not overlay |
| Scoring exclusion | a linked overlay alert produces the same components as no linked alert |
| Relationship derivation | manual case + overlay alert → `OFFICIAL_CONTEXT`; manual case + national alert → `TRIGGER` |

Existing tests to update deliberately: `test_warnings_adapters.py:444-470`
(asserts the flood point is `None` and the batch `PARTIAL`) and
`test_warnings_ingest_persistence.py:304-319` (asserts overlay `region_id is
None`).

### 10.2 Assignment (PostGIS, REPLAY test namespace)

| Case | Input | Expected |
|---|---|---|
| Inside one region | `(-70, 5)` (fixture `FL-900002`) | `ASSIGNED`, `SAM-AMZ` |
| Widened live sample | `(-66.243, 7.036)` | `ASSIGNED`, `SAM-AMZ` |
| Out-of-theatre sample | `(39.5, 6.5)` | `OUTSIDE_OPERATIONAL_REGIONS`, `region_id = NULL` |
| Outside all | `(0, 0)` | `OUTSIDE_OPERATIONAL_REGIONS` |
| Boundary, one region | vertex/edge of one seeded region | `ASSIGNED` |
| Overlap / shared edge | two adjacent test squares; point on the shared edge and in the overlap | `AMBIGUOUS_OVERLAP`, `region_id = NULL`, candidates ordered by code |
| Invalid geometry | self-intersecting ring via `ST_GeomFromText` (`regions/geometry.py:78-140` does not check simplicity) | candidate skipped, `REGION_GEOMETRY_INVALID`, unassigned, no exception |
| Wrong SRID | region with `ST_SetSRID(..., 0)` | candidate skipped, no mixed-SRID error escapes |
| Region absent in mode | no REPLAY row | unassigned, no exception (C-04) |

### 10.3 Widened geometry invariants (measured expectations)

1. Load the five fixtures; assert ids/codes/levels/timezones/mode/active are
   unchanged versus the previous fixture (a checked-in expected-id list).
2. `ST_IsValid` true, `ST_GeometryType = 'ST_MultiPolygon'`, `ST_SRID = 4326`,
   rings closed, bbox span < `MAX_SPAN_DEGREES` for all five.
3. **Pairwise `ST_Intersects` count is zero** per mode. The measured 0 of 10
   pairs at 0.5°, 0.75° and 1.0° is the expectation, not an assumption; the test
   is the authority after any simplify-tolerance change.
4. **Assignment counts against the 76 live points:** 17 inside
   (`CHN-YUN 2, IND-WGH 6, LAT-GULF 1, SAM-AMZ 4, SEA-ISL 4`) and 59 outside.
   Assert `>= 17` and compare the exact set to the pinned fixture (`ST_Contains`
   measured 17; a boundary-exact point under `ST_Intersects` may add one).
   Check the live point set in as a QA fixture with its fetch provenance
   (`_fixture`: source, fetch date 2026-12-06, mode) so the number is
   reproducible. If the live set changes, re-measure; never move a polygon to
   force a count.
5. The two sampled features: `(-66.243, 7.036)` intersects `SAM-AMZ`;
   `(39.5, 6.5)` intersects no region (it is one of the 59).
6. Re-running `load_seed` changes no `regions.id` and no referencing row count;
   `regions.geometry` equals the fixture. REPLAY reset + seed yields the same
   widened geometry with the same deterministic ids.
7. Scope non-regression: a principal scoped to one code (e.g. `SAM-AMZ`) sees
   exactly the same region set before and after the geometry change (scope is by
   code, §7.6).

### 10.4 End-to-end (ingestion → read → response)

1. Ingest `gdacs_events.json` (TC polygon, FL point degenerate bbox, EQ point
   with a 1° bbox): FL and EQ store `Point`, TC stays an unassigned area,
   geometry error list empty.
2. Re-ingest: `created = 0, updated = 0`, no new versions.
3. `GET /regions/{SAM-AMZ}/warnings`: `(-70,5)` appears once with
   `geometry_type = "Point"`, `partial = false`, `region_id = SAM-AMZ`; not in
   `overlay.events`. The out-of-theatre event is absent from `warnings`, present
   in `overlay.events` with `region_id = null`.
4. No-geometry overlay row: in `unassigned_unplaced`, absent from
   `overlay.events`, response still 200 (`jsonb_typeof = 'object'` predicate,
   `warnings/queries.py:188-219`).
5. Overlay rows stay `category = DISASTER_OVERLAY`, `national = false`
   (`routes.py:218, 245-247`).

### 10.5 Correlation, quick-open and rendering

1. **No automatic case from an overlay:** seed a region with an `ACTIVE` demand
   and supply context, assign a GDACS point to it, run the post-ingest pipeline →
   no case is created for the overlay; the same region with a national alert
   still creates one.
2. **Quick-open:** `POST /cases` with the overlay `alert_id`, an assigned region
   and a reason → `201`; `OpportunityAlert.relationship = OFFICIAL_CONTEXT`; the
   case's `priority_components` equal those of the same payload without
   `alert_id`; `lead_time_hours` null after close.
3. **Unassigned overlay:** `POST /cases` with an unassigned overlay and a chosen
   region in scope → `201`; the warning row's `region_id` stays `NULL`; the audit
   row has the actor, the chosen region, the alert id, the relationship and the
   reason.
4. **Authorization:** a region outside the caller's scope → `403`; a national
   alert from another region or another mode → `422`; missing/short reason →
   `422`; REPLAY mode is not reachable from the action.
5. **Audit separation:** the `case.created` row is `actor_type = USER`; no
   `SYSTEM` case-creation row exists for the overlay.
6. **Frontend:** point feature has `area_unknown = false`; `warnings-point` layer
   exists; the table row says "point location"; the quick-open dialog requires a
   region when unassigned and is disabled in REPLAY; `201` navigates to the case.
7. **Accessibility:** the list carries the same warnings as the map plus the
   global count line; the dialog is keyboard reachable, labelled, and reports
   server errors in text.

---

## 11. Risks and open items

| # | Risk | Mitigation / status |
|---|---|---|
| R1 | Most live GDACS events are still outside every theatre: the measurement leaves **59 of 76** outside (Europe, Africa, Pacific). | Accepted by the owner; out-of-theatre events are explicitly counted and drawn globally (§4.2, §7.2). Widening is not expected to reach them. |
| R2 | Assignment would have created cases. | **Resolved by owner decision 1**: overlay providers excluded from correlation and scoring (§6.1-§6.2), with tests §10.5.1-2. |
| R3 | Region geometry edited after assignment: stored `region_id` lags the new polygon. | Documented as an ingestion-time snapshot. No recompute on read. Optional audited re-assignment task, not in this ADR. |
| R4 | Coverage `open_warnings` was provider-global. | Fixed in the same change (§4.3). |
| R5 | `parse_multipolygon` does not check simplicity; the seed loader writes WKT directly. | Assignment skips invalid candidates (§2.1.6). Process fix (out of scope): `ST_IsValid` on admin write. |
| R6 | `overlay` payload size on the 4 GB host. | Cap (OD-5) + `events_truncated`; measure in the T1-18b re-run. |
| R7 | A point marker can be read as "affected area". | Fixed labels, screen-space symbol, no buffer (§9.1). |
| R8 | `area_geojson` now stores points. | Accepted; docstring + `geometry_type`. |
| R9 | Working-tree races: `warnings/queries.py`, `map/MapPage.tsx`, `worker/warnings_job.py` are dirty (other lanes); `_has_area_geometry` is being tightened to `jsonb_typeof='object'` + `type`. | Re-read spans before implementing; a `Point` object satisfies the tightened predicate. |
| R10 | PostGIS behaviour checked via docs, not a live DB here. | `ST_MakeValid` returns valid geometries unchanged; point-on-boundary satisfies `ST_Intersects` (context7/PostGIS docs). Implementation must prove mixed-SRID and `ST_IsValid` guards in §10.2. |
| R11 | Quick-open is a new write path that must not become automatic. | One caller (the route), no scheduler reference, audit `actor_type = USER`; test §10.5.1-3. |
| R12 | **Open — OD-4:** overlay expiry notifications. `sweep_expired_warnings` emits `STALE_DATA` per `region_id` (`warnings/ingest.py:1054-1066`). Assigned GDACS rows will now trigger them. | Owner decision not covered. Recommendation: suppress notifications for overlay providers (an overlay expiry is not a regional data-health event), consistent with "context only". Until decided, notifications stay as they are; no constitutional breach either way. |
| R13 | **Open — OD-5:** `overlay.events` cap. | Design default 100 (matches the GDACS page size and keeps the payload small). Owner may change it; no other component depends on the number. |
| R14 | Widening changes warning **visibility**: a national warning just outside a border can appear in a neighbouring region's list (§7.7). | Accepted side effect; the row carries its own provider, source id and `region_id`, so attribution stays visible. Correlation is by `region_id` and is unaffected. |
| R15 | The 76-point measurement is a point-in-time sample (2026-12-06). | The counts are expectations, not constants: the QA fixture pins the point set and the date, and any change is re-measured. No polygon is adjusted to fit a moving number. |

### Constitution check on the owner answers

- **C-04**: quick-open is LIVE-only (`service.py:728`); assignment and repair are
  mode-scoped. No cross-namespace write.
- **C-06**: quick-open reuses `WriteUser` + `resolve_region_for_user`; the UI
  button is not the authorization.
- **C-08/C-09/C-16**: provider facts untouched; unassigned events counted and
  visible; no nearest-region, no buffer, no invented coordinate. Widening is
  labelled as the operational approximation it is; it does not create a hazard,
  only a theatre envelope, and is bounded to a measured 0.75° (≈83 km)
  outward offset on the five seeded polygons.
- **C-13**: quick-open is a `USER` action with its own audit row; distinct from
  automatic correlation and AI.
- **C-18**: no new service, table, index or dependency; one extra list query for
  the overlay block and one small sub-layer.

---

## 12. Alternatives considered

- **Global overlay layer only, no assignment.** Leaves every region-scoped count
  and "does this hazard touch my region" question unanswered. Superseded by the
  owner decision and by widening.
- **Nearest region / centroid distance.** Invents jurisdiction; rejected by the
  owner and C-16.
- **Distance tolerance around region edges.** Same objection, with an
  authoritative-looking tunable.
- **Assign by country code.** The region model is not keyed by country; would
  need a mapping table and still fails multi-country regions.
- **Buffer a point into a small polygon.** Makes the old area path work unchanged
  but fabricates a hazard footprint. Rejected (C-16); the alternative a future
  reader is most likely to try.
- **Store the point in `point_id`.** FK to `monitoring_points`; the
  `provenance_all_or_none` check forbids it on official alerts
  (`models/weather.py:169-184`).
- **A new many-to-many `region_assignments` table.** The domain has a single
  nullable `region_id` and the read path is geometry-first; adds a migration and
  a second truth. Rejected for Phase 1.
- **Overlay triggers cases but only for `red` alerts.** Still lets a global
  earthquake open a timber case; contradicts "context only".
- **A separate `POST /cases/from-warning` endpoint.** A second creation path with
  its own payload and rules; the existing endpoint already accepts `alert_id`.
  Rejected — one manual path is easier to audit and to keep non-automatic.
- **A `source_warning_id` column on the case.** Duplicates `OpportunityAlert`,
  cannot express multiple alerts, and would need a migration.
- **Add a region covering the Horn of Africa / Gulf of Aden.** Forbidden by the
  mission's region constraint and would be an invented operational theatre.
- **Widen only `SAM-AMZ`, the one region with a sampled outside event.**
  Rejected: the measured recipe is uniform and all five regions gain in-theatre
  events (`CHN-YUN 2, IND-WGH 6, LAT-GULF 1, SAM-AMZ 4, SEA-ISL 4`); a
  one-region special case would leave five polygons under two different rules.
- **Radial vertex push from each centroid.** Measured unsafe: `SEA-ISL` lost two
  assignments and `LAT-GULF`/`CHN-YUN` were distorted. The chosen method is an
  outward buffer plus `ST_SimplifyPreserveTopology` (§7.2).
- **Recompute assignment on every read instead of storing it.** Makes reads
  mutate/decide, breaks determinism across a geometry edit, and hides the
  decision from the ingestion outcome.

---

## 13. Consequences

**Positive.** In-theatre overlay events become renderable where they are located;
the region list, map, dashboard count and coverage table finally agree; a point
event is no longer `PARTIAL` or `AREA UNKNOWN`; an overlay can never open a case
automatically, but a human can act on one explicitly and auditably; the widened
approximation covers the observed live theatre; no migration, no new dependency,
no new service.

**Negative.** Each region grows by a 0.75° (≈83 km) outward offset, so an official
warning within ≈83 km of the approximation maps to it (accepted, §7.8); 59 of the
76 sampled events remain a prominent global count; `region_id` is an
ingestion-time snapshot; the manual endpoint gains a small conditional (overlay
context, unassigned attachment) that must not leak into the automatic path; OD-4
(overlay notifications) remains open.

**Neutral.** Two derived read-model additions (`geometry_type`, `overlay` block,
optional `CaseDetail.linked_alerts`), one seed geometry edit, one new map
sub-layer.

---

## 14. Verification checklist (reviewer)

- [ ] A stored `Point` is not buffered, rounded or converted to a polygon.
- [ ] Exactly one containing region assigns; zero/≥2 leave `region_id NULL` with
      a machine-readable outcome; no nearest-region code path exists.
- [ ] Assignment is mode-scoped; REPLAY points compare only with REPLAY regions.
- [ ] `geometry_type` derives from stored JSON; a point is not `PARTIAL`.
- [ ] Unassigned overlay events appear in the `overlay` block, never attributed
      to the requested region, never duplicated with `warnings`.
- [ ] Overlay providers are excluded from correlation **and** scoring; national
      providers unchanged; an unknown provider is not silently excluded.
- [ ] Quick-open uses `POST /cases`; relationship derived server-side; overlay =
      `OFFICIAL_CONTEXT`; no automatic/scheduled caller; audit `actor_type=USER`
      with reason, region, alert id and relationship.
- [ ] `lead_time_hours` and `priority_components` behave as specified for a
      quick-open case.
- [ ] The widened fixture keeps ids and scope, is pairwise disjoint (`0` of 10
      pairs), re-measures 14→17 of the 76 live points, and leaves the
      out-of-theatre sample unassigned.
- [ ] REPLAY receives the same widened geometry on reset; a monitoring point's
      region is unchanged; region access is unchanged (by code, not geometry).
- [ ] No new column, index, dependency, endpoint or service; no migration.
- [ ] GDACS stays `national = false`, `category = DISASTER_OVERLAY`.
- [ ] D-55…D-57 recorded in `specs/12`; OD-4 and OD-5 resolved or explicitly
      deferred.

---

## 15. Implementation tasks, in dependency order

Paths are indicative ownership per the lane split (D-33); the orchestrator
sequences and assigns. One task per change set.

| # | Task | Owner | Depends on | Paths |
|---|---|---|---|---|
| 1 | **Contract + spec deltas** (WarningOut `geometry_type`/`region_id`, `overlay` block, `CaseDetail.linked_alerts`, `POST /cases` 422 text; `specs/03` §5/§6/§11, `specs/04` P1-02/P1-03/P1-10/P1-11, `specs/07` §5.3/§6) | spec/contract lane | this ADR | `docs/contracts/`, `docs/specs/` (orchestrator applies) |
| 2 | **Seed widening** — apply `ST_Buffer(...,0.75)` + `ST_SimplifyPreserveTopology(...,0.15)` + `ST_Multi` to all five `geometry_wkt` values; check in the 76-point live fixture; invariant tests (ids/scope, validity, `ST_SRID`, closed rings, pairwise `ST_Intersects` = 0, 14→17 assignments, both sample points, LIVE merge + REPLAY reset) | qa | — (can start now) | `src/fixtures/seed/regions.json`, new `src/fixtures/warnings/gdacs_live_points_2026-12-06.json`, `tests/` seed/regions tests |
| 3 | **Point storage** — accept `Point` in the validator; GDACS adapter returns the provider point (bbox only when geometry absent) | integration | 1 (shape frozen), 2 not required | `src/backend/app/warnings/geometry.py`, `src/backend/app/integrations/warnings/gdacs.py`, `tests/integration/test_warnings_adapters.py`, validator tests |
| 4 | **Point assignment** — assignment helper (SQL, mode-scoped, fail-closed), ingest wiring for overlay points, outcome counts (`assigned/unassigned/ambiguous`), worker geometry-type logging | integration | 3 | new `src/backend/app/warnings/assignment.py`, `warnings/ingest.py`, `warnings/types.py`, `src/backend/app/worker/warnings_job.py`, `tests/integration/warnings_persistence/` |
| 5 | **Overlay context in correlation** — exclude overlay providers from `build_snapshot` and `_scoring_inputs`; derive manual relationship; allow unassigned overlay attachment; add `alert_relationships` to the case audit summary | backend | 1, 4 (behaviour visible only after assignment) | `src/backend/app/correlation/service.py`, `src/backend/app/correlation/schemas.py` (if needed), tests under `tests/backend/correlation/`, `tests/backend/workflow/` |
| 6 | **Case detail provenance** — `linked_alerts` projection (only if delta 8.4 accepted) | backend | 1, 5 | `src/backend/app/workflow/detail.py`, `workflow/schemas.py`, `tests/backend/workflow/` |
| 7 | **Read model + coverage** — `overlay` block query and counts, `geometry_type`, `region_id`, region-scoped overlay `open_warnings` | backend | 1, 4 | `src/backend/app/warnings/queries.py`, `src/backend/app/warnings/types.py`, `src/backend/app/warnings/health.py`, `src/backend/app/integrations/warnings/routes.py`, `tests/integration/warnings_persistence/test_warnings_region_api.py` |
| 8 | **Frontend rendering** — accept `Point`, new `warnings-point` sub-layer, `area_unknown` filter split, global count line, point copy | frontend | 1, 7 | `src/frontend/src/lib/api.ts`, `map/features.ts`, `map/sync.ts`, `map/MapPage.tsx`, tests |
| 9 | **Frontend quick-open** — dialog (region/demand/reason), row + marker actions, REPLAY disabled, 201 navigation, error surfaces | frontend | 1, 5, 8 | `map/components/FeatureTable.tsx`, `pages/AlertsPage.tsx`, `map/MapPage.tsx`, new `cases/` quick-open component, tests |
| 10 | **Acceptance/e2e** — widened-geometry invariants, assignment cases, no-automatic-case, quick-open audit, C-09 counts, map/list parity | qa | 2-9 | `tests/integration/`, `tests/e2e/`, `src/fixtures/` |
| 11 | **Repair run evidence** — after deploy: one ingestion run, before/after counts, second run no-op (§5) | qa/integration | 3, 4, 7 | evidence only, no code |
| 12 | **OD-4 follow-up (if approved)** — suppress overlay stale notifications | integration | owner decision | `src/backend/app/warnings/ingest.py`, tests |

Cross-cutting notes for sequencing:

- Tasks 3/4 touch the same module; 5/6/7 touch three different modules and can
  run in parallel once 4 is merged. Task 8 can start against the frozen contract
  (1) with fixture data before 7 is merged; task 9 needs 5.
- No task creates an Alembic revision; migration head ordering is untouched.
- Task 2 must not run concurrently with a task editing the seed loader; the
  loader itself does not change.
