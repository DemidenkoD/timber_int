# ADR-0010 — Rule Threshold Configuration and Versioning

**Status:** accepted · **Date:** 2026-12-06

**Accepted:** 2026-12-06 — implemented by migration `0003_rule_warning_schema`
(T1-02a, committed `baseline`, review hardening `baseline`); reviewer verdict
APPROVE with no blocking findings. Constraint corrected to the shipped key
`UNIQUE (mode, region_id, rule_id, version)` — thresholds are per region
(§1–§2), so two regions reuse a stable `rule_id` with independent version
chains; the pre-implementation wording `UNIQUE (mode, rule_id, version)` was
wrong and is superseded.

**Amended 2026-12-06 (T1-26, `baseline`):** the owner approved one additional
seed rule, `GULF-GUST-01` (`LAT-GULF`, `LIVE` only). No existing threshold row,
version or `effective_from` was changed; the catalogue stays append-only (§Seed
rows).

**Scope:** `rules` module (T1-09), admin thresholds (P1-15), `weather_alerts` provenance. Resolves the open T1-02 → T1-09 schema question. Related: AC-03, AC-17, BR-01, BR-07, C-04, C-18.

## Context

- **P1-06** requires per-region configurable thresholds for wind speed, gusts (km/h), precipitation accumulation over a window (mm), severe weather codes and an optional compound rule.
- **P1-15** requires an administrator to manage "rule thresholds and versions"; **P1-06** requires every internal alert to store rule ID, threshold version, evaluated values, point and validity.
- **AC-03** requires that two ingestions of the same data produce exactly one internal alert. **AC-17** requires reset + rerun of a scenario to produce the same alerts, rules and cases in the same order. **P1-16** requires identical rule behaviour in `LIVE` and `REPLAY`.
- **§7 of `specs/03`** already fixes the internal-alert business key as `sha256(rule_id | point_id | interval_start_utc | severity)`.
- **C-18**: no extra service and no heavyweight runtime; PostgreSQL is the only stateful component.
- **Constraint from what shipped:** internal alerts must persist as `weather_alerts` rows because `opportunity_alerts.alert_id` references that table and `specs/03` §2.3 defines no separate internal-alert entity. `weather_alerts` currently has no rule provenance columns. T1-09 is blocked on this gap.

## Decision

**Store thresholds in PostgreSQL, not in a code constant or env var, and version them append-only.** Seeded rows are loaded from a checked-in fixture, but the fixture is the *source of seed rows*, never the runtime source of truth: P1-15 needs edits without a redeploy, and a rule rationale must point at an immutable row.

### 1. `rule_thresholds` (one new table)

| Column | Type | Rule |
|---|---|---|
| `id` | uuid PK | Referenced by alerts as `threshold_id`. |
| `mode` | mode enum (VARCHAR(32) + CHECK) | `LIVE`/`REPLAY`, per ADR-0004. |
| `region_id` | uuid FK `regions` RESTRICT | Threshold is per region, not per point. |
| `rule_id` | varchar(64) | Stable code, e.g. `SEA-GUST-01`. |
| `version` | smallint | Starts at 1, increments within one `(mode, region_id, rule_id)` chain. |
| `metric` | varchar(32) | `WIND_SPEED`, `WIND_GUST`, `PRECIP_ACCUM`, `WEATHER_CODE`, `COMPOUND`. |
| `comparator` | varchar(8) null | `GTE`, `LTE`, `IN`; `IN` only for `WEATHER_CODE`, null only for `COMPOUND`. |
| `threshold_value` | numeric(8,2) null | Null for `COMPOUND` and `WEATHER_CODE`; `>= 0` when present. |
| `window_hours` | smallint | 1 for hourly wind/gust/code, 24 for accumulation; `BETWEEN 1 AND 72`. |
| `weather_codes` | jsonb, default `[]` | Non-empty only for `WEATHER_CODE`. |
| `all_of_rule_ids` | jsonb, default `[]` | Non-empty only for `COMPOUND`; every referenced rule must fire on the same point and interval. |
| `severity` | varchar(16) | `LOW`, `MEDIUM`, `HIGH`, `EXTREME` (internal scale). |
| `enabled` | boolean | Disabling is a new version, never a delete. |
| `effective_from` | timestamptz | UTC. |
| `created_by` | uuid FK `users` null | Null for seeded rows. |
| `created_at` | timestamptz | Default `now()`. |
| `note` | text null | Admin justification. |

Constraints: `UNIQUE (mode, region_id, rule_id, version)` (shipped name `uq_rule_thresholds_mode_region_rule_id_version`), `version >= 1`, metric/severity/comparator CHECKs, and an "all-or-none" CHECK that binds `COMPOUND` to `all_of_rule_ids` and non-`COMPOUND` to `threshold_value + comparator`. Indexes `(mode)` (`ix_rule_thresholds_mode`) and `(mode, region_id, rule_id)` (`ix_rule_thresholds_mode_region_rule`).

### 2. Append-only versioning and effective selection

