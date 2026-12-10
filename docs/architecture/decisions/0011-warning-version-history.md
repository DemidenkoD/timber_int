# ADR-0011 — Warning Version History

**Status:** accepted · **Date:** 2026-12-06

**Accepted:** 2026-12-06 — implemented by migration `0003_rule_warning_schema`
(T1-02a, committed `baseline`); reviewer verdict APPROVE with no blocking
findings. Shipped names: constraint `uq_warning_versions_alert_id_version_no`,
indexes `ix_warning_versions_mode_alert_version` (`mode, alert_id, version_no`)
and `ix_warning_versions_mode_created_at` (`mode, created_at`).

**Scope:** `warnings` module (T1-08), `weather_alerts` schema. Resolves the open AC-04 history question left by T1-02. Related: AC-03, AC-04, BR-07, BR-09, C-04, C-08, C-09.

## Context

- **AC-04** requires that when a provider revises, cancels or expires a warning linked to a case, "the current warning status updates, **prior versions remain in history**, the case is not silently deleted, and an audit entry records the change."
- **BR-07** requires dedup on a stable business key and that "withdrawn/expired warnings update the linked case status context but do not erase investigation history". `specs/03` §2.3 says `WeatherAlert` must "preserve original ID and history".
- **AC-03** requires idempotent re-ingestion: the same payload twice must not create duplicate alerts.
- **BR-09/C-13** require audit separation; **C-04** requires live/replay isolation; **C-08** requires provenance on external records.
- **Current schema:** `weather_alerts` holds exactly one row per `(mode, provider, source_record_id)` and `(mode, dedup_key)`; ingestion upserts it in place. `raw_json` is overwritten on every upsert. `ingestion_runs` records counts and status only, never payloads.
- **Mismatch found while deciding:** `specs/07` §5.3 and `docs/contracts/weather-warning.schema.json` allow a warning without `expires` (`valid_to = null`, displayed `UNKNOWN`), but `weather_alerts.valid_to` is `NOT NULL` with `CHECK (valid_to > valid_from)`, and the adapter type already permits `None`. The only way to persist today is to invent an expiry, which violates C-09 and C-16.

## Decision

**Keep `weather_alerts` as the current-state row and add one append-only `warning_versions` table.** The existing row and its unique keys stay; history is a second table, not a second row per revision.

### 1. `warning_versions`

| Column | Type | Rule |
|---|---|---|
| `id` | uuid PK | |
| `mode` | mode enum | `LIVE`/`REPLAY`, indexed with `alert_id`. |
| `alert_id` | uuid FK `weather_alerts` RESTRICT | |
| `version_no` | smallint | 1 on first insert, `+1` per material change. |
| `change_type` | varchar(16) | `CREATED`, `UPDATED`, `CANCELLED`, `EXPIRED`. |
| `status` | warning-status enum | Status *after* the change. |
| `severity`, `urgency`, `certainty` | varchar(32) null | Provider vocabulary, unchanged. |
| `headline` | varchar(512) | Snapshot. |
| `description` | text null | Snapshot; this is the text a reader needs from an old version. |
| `area_geojson` | jsonb null | Snapshot; `null` is `PARTIAL` area, not global coverage. |
| `valid_from`, `valid_to` | timestamptz | `valid_to` nullable = expiry `UNKNOWN`. |
| `fetched_at` | timestamptz | When the version's source payload was fetched. |
| `ingestion_run_id` | uuid FK `ingestion_runs` null | Null for the clock-driven `EXPIRED` sweep. |
| `changed_fields` | jsonb | Array of column names; empty on `CREATED`. |
| `created_at` | timestamptz | Default `now()`. |

Constraints: `UNIQUE (alert_id, version_no)` (shipped name `uq_warning_versions_alert_id_version_no`), `version_no >= 1`, `change_type` CHECK, `valid_to IS NULL OR valid_to > valid_from`. Indexes: `(mode, alert_id, version_no)` (shipped `ix_warning_versions_mode_alert_version`) and `(mode, created_at)` (shipped `ix_warning_versions_mode_created_at`).

### 2. Materiality — when a version row is written

A version row is written **only when a normalized domain field changes**: `status`, `severity`, `urgency`, `certainty`, `headline`, `description`, `area_geojson`, `valid_from`, `valid_to`. A new `fetched_at`, `ingestion_run_id` or byte-identical re-fetch is **not** a change (AC-03). The alert row and the version row are written in one transaction, so the alert always equals its highest `version_no`.

### 3. Lifecycle

| Event | Alert row | Version row | Audit |
|---|---|---|---|
| First observation | insert with the provider's status (normally `ACTIVE`) | `CREATED`, v1 | `SYSTEM`, `warning.ingested` |
| Provider revision | update in place, `status = UPDATED` | `UPDATED`, v+1 | `SYSTEM`, `warning.updated` |
| Provider cancellation | update, `status = CANCELLED` | `CANCELLED`, v+1 | `SYSTEM`, `warning.cancelled` |
| `valid_to` passes the reference instant | update, `status = EXPIRED` | `EXPIRED`, v+1 | `SYSTEM`, `warning.expired` |
| Same payload again | unchanged | none | none |

`CANCELLED` and `EXPIRED` are terminal; `UPDATED` stays in force. A later provider revision after cancellation is recorded as `UPDATED` with the provider's status and never silently resurrects the case. Linked cases are untouched: cancellation changes case context only (BR-07, §5 of `specs/03`).

