# Warning Point Events — Normative Contract Note

**Status:** normative for the implementation of
`docs/architecture/decisions/ADR-0018-gdacs-point-warnings.md` (accepted, owner
2026-12-06); additive. `openapi.yaml` and the response-model schemas are applied
by the spec/contract lane — this note freezes the field names and semantics so
code cannot invent them.

**Applies to:** `GET /api/v1/regions/{region_id}/warnings`
(`openapi.yaml:171-180`), the normalized warning record
(`weather-warning.schema.json`), and every consumer of a stored
`weather_alerts.area_geojson` (region list, map, dashboard count, case view).

## 1. Geometry rules

1. `area_geojson` is **either** `null`, or a GeoJSON geometry object whose
   `type` is one of `Polygon`, `MultiPolygon`, `GeometryCollection` (containing
   only polygonal members), or `Point` with exactly one `[lon, lat]` position in
   WGS 84 (SRID 4326).
2. A `Point` is a **location**, not an area. No consumer may buffer it, expand
   it, convert it to a polygon, or draw it as an area. A circle marker is a
   screen-space symbol only.
3. `null` geometry means "no usable geometry" and stays `PARTIAL`
   (`specs/03` §11, `specs/07` §5.3). It is never "global" and never "safe".
4. Coordinates are GeoJSON axis order `[lon, lat]` in SRID 4326, as everywhere
   else in this system (`regions/geometry.py:3-5`,
   `models/reference.py:61-64`, `warnings/queries.py:211-213`).

## 2. Region assignment rules

1. A provider `Point` is assigned to at most one region by
   point-in-polygon (`ST_Intersects`) against that region's operational
   geometry in the same `mode`, using only `active` `REGION`-level rows whose
   geometry is valid.
2. Exactly one containing region → `region_id` = that region.
3. Zero containing regions → `region_id = null`, unassigned
   (`OUTSIDE_OPERATIONAL_REGIONS` internally).
4. Two or more containing regions (overlap, or a point exactly on a shared
   boundary) → `region_id = null`, unassigned (`AMBIGUOUS_OVERLAP`), candidates
   logged in `regions.code` order.
5. Proximity, nearest centroid, hit-testing against a marker radius, bbox
   centre, and country code are **not** assignment rules. There is no fallback
   that assigns an uncontained point.
6. A point on the boundary of exactly one region is inside that region for this
   rule (`ST_Intersects` includes boundaries).
7. Assignment never changes `source`, `source_record_id`, `fetched_at`,
   `valid_from`, `valid_to` or `ingestion_run_id` (`specs/00` C-08).

## 3. Read-model fields

### 3.1 Per warning (`WarningOut` / `OfficialWarning`)

| Field | Type | Rule |
|---|---|---|
| `geometry_type` | `"Polygon"` \| `"MultiPolygon"` \| `"GeometryCollection"` \| `"Point"` \| `null` | The GeoJSON `type` of `area_geojson`; `null` iff `area_geojson` is `null`. |
| `region_id` | `string (uuid)` \| `null` | Stored assignment; `null` = unassigned, not "irrelevant". |

`partial` MUST be `false` when `geometry_type` is `Point`.

### 3.2 Overlay envelope (`RegionWarningsResponse.overlay`)

Always present. When `include_overlay=false`, overlay rows are also excluded
from `warnings` (the page becomes national-only) and `events` is empty; the
counts (`total`, `assigned_this_region`, `unassigned_placed`,
`unassigned_unplaced`) remain populated.

| Field | Type | Rule |
|---|---|---|
| `provider` | string | Overlay provider id, e.g. `gdacs`. |
| `total` | integer ≥ 0 | Overlay rows in `mode` matching the request's `status` filter. |
| `assigned_this_region` | integer ≥ 0 | Rows with `region_id` = the requested region. |
| `unassigned_placed` | integer ≥ 0 | Rows with `region_id = null` and stored geometry. |
| `unassigned_unplaced` | integer ≥ 0 | Rows with `region_id = null` and no geometry. |
| `events` | `WarningOut[]` | **Only** unassigned, placed overlay rows whose geometry does **not** intersect the requested region (i.e. absent from `warnings`). Max 100. Order: `valid_from` desc, then `source_record_id` asc. Every element has `region_id = null`. |
| `events_truncated` | boolean | `true` when the 100 cap clipped `events`. |
| `note` | string | Fixed C-09 text naming the unassigned count and "absence of data is not an all-clear". |