- A row is **never updated or deleted**. An admin edit inserts `version + 1` with a new `effective_from`; disabling inserts a version with `enabled = false`. Deletion happens only through a reset path, never through the API: the REPLAY-only reset purge of REPLAY rows (ADR-0017 §2) and the pre-existing seed-reset exemption for the deterministic seed-owned rows below. Neither can delete an admin-created row. A `LIVE` row is never removed by a replay reset.
- The version in force is the highest `version` whose `effective_from <= reference_instant`:
  `SELECT DISTINCT ON (rule_id) … WHERE mode = :mode AND region_id = :region AND effective_from <= :as_of ORDER BY rule_id, version DESC`,
  then `enabled` is applied to the selected row. `enabled` must **not** be a filter inside the
  `DISTINCT ON` query: that would resurrect the previous enabled version and make a disable
  ineffective (a disabled newest version means the rule is not in force, not that v-1 applies).
  Implemented in `app/rules/thresholds.py`; ranked-then-filtered is the binding reading of this section.
- `:as_of` is the scenario clock in `REPLAY` and wall-clock now in `LIVE` (there is no separate clock).
- No `effective_to` column: closing intervals by update would mutate the record that an old alert's rationale points at. Withdrawing a scheduled change means inserting a version that restores the previous values.

### 3. Mode scoping

Threshold rows exist per mode so an admin editing `LIVE` thresholds cannot change a `REPLAY` rerun (AC-17). `REPLAY` rows are seed-owned and the admin API rejects mutations on them; `LIVE` rows are admin-editable. Duplication is **3 extra rows** with the minimal seed — the `REPLAY` twins of the three national rules; `GULF-GUST-01` deliberately has no twin (§Seed rows) — and stays below ~40 with a full five-region rule set.

### 4. Alert provenance (`weather_alerts` additions)

Add `alert_kind` (`INTERNAL` | `OFFICIAL`), `point_id` FK `monitoring_points`, `rule_id`, `threshold_id` FK `rule_thresholds` (RESTRICT), `threshold_version` smallint, `rule_facts` jsonb. A CHECK enforces all-or-none provenance so an alert can never be half official and half rule-derived (BR-01). `rule_facts` holds the evaluated values, window bounds and matched metric; the human-readable rationale is a fixed template rendered into `headline`/`description` (C-01, no generated text). `threshold_id` pins the exact row used; `threshold_value` is not duplicated so there is one source of truth.

An internal row reuses the official-row provenance columns rather than adding parallel ones: `provider = 'internal-rules'`, `source_record_id = null`, `fetched_at` = `fetched_at` of the forecast row that supplied the extreme value, `ingestion_run_id` = that forecast's ingestion run. This keeps C-08 satisfied without a fabricated provider identity.

### 5. Unit of an internal alert

One alert per `(rule, point, merged interval)`; consecutive hours where the same rule fires are merged into one validity range. Cross-rule coincidence is a **read-model union** (two alerts sharing a point/window), not a third entity — this keeps the §7 key of `specs/03` valid unchanged. A merge or revision that changes `interval_start_utc` or `severity` produces a new key: the previous row is retained and marked `CANCELLED` (superseded), never overwritten or deleted, and the linked case keeps its history (BR-07).

### 6. Coverage and authorization

- A region with no enabled threshold version reports `RULE COVERAGE: NONE`; it is never rendered as "no hazard" (C-09, BR-08).
- `PUT /admin/thresholds` requires `ADMIN` and writes an `AuditLog` row (`actor_type = USER`, action `rule_threshold.created`, `before`/`after` = version payload). Rule evaluation writes `actor_type = SYSTEM`.

## Consequences

Positive: admin changes need no deploy; every alert resolves to an immutable, auditable row; deterministic per mode; one extra small table on the existing database (C-18 respected); no new runtime component.

Negative: `weather_alerts` widens (nullable columns plus `alert_kind`, no table rewrite); two migrations touch the same table as the warning-history work (ADR-0011), so the head must be sequenced by the orchestrator; append-only means "undo" is another version, not an edit; an admin can leave a future-dated version that must be superseded rather than cancelled.

Mitigations: a single schema migration authored by one agent (see ADR-0011 §Migration sequencing); admin API returns current version plus history; CHECK constraints prevent mixed provenance; seeds are idempotent on `(mode, region_id, rule_id, version)`.

## Seed rows (S1, S2)

One row per rule per mode, `version = 1`, `effective_from = 2026-01-01T00:00:00Z`, `created_by = null` — except `GULF-GUST-01`, which exists in `LIVE` only.

| `rule_id` | Region | metric | comparator | value | window | severity |
|---|---|---|---|---|---|---|
| `SEA-GUST-01` | `SEA-ISL` | `WIND_GUST` | `GTE` | 90.00 | 1 h | `HIGH` |
| `SEA-RAIN-01` | `SEA-ISL` | `PRECIP_ACCUM` | `GTE` | 100.00 | 24 h | `HIGH` |
| `SAM-RAIN-01` | `SAM-AMZ` | `PRECIP_ACCUM` | `GTE` | 120.00 | 24 h | `HIGH` |
| `GULF-GUST-01` | `LAT-GULF` | `WIND_GUST` | `GTE` | 63.00 | 1 h | `MEDIUM` |