### 4. Expiry is materialized, not derived at read time

`EXPIRED` is written by a bounded lifecycle sweep that runs on the same schedule path as ingestion, comparing `valid_to` with the reference clock (scenario clock in `REPLAY`). S1 exercises explicit upgrade + cancellation; S2 exercises natural expiry at T+36 h. Deriving expiry at read time would leave `status` stale, break status filters, and leave no audit entry, which AC-04 requires.

### 5. Audit and access

Each version writes exactly one `AuditLog` row (`entity_type = 'weather_alert'`, `entity_id = alert_id`, `before`/`after` = status and severity summary, `actor_type = SYSTEM`). Warning history is *not* stored only in `AuditLog` because (a) audit inspection is a scoped administration capability (P1-15/P1-17; `GET /admin/audit` was admin-only and is manager- and specialist-scoped only from ADR-0017 §4) while specialists need the timeline on a case under ordinary case RBAC (P1-13), and (b) audit has its own retention and redaction shape (PD-07) and is not validated against the warning contract. The case view reads versions through the `warnings` service under normal case RBAC and region scope.

### 6. Live/replay isolation

`warning_versions` carries `mode`; every query is mode-scoped; no cross-mode join. Replay reset deletes `warning_versions` (`REPLAY`) before `weather_alerts` (`REPLAY`) because the FK is `RESTRICT`. `LIVE` rows are never touched by reset.

### 7. Schema fix bundled with this decision

`weather_alerts.valid_to` becomes nullable, with `CHECK (valid_to IS NULL OR valid_to > valid_from)`, so an unknown expiry is persisted as `null` and rendered `UNKNOWN` (C-09). `valid_from` stays `NOT NULL`; the contract's nullable `valid_from` is left as-is and raised as a separate open item for T1-08 rather than changed silently.

## Migration shape (Alembic, not written here)

1. Revision id `0003_…`, `down_revision` = current head (after T1-04's `0002_*`). Name via the existing `op.f()` convention.
2. `upgrade()`: `create_table("warning_versions", …)` with PK, FK `weather_alerts(id) ON DELETE RESTRICT`, FK `ingestion_runs(id)`, the unique constraint, the two indexes and the CHECKs; then `alter_column("weather_alerts", "valid_to", nullable=True)` and replace `ck_weather_alerts_valid_range` with the nullable form (`drop_constraint` + `create_check_constraint`).
3. No data backfill: a revision is written on the next material change; existing rows need only the relaxed CHECK. Volume is negligible (S1 writes 3 rows: created, updated, cancelled; S2 writes 2: created, expired).
4. `downgrade()`: `alter_column("weather_alerts", "valid_to", nullable=False)` first — it fails loudly if any unknown expiry exists rather than deleting rows or inventing one — then restore the original CHECK and `drop_table("warning_versions")`.
5. **Sequencing:** ADR-0010 also alters `weather_alerts`. To avoid two parallel migration heads or two agents editing one table, author **one** schema migration for both ADRs in a single backend-owned task before T1-08 and T1-09 start (the migration head is orchestrator-owned). The step order inside that migration is irrelevant as long as `rule_thresholds` is created before `weather_alerts.threshold_id` is added.

## Consequences

Positive: AC-04 becomes directly testable and queryable; the timeline no longer depends on the scoped audit read surface; alert upserts stay simple and idempotent; the unknown-expiry gap is closed; no new service, no measurable footprint (tiny table).

Negative: ingestion must diff before writing, so a missed diff silently loses a version (mitigate with a "alert row equals highest version" invariant test); descriptions and polygons are duplicated per version (bounded, small); the `RESTRICT` FK forces a defined replay-reset order; one extra table and one column relaxation require orchestration with ADR-0010.

Mitigations: single-transaction write, invariant test, `changed_fields` for UI diffs, ordered reset, one combined migration.

## Alternatives

- **Current row plus `AuditLog.before/after` only:** no new table, but history is only readable through the audit surface (admin-only before ADR-0017 §4, region-scoped after), is not contract-shaped, and is coupled to audit retention and redaction. Rejected despite being the smallest DDL.
- **Insert a new `weather_alerts` row per revision and relax the unique key:** breaks the current-state queries, the dedup guarantee (AC-03) and `opportunity_alerts` linkage. Rejected.
- **Event-sourced alerts (no current row):** all reads recompute from a version chain; disproportionate change to existing queries and the ERD.
- **`history jsonb` array on `weather_alerts`:** unbounded row growth, no per-version index, rewrites a widely read row on every update. Rejected.
- **Derive expiry at read time, no `EXPIRED` version:** fewer writes, but status filters, notifications and audit would disagree with the data.
- **Separate live and replay history tables:** rejected per ADR-0004 (one schema, one mode column).

## Verification

- AC-04: revise → cancel produces v2/v3 with `changed_fields`; a separate warning expiring on the clock produces v2 (`EXPIRED`); each writes one audit row and leaves the case and its history intact.
- AC-03: identical payload twice writes no second version and no second alert.
- AC-09/C-04: replay reset removes only `REPLAY` versions; a `LIVE` timeline never shows a replay entry.
- C-09: a warning with no provider expiry persists `valid_to = null` and renders `UNKNOWN`, not "expires now" or "active forever".
- Invariant test: latest `warning_versions` row for an alert equals the `weather_alerts` row on the snapshotted fields.