Invariants:

- `assigned_this_region + unassigned_placed + unassigned_unplaced ≤ total`
  (the remainder are assigned to other regions).
- `overlay.events` and `warnings` are disjoint by `id`.
- An unassigned event that geometrically intersects the region appears in
  `warnings` (geometry match) and **not** in `overlay.events`.

### 3.3 Coverage entry

For overlay providers, `ProviderCoverageOut.open_warnings` is the number of
overlay rows **assigned to the requested region**. National providers keep the
provider-wide count. No field is added or removed; `national` remains `false`
for overlays and `coverage_state` still excludes overlays from the national
aggregate (`coverage.py:14-15, 57`; `integrations/warnings/routes.py:245-247`).

## 4. Consumer obligations

1. A `Point` row MUST render as a marker at its coordinates, labelled as a
   provider point location. It MUST NOT render as `AREA UNKNOWN`, "area
   unknown", "location unknown", a polygon, or a buffered circle.
2. `overlay.events` MUST be shown as global overlay context, never as this
   region's warnings and never counted in the region's national coverage.
3. A response with zero regional warnings and a non-zero overlay population
   MUST state the overlay count; it MUST NOT render an all-clear (C-09).
4. Map and accessible list MUST show the same records; an unplaced event
   (`unassigned_unplaced`) is a count and a label, never a marker at a guessed
   location.

## 5. Overlay events are context, never an automatic trigger

1. Overlay providers (currently `gdacs`) are **excluded from automatic case
   correlation and from the automatic priority inputs**. A national CAP or
   official meteorological warning is unchanged and remains a valid trigger
   (`specs/04` P1-10).
2. A human may open a manual investigation from an overlay event through the
   existing `POST /api/v1/cases`. No new endpoint, no new request field: the
   payload stays `region_id`, `demand_id?`, `alert_id?`, `reason`
   (`openapi.yaml:1633-1640`).
3. The server derives the link relationship: an attached overlay alert is
   `OFFICIAL_CONTEXT`, never `TRIGGER`; a national alert keeps `TRIGGER`.
   Clients MUST NOT send or infer a relationship.
4. An overlay alert with `region_id = null` MAY be attached to a manual case in
   a region the caller is scoped to. The warning's own `region_id` MUST stay
   `null`; the human's region choice belongs to the case and the audit row.
   A **national** alert from another region or mode remains `422`.
5. The action sets no priority, eligibility, compliance or owner. The resulting
   case scores exactly as the same manual case without the alert link.
6. `CaseDetail` SHOULD expose the linked warnings read-only
   (`linked_alerts[]`: `id`, `provider`, `source_record_id`, `headline`,
   `alert_type`, `relationship`, `region_id`). This is a read projection of
   `OpportunityAlert`; no `source_warning_id` column is added.

## 6. Region geometry (not a wire-format change)

The seeded operational polygons are widened by a measured outward offset
(`ST_Buffer(...,0.75)` + `ST_SimplifyPreserveTopology(...,0.15)`, ADR-0018 §7).
This does **not** change any request or response shape:

- region `id`, `code`, `name`, `level`, `timezone`, `mode`, `active` are
  unchanged; only the `geometry` GeoJSON coordinates differ;
- `geometry_note` still says the geometry is a broad operational approximation,
  never a legal boundary;
- scope and access are keyed by region code, never derived from geometry;
- a point's `region_id` is assigned at ingestion, and a monitoring point's
  `region_id` is seed-owned and never derived from geometry.

## 7. Not in scope of this note

- Adding fields to the normalized adapter record (`weather-warning.schema.json`
  already permits a `Point` object under `area_geojson`; no producer field is
  added).
- Any new endpoint, table, column, index or dependency.
- Overlay expiry notifications (`STALE_DATA`) — owner decision OD-4 in
  ADR-0018 §11, still open.