**4 `LIVE` + 3 `REPLAY` = 7 rows.** The three national rules are seeded in both
modes. `GULF-GUST-01` is `LIVE`-only by owner decision (2026-12-06) and has no
`REPLAY` twin, so the S1/S2 expected rule sets are unchanged (AC-17, P1-16). The
catalogue still matches `specs/11` §2–§3 for the scenarios (S1 gusts to 120 km/h
and 180 mm/24 h; S2 150 mm/24 h) and adds the Gulf advisory for the live demo
only. `IND-WGH` and `CHN-YUN` intentionally have no rule and therefore report
`RULE COVERAGE: NONE` in both modes; `LAT-GULF` reports `OK` in `LIVE` and still
`NONE` in `REPLAY`, because coverage is resolved per region **and** mode (§3).
No weather-code or compound rule is seeded; `WIND_SPEED`/`WEATHER_CODE`/`COMPOUND`
remain supported by the schema for admin-created rows.

`GULF-GUST-01` justification: 34 kn (62.968 km/h) is the lower bound of the
tropical-storm band — the lowest tropical-cyclone intensity threshold — and the
value is rounded **up** to 63.00 km/h so the rule never fires below the true
34 kn boundary (`GTE 63.00` ≡ at least 34.017 kn). It is not tuned to the demo
reading; the boundary proof shipped with it is 79.2 km/h fires and 62.9 km/h does
not. `MEDIUM` marks an operational advisory below the storm-force `HIGH`
bands used by `SEA-GUST-01` (90 km/h). The fixture's `note` carries this text and
the seed persists it in `rule_thresholds.note`, so the rationale is visible on
the immutable row. It is a forecast-derived internal alert, never an official
warning, and it changes no rule logic: the same deterministic threshold, merge
and correlation path applies.

**Append-only compliance.** `baseline` adds one record to the fixture and edits no
existing record: the three national rules keep `version = 1` and
`effective_from = 2026-01-01T00:00:00Z` in both modes, the seed is idempotent on
`(mode, region_code, rule_id, version)`, and an already-seeded database receives
only the new Gulf row. No `LIVE` row was edited or deleted and no `REPLAY` row
was added, so replay determinism (AC-17) is preserved. This is a new catalogue
row, not a version bump of an existing chain.

**Owner decision for `specs/12` (spec lane).** Record one entry — next free
`D-` number, e.g. **D-58** if ADR-0018 consumes D-55…D-57 — reading:

> `GULF-GUST-01` seed rule (owner, 2026-12-06): add one `LIVE`-only internal rule
> for `LAT-GULF` — `WIND_GUST GTE 63.00 km/h` (34 kn, rounded up), 1 h window,
> `MEDIUM` — to the append-only threshold catalogue. No `REPLAY` twin, so the
> S1/S2 expected rule sets are unchanged. `LAT-GULF` reports
> `RULE COVERAGE: OK` in `LIVE` and `NONE` in `REPLAY`; `IND-WGH`/`CHN-YUN`
> remain `NONE`. No existing threshold row, version or `effective_from`
> changed.

This ADR records the design consequence only; `docs/specs/` is the spec lane's
to update.

## Alternatives

- **JSON/code constant only:** no admin edit without redeploy (fails P1-15) and no runtime version identity to cite from an alert. Rejected.
- **Environment variables:** not per region, not versioned, not auditable. Rejected.
- **Update-in-place rows with `effective_to`:** simpler "current" query, but mutating the row an old alert cites weakens the rationale and creates audit noise. Rejected.
- **Global (mode-agnostic) thresholds with a snapshot on each alert:** half the rows, but an admin edit would silently change a `REPLAY` rerun (AC-17). Rejected.
- **Per-point thresholds:** not required by P1-06; 30× the rows. Rejected.
- **`thresholds jsonb` column on `regions`:** no per-rule version, severity or audit trail. Rejected.
- **Rules-as-code DSL with DB override:** more machinery than a 4 GB host and a five-region demo needs.

## Verification

- AC-03: double ingestion of the same forecast yields one alert, one row per `(mode, dedup_key)`.
- AC-17: reset + rerun reproduces identical alerts and rule IDs; a `LIVE` threshold edit does not change a `REPLAY` result.
- AC-09/P1-15: non-admin `PUT` returns `403`; every accepted edit writes an audit row and returns the new version.
- Alert rationale resolves `threshold_id` to the exact row; disabling a rule leaves prior alerts explainable.
- A region without an effective rule shows `RULE COVERAGE: NONE` in the API and
  UI; after the Gulf addition that is `IND-WGH` and `CHN-YUN` in both modes, and
  `LAT-GULF` in `REPLAY` only.
