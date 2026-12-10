# ADR-0020 — Global Species Stockpile, Five-State Case Lifecycle and a Role-Gated Change Log

**Status:** proposed (owner decisions **D-89…D-99** locked 2026-12-09 and
recorded in `specs/12` §1; **G2 re-acceptance pending**). **Amended
2026-12-09:** the destructive demand retirement is split into migration
`0011`; see §12. This ADR is the design basis for migrations `0010`
(expand/backfill) and `0011` (demand retirement), the stockpile module, the
case lifecycle rewrite, the change-log read and the v0.3.0 contract freeze.
`specs/03`, `04`, `06`, `08`, `10` and `12` are T1-67's to align; at
2026-12-09 the working tree already has a partial rewrite of `03`/`04`/`12`,
while `06`/`08`/`10` still describe the removed ledger. This ADR does not
edit any spec (§10.2 lists the delta).

**Basis:** `specs/00` C-04, C-05, C-06, C-08, C-09, C-13, C-16, C-18;
`specs/03` §2.2, §2.4, §4 (BR-04, BR-06, BR-09, BR-11, BR-12), §5, §5.1, §6,
§7, §8, §9; `specs/04` P1-09, P1-10, P1-11, P1-13, P1-16, P1-17;
`specs/06` §2/NFR-01…NFR-09; `specs/08` §2-§5; `specs/10` AC-05, AC-09, AC-20,
AC-21, AC-24…AC-28; `specs/12` D-17, D-34, D-35, D-39, D-44, D-48, D-49, D-50,
D-52, D-54, D-59, D-60, D-63, D-64, D-65, D-76, D-85, D-89…D-99, OD-19, OD-23;
ADR-0004, ADR-0010, ADR-0013, ADR-0014, ADR-0017, ADR-0018, ADR-0019.
Contract read at `docs/contracts/openapi.yaml` **v0.2.0** (66 paths / 76
operations / 195 schemas). Code read at the working tree on 2026-12-09; `src/`
is untouched by this task.

**Scope:** migration `0010` (design only — T1-68 writes it) plus the
`0011` demand retirement it defers to T1-71; contract
`v0.2.0 → v0.3.0` (4 paths and 5 operations removed, 5 paths and 6 operations
added, 15 schemas removed, 17 added); field changes on existing case, export,
overview, workspace and alert-detail schemas. No new module boundary, service,
container, worker job, dependency or AI call; the modular monolith and the
4 GB ceiling (C-18, ADR-0008) are unchanged.

**Numbering:** D-89…D-99 are owner decisions; this ADR does not renumber them.
`specs/12` currently joins D-97, D-98 and D-99 with literal `\n` escapes inside
one table row (see §10.2) — that is a formatting defect for T1-67, not a
decision gap.

---

## 1. Context

### 1.1 What the owner changed

The v0.2 product was alert-first with an **endless per-species order ledger**
(`ProcurementDemand`, D-62/BR-12) and cases matched against order rows. The v0.3
brief replaces the ledger with a **single global stockpile per species** (D-89),
adds **stock consumption** as an audited movement (D-90), collapses the
**twelve-status** case lifecycle into **five** (D-91), reseeds a geographically
spread case set (D-92/D-95), adds an optional **historical map layer** for
`FAILED`/`CLOSED` (D-96), a **`FAILED` transition** for specialists (D-97), an
explicit **transport confirmation** (D-98), preserves legacy `CLOSED` rows
(D-99), and turns the audit stream into a **role-gated change log** in the Cases
and Stockpile section footers (D-94). D-93 requires one order concept: the
demand operations are removed from the contract, not decorated as deprecated
aliases.

### 1.2 What the code and contract looked like before v0.3

| Area | Pre-v0.3 shape | Evidence |
|---|---|---|
| Orders | `procurement_demands` with `scope`/`period`/`period_start`, a regional/global split and derived `received`/`potential`/`remaining`; `/demands`, `/demands/{id}`, `/regions/{id}/demands`, `/overview/orders`. | `models/demand.py:85-140`; `contract` paths at v0.2.0 |
| Case volume | `case_species_lines.demand_id` (nullable) and `opportunity_demands` linked a case to one or more order rows; uniqueness was `(opportunity_id, species_id, demand_id)`. | `models/cases.py:208-250` |
| Statuses | Twelve values on a non-native enum (a `CHECK` constraint named `opportunity_status`). | `models/enums.py:116-128`; `migrations/versions/0001_initial_schema.py:370-388` |
| Terminal set | Seven backend copies and one frontend copy of "terminal": `correlation/service.py`, `demand/progress.py`, `correlation/species_lines.py` (alias), `export/service.py`, `seed/coverage.py`, `seed/replay_cases.py`, `shortlist/service.py`, `src/frontend/src/cases/workflow.ts`. | graft `TERMINAL` sweep, 2026-12-09 |
| Export buckets | Seven buckets with `_DEFAULT_REGION_BUCKET = "IN_PROGRESS"`, so a status missing from the map falls through to `IN_PROGRESS`. | `export/service.py:68-79` |
| Priority | Component key `DEMAND_PRIORITY`, source `PROCUREMENT_DEMAND`, weight column `priority_weight_versions.demand_priority_weight`; `formula_version = priority-v1`. | `priority/schemas.py:26-27`; `priority/weights.py:32-99`; `priority/scoring.py:383-407` |
| Dedup | `dedup_key_for(mode, region_id, trigger_group, species_id, demand_id)` and `case_key_for(..., demand_id, ...)`; the display `reference` (D-81) already exists. | `correlation/rules.py:166-199` |
| Case location | No case point; map used a synthetic centroid offset. | `models/cases.py`; D-95 |
| Change log | Audit readable through `/admin/audit` with D-52 role scoping; no section-scoped, global stream. | D-52, D-94 |
| Contract | 66 paths / 76 operations / 195 schemas, `info.version: 0.2.0`. | `openapi.yaml` |

### 1.3 Invariants that must not move

- **C-04** one `mode` per table and query; the stockpile is `(mode, species)`,
  never a shared LIVE/REPLAY row. There is no cross-mode aggregate.
- **C-05** the compliance hard gate is not weakened: it moves from
  `COMPLIANCE_REVIEW → APPROVED` to `IN_PROGRESS → IN_TRANSPORT` and keeps
  blocking on missing, expired or `UNKNOWN` mandatory evidence.
- **C-06** every stockpile, movement, change-log and case read is
  server-authorized; hiding a footer button is convenience, never
  authorization.
- **C-08** derived quantities are computed at read time from immutable facts
  (lines, movements); no stored `in_stock` counter exists to drift.
- **C-09** a zero is a number, `UNKNOWN` is a state: surplus is a negative
  `to_acquire_m3`, a missing stockpile row is `NO_STOCKPILE_ROW`, an
  unattributable closed volume is disclosed, and a failed historical read is
  `FAILED`/`UNKNOWN`, never an empty all-clear.
- **C-13** user stock edits, system derivations and AI output stay distinct
  audit event types; the change log reads `AuditLog` and never writes it.
- **C-16** no invented data: no invented target, no invented confirmation, no
  clamped stock, no guessed species attribution, no fabricated status.
- **C-18** the addition is two small tables, two nullable columns, one index
  and one read endpoint — no new process.

---

## 2. Decision — one global stockpile per `(mode, species)` (D-89)

### 2.1 Key and storage

```
species_stockpiles(
  id uuid pk,
  mode varchar(8) not null,          -- LIVE | REPLAY, C-04
  species_id uuid not null fk timber_species,
  desired_m3 numeric(14,3) not null default 0 check (desired_m3 >= 0),
  created_at timestamptz not null,
  updated_at timestamptz not null,
  unique (mode, species_id),
  unique (id, mode)                 -- parent key for the movement's composite FK
)
```

- **Exactly one row per `(mode, species_id)`.** There is no `region_id`, no
  `period`, no `period_start`, no `status`, no `priority`, no `intended_use`
  and no `target_date`. A "regional stockpile" would be an allocation the model
  does not have, and a per-period row would recreate the ledger the owner
  removed.
- **One namespace per row.** `mode` is part of the unique key, so a REPLAY
  movement can never move LIVE stock and a LIVE read never sees a REPLAY row
  (C-04). `stockpile_movements.mode` must equal the parent row's `mode`; the
  service enforces it and the composite FK `(stockpile_id, mode)` makes it a
  storage invariant.
- **Rows are never deleted.** There is no delete operation. `DELETE
  /admin/species/{species_id}` is refused with `409` while a stockpile row (or a
  movement, or a case line) references the species, matching the existing
  delete guard.
- **Creation is explicit, never a read side effect.** The seed creates one row
  per species in both namespaces (D-92); `POST /admin/species` inserts the LIVE
  and REPLAY row with `desired_m3 = 0` in the same transaction as the species.
  A `GET` never upserts. A species without a row is a data defect: the priority
  component reports `NO_STOCKPILE_ROW` and the admin catalogue shows the gap
  rather than a silent zero.
- **`desired_m3` is the only stored quantity.** `in_stock_m3`,
  `on_the_road_m3`, `potential_m3` and `to_acquire_m3` are derived on every
  read and never persisted (C-08). A stored counter would need the same lock as
  the movements and could still drift from the lines.

### 2.2 Derivation

All sums are mode-scoped and computed by one function used by the global list,
the region list, the overview and the priority component:

```
in_stock_m3    = Σ acquired_volume_m3 of species lines on CLOSED cases
                 + single-species fallback acquired_volume_m3 (§2.3)
                 + Σ signed quantity_m3 of all movements of the stockpile
on_the_road_m3 = Σ expected_volume_m3 of species lines on IN_TRANSPORT cases
potential_m3   = Σ expected_volume_m3 of species lines on OPEN + IN_PROGRESS cases
to_acquire_m3  = desired_m3 − in_stock_m3 − on_the_road_m3
```

- **The movement term is added, not subtracted,** because `quantity_m3` is
  already signed: a `PRODUCTION_USE` is negative and therefore **reduces**
  stock, a `CORRECTION` is positive and **restores** it, so a consumption
  **raises** `to_acquire_m3`. Equivalently, subtract the magnitudes of the
  `PRODUCTION_USE` rows; the two readings agree only when the sign is carried
  into the sum.
- `potential_m3` **excludes** `IN_TRANSPORT`; that volume is already counted
  as on the road. `OPEN` and `IN_PROGRESS` are the only potential states.
- `to_acquire_m3` is **negative when there is a surplus** and is shown and
  summed exactly as computed. It is never clamped, never floored at zero and
  never persisted. A negative global total is a surplus, not an error.
- A null `expected_volume_m3`/`acquired_volume_m3` on a line contributes `0`
  to a sum; the value is `UNKNOWN` on the case detail and is never converted
  into a claim that the volume is zero. The stockpile row is a material
  quantity: a volume that was never stated is not a quantity. A planner who
  needs to see that a contributing case has an unstated volume drills into the
  case, where it renders `UNKNOWN` (C-09). This is a stated limitation, not a
  silent zero.
- The trigger for automatic correlation uses `to_acquire_m3 > 0` but does not
  reserve `potential_m3`: two trigger groups can each see the same gap and
  create a case (the existing one-case-per-trigger-group dedup). The stockpile
  is a target-versus-cover view, not a reservation ledger.

### 2.3 Volume source: species lines are authoritative

- **Primary rule.** A `CLOSED` case contributes, per species, the sum of its
  species lines' `acquired_volume_m3`.
- **Single-species fallback (manual close).** A `CLOSED` case with **no
  per-line acquired volume** but exactly one species line attributes its
  case-level `acquired_volume_m3` to that line's species. This is the manual
  close where the operator recorded only the case total; it is the fallback
  D-89 mentions.
- **Truly line-less legacy case.** A case with no species line at all has no
  species in v0.3 data — the demand link that used to encode it is dropped by
  migration `0011`. Migration `0010` materialises the only recoverable single
  species (from the pre-drop `case_species_lines.demand_id` /
  `opportunity_demands` link) as one line carrying the case total, and does so
  **before** `0011` removes those columns and tables. When zero or several
  species are recoverable it materialises nothing. A line-less `CLOSED` case
  with a non-null total therefore contributes to **no** stockpile row and is
  reported in `StockTotals.unattributed_closed_cases` /
  `unattributed_acquired_m3`, never guessed into a species (C-09, C-16).
- **Metric adjustment cannot desynchronise the derivation.** The close
  invariant is `case.acquired_volume_m3 = Σ lines.acquired_volume_m3` whenever
  lines exist. `POST /regions/{region_id}/cases/{case_id}/metric-adjustment`
  must therefore enforce the same invariant: a single-line case writes the
  corrected total through to the line atomically; a multi-line case must carry
  the per-line values and is `422 SPECIES_LINE_TOTAL_MISMATCH` when they do not
  sum to the corrected total. The case-level total remains the D-40 export
  authority, and the invariant makes the two representations equal at all
  times. A correction never edits a movement; stock corrections are reversing
  movements (D-90).

### 2.4 Movements (D-90)

```
stockpile_movements(
  id uuid pk,
  mode varchar(8) not null,
  stockpile_id uuid not null,
  quantity_m3 numeric(14,3) not null check (quantity_m3 <> 0),
  kind varchar(16) not null,          -- PRODUCTION_USE | CORRECTION
  reason text not null,
  note text null,
  reversal_of_id uuid null unique references stockpile_movements(id),
  actor_id uuid not null fk users,
  created_at timestamptz not null,
  foreign key (stockpile_id, mode) references species_stockpiles(id, mode)
)
```

- **Append-only.** `PATCH`/`DELETE` do not exist for a movement. A mistake is
  corrected by a new movement.
- **Signed, non-zero.** `quantity_m3 < 0` consumes, `> 0` adds, `0` is rejected
  by a database `CHECK` and by schema validation.
- **Precision.** `desired_m3` is `numeric(14,3)` (specs/03 §2.2);
  movement quantities use the same 3-decimal scale, so a reversal is exact.
- **`PRODUCTION_USE`** is a consumption: `quantity_m3 < 0` and
  `reversal_of_id IS NULL`.
- **`CORRECTION`** is a reversal: `reversal_of_id` is required, the target must
  be a `PRODUCTION_USE` in the same stockpile and mode, and
  `quantity_m3 = −target.quantity_m3`. The unique `reversal_of_id` makes a
  movement reversible **once**; the service rejects a reversal of a reversal
  (`CORRECTION_OF_CORRECTION`), so the history is a two-level tree, not a chain.
- **Required `reason`** (bounded, `minLength: 3`, `maxLength: 500`); `note` is
  optional. The actor and the mode clock provide the rest.
- **Negative floor is a locked service invariant, never a clamp.** The write
  takes `SELECT … FROM species_stockpiles WHERE id = :id AND mode = :mode FOR
  UPDATE`, recomputes `in_stock_m3` and rejects with `409
  INSUFFICIENT_STOCK` when the result would be negative. The lock serialises
  concurrent movements on the same row; no `CHECK` can express an aggregate
  floor, so the lock plus the same-transaction audit row is the mechanism. The
  boundary is inclusive: a movement that lands exactly on `0` succeeds, one
  that would land on `−0.001` is `409`.
- **RBAC is ADMIN or MANAGER, global, server-enforced.** A SPECIALIST is
  `403` on write and read-only on the rows. ADMIN is allowed (D-24: ADMIN has
  no implicit operational role, but D-90 names Manager/Admin explicitly for
  stock). `PATCH /stockpiles/{id}` (desired) is the same role set.
- **Audit in the same transaction.** `stock.desired_updated`,
  `stock.consumed` (negative `PRODUCTION_USE`) and `stock.corrected`
  (`CORRECTION`) are written with actor, before/after `in_stock_m3`, the
  movement id and the reason. A rolled-back movement writes no audit row and
  moves no stock. Append-only movement rows and append-only audit rows are
  separate records of the same act; neither is derived from the other.
- **REPLAY.** Movements are mode-scoped like every other domain write. In
  REPLAY they use the scenario clock and are deleted by a replay reset (they
  are scenario rows, not an audit exception); a REPLAY write without a
  configured scenario clock is `409 REPLAY_DISABLED`, matching the rest of the
  API.

### 2.5 Region visibility

- `GET /stockpiles` (global) returns the full row: species identity,
  `desired_m3` and the four derived quantities.
- `GET /regions/{region_id}/stockpiles` returns the **same species list** with
  `desired_m3` and species identity only. The region is an access scope, not a
  stock dimension: showing `in_stock_m3` or `to_acquire_m3` per region would
  imply an allocation that does not exist (D-89). The workspace and the alert
  impact block follow the same rule (`stock` / `matching_stock` rows carry
  species + `desired_m3`).
- `PATCH` and movements are global and role-checked only. A MANAGER with one
  region edits the global target; that is D-89's deliberate widening and is
  recorded as such, not an accidental hole.

---

## 3. Decision — five-state lifecycle (D-91, D-97, D-98, D-99)

### 3.1 States and edges

```mermaid
stateDiagram-v2
  [*] --> OPEN
  OPEN --> IN_PROGRESS: owner + logged contractor contact
  IN_PROGRESS --> IN_TRANSPORT: manager, reason, confirmation, C-05 review PASSED
  IN_PROGRESS --> FAILED: owner/specialist/manager, reason
  IN_TRANSPORT --> CLOSED: manager, acquired volume + effort
  FAILED --> [*]
  CLOSED --> [*]
```

| From | To | Roles | Required fields / guards |
|---|---|---|---|
| `OPEN` | `IN_PROGRESS` | SPECIALIST, MANAGER with region access | `owner_id` (omit = acting user; MANAGER may name an in-scope SPECIALIST/MANAGER; SPECIALIST self-assign only, else `422`); ≥1 logged `Communication` with a contractor; current `version` |
| `IN_PROGRESS` | `IN_TRANSPORT` | MANAGER, **actor ≠ case owner** (`forbid_owner`, `403` otherwise) | `reason`; `confirmation_reference` + `confirmed_at` (D-98); latest v1 review group **all `PASSED`** (C-05, D-59 tie rule); current `version` |
| `IN_PROGRESS` | `FAILED` | case owner, any SPECIALIST or MANAGER with region access | `reason` (mandatory); current `version`; `acquired_volume_m3` rejected |
| `IN_TRANSPORT` | `CLOSED` | MANAGER | `reason`; `acquired_volume_m3 > 0`; `effort_hours`; when lines exist, `Σ acquired lines = case total`; current `version` |

- `FAILED` and `CLOSED` are terminal and accept no transition (`409
  TERMINAL_CASE`). `IN_TRANSPORT` is **not** terminal: it is the confirmed
  acquisition waiting for the recorded close, which is why it is not a
  historical-map state (D-96 covers `FAILED` + `CLOSED` only).
- `ADMIN` alone is `403` on every operational edge (D-24). A multi-role
  account that also holds SPECIALIST or MANAGER may act.
- **`CLOSED` is not owner-forbidden.** Segregation of duties sits on the
  confirmation edge (D-98 explicitly requires `forbid_owner` there); the close
  is the recording of a confirmed acquisition and a second manager is not
  required. This is a deliberate split, flagged for owner confirmation.
- The `FORBIDDEN`/`ILLEGAL` split stays as in D-54: an existing but
  out-of-scope case is `403`; an unknown or other-mode id is `404`; a move not
  in the table is `409 ILLEGAL_TRANSITION`.
- Every edge writes one `case.transitioned` audit row with before/after, actor,
  request id and the reason. `IN_TRANSPORT` additionally records
  `confirmation_reference`/`confirmed_at` in the after snapshot.

### 3.2 C-05 moves to the transport edge; evidence closes there

- The compliance gate is evaluated when `IN_PROGRESS → IN_TRANSPORT` is
  attempted, against the **latest v1 review group** (every row at the case's
  maximum `review.created_at`, D-59). Missing/expired/`UNKNOWN` core evidence
  is `409 COMPLIANCE_INCOMPLETE` (with the blocking core codes) and nothing is
  written. A PASSED review is necessary but not sufficient: the confirmation
  fields, the manager actor and `forbid_owner` are also required.
- **Compliance evidence submission closes at `IN_TRANSPORT`** (specs/03 §6):
  `POST /cases/{id}/compliance` is `409 COMPLIANCE_CLOSED` once the case is
  `IN_TRANSPORT`, `FAILED` or `CLOSED`, so a later review cannot retroactively
  contradict a confirmed acquisition. Communications, documents and species
  lines keep their existing "non-terminal" rule (specs/03 §2.4) — the
  confirmation is not invalidated by a later logistics note, and the close
  payload may still set per-line acquired volumes. Case **notes** stay addable
  on a terminal case (D-76).
- "Returned for evidence" is a checklist state, not a case status: a `BLOCKED`
  review plus `IN_PROGRESS` is the returned condition, and re-submission is a
  new review row.

### 3.3 One status vocabulary source

A new `src/backend/app/cases/status.py` is the single source:

```python
STATUS_VALUES = (OPEN, IN_PROGRESS, IN_TRANSPORT, FAILED, CLOSED)
TERMINAL_STATUSES = frozenset({FAILED, CLOSED})
ONGOING_STATUSES  = frozenset({OPEN, IN_PROGRESS, IN_TRANSPORT})
EVIDENCE_OPEN_STATUSES = frozenset({OPEN, IN_PROGRESS})
def derive_outcome(case) -> ONGOING | SUCCESS | FAILED
```

The seven backend copies (`correlation/service.py`, `demand/progress.py`,
`correlation/species_lines.py`, `export/service.py`, `seed/coverage.py`,
`seed/replay_cases.py`, `shortlist/service.py`) and the frontend copy
(`src/frontend/src/cases/workflow.ts`) are deleted or re-exported from this
module; no second set may be added. The export bucket map switches on every one
of the five statuses explicitly and its default **raises**; the current
`_DEFAULT_REGION_BUCKET = "IN_PROGRESS"` fall-through is removed, so a `FAILED`
case can never be counted as ongoing.

### 3.4 Derived outcome (D-91, D-99)

| Status | `acquired_volume_m3` | Derived `outcome` |
|---|---|---|
| `OPEN`, `IN_PROGRESS`, `IN_TRANSPORT` | any | `ONGOING` |
| `CLOSED` | `> 0` | `SUCCESS` |
| `CLOSED` | `0` or null | `FAILED` |
| `FAILED` | any (always null) | `FAILED` |

D-99: a legacy `CLOSED` row with null or zero acquired volume is **not**
rewritten by the v0.3 status backfill (`0010`). It stays `CLOSED`,
contributes `0` to `in_stock_m3`, and its derived outcome is `FAILED`. No
historical state is fabricated and no closed-without-acquisition row is
silently reclassified.

### 3.5 Awaiting approval is derived from the latest review group

`awaiting_approval` = count of cases with `status = IN_PROGRESS` whose latest
review group contains a `PENDING` review.

- A submitted review is always `PENDING` (the decision is written only by the
  transition, D-49/contract), so a `PENDING` latest review means the manager has
  not decided yet.
- No review, or a latest group already `PASSED`/`BLOCKED`/`REJECTED`, is not
  "awaiting approval": nothing is in the manager's queue. A `BLOCKED` case is
  waiting for the specialist.
- Without a case status for `COMPLIANCE_REVIEW`/`RETURNED_FOR_EVIDENCE`, the
  old status-based KPI would be all-or-nothing (every non-terminal case either
  counted or none). Deriving from the review group keeps the KPI meaningful and
  keeps the workspace and `/overview` on one definition (D-85).
- The workspace `awaiting_approval` and `OverviewKpis.awaiting_approval` call
  the same function; neither re-derives the count client-side.

### 3.6 Dedup, reference and correlation (D-89)

- `dedup_key_for(mode, region_id, trigger_key)` =
  `sha256(region_id | trigger_key | mode)` (specs/03 §7, v0.3). It no longer
  takes `demand_id`; the hazard and sampled location are already in
  `trigger_key`, and every matched species is carried as a line, so one hazard
  creates one case with one line per species rather than one case per species.
- `case_key_for(region_code, trigger_key, dedup_key)` drops the demand hex
  segment. `reference` (D-81) is unchanged: display identity only. This is a
  wider change than "remove `demand_id`": the species segment leaves the key
  too, because the spec's business key has no species dimension. T1-70 owns the
  implementation; this ADR records the spec as the higher-precedence source.
- A case correlates only while the species is present in the case region
  **and** `to_acquire_m3 > 0`. Once stock and confirmed transport cover the
  target, new alerts create no case; a human may still open a manual case
  (BR-04). Overlay providers remain context-only (D-56).
- `ManualCaseCreate` loses `demand_id` and keeps `alert_id`, `reason` and
  optional `species_lines[]`; a manual case may exceed the current gap. There is
  no per-line order target, so there is no over-order warning (§5.2).

---

## 4. Decision — case point (D-95)

- `acquisition_opportunities.point_id uuid NULL REFERENCES monitoring_points(id)`
  (indexed). It is nullable because an official-warning trigger has no point
  and a manual case need not supply one; `NULL` renders `UNKNOWN`, never a
  fabricated coordinate (C-09, C-15).
- **Pipeline case.** The point is copied from the **first `TRIGGER` alert on
  `(fetched_at, id)`** that has a non-null `point_id` in the same mode. An
  official-warning trigger has no point, so the case keeps `NULL`; the UI shows
  an explicit `UNKNOWN` and the map falls back to the labelled centroid offset.
  `OFFICIAL_CONTEXT` (overlay quick-open) never supplies a point.
- **Manual case.** `POST /cases` accepts optional `point_id`. The service
  requires the point to exist in the case's region and mode; a point from
  another region/mode is `422 POINT_REGION_MISMATCH`, an unknown id `404`
  (D-54 family).
- **Migration backfill** is the same rule in SQL: first `TRIGGER` alert ordered
  by `(weather_alerts.fetched_at, weather_alerts.id)` with a non-null point,
  joined on the case's region and mode.
- **Map.** A case with a point is drawn at it; a case without one keeps the
  existing labelled centroid offset, and the label says the location is
  approximate. The two are never silently blended.

---

## 5. Decision — the priority component becomes a stock gap

### 5.1 Names and formula

| v0.2 | v0.3 |
|---|---|
| `ComponentKey.DEMAND_PRIORITY` | `ComponentKey.STOCK_GAP` |
| `SourceEntityType.PROCUREMENT_DEMAND` | `SourceEntityType.STOCKPILE` |
| `PriorityWeights.demand_priority` | `PriorityWeights.stock_gap` (same default `0.250`) |
| `priority_weight_versions.demand_priority_weight` | `stock_gap_weight` (column rename, values preserved) |
| `priority_components.source_demand_id` | `source_stockpile_id` |
| `formula_version = priority-v1` | `formula_version = priority-v2` |
| reason codes `NO_LINKED_DEMAND`, `DEMAND_PRIORITY_ABSENT` | `NO_STOCKPILE_ROW` |

- `normalised = clamp(to_acquire_m3 / desired_m3, 0, 1)`; the unclamped ratio is
  kept in `input.numeric` so a surplus is visible. `input.unit` gains `RATIO`.
- `desired_m3 = 0` is **neutral**: `input_present = true`, `normalised = 0.5`,
  `note` says the species has no target. A species with no target is not a
  reason to lower every score's confidence; it is a configuration fact.
- No stockpile row → `input_present = false`, `reason_code =
  NO_STOCKPILE_ROW`, confidence drops, score stays explainable (C-09).
- The component remains deterministic, has the same weight slot and is never a
  compliance or eligibility input (C-02, BR-03).

### 5.2 No over-order warning

The v0.2 `over_target` flag, `Case.warnings[]` and the `CaseWarning` schema are
**removed**, not re-anchored: specs/03 §2.4 and specs/04 P1-10 now state that
there is no per-line order target, so there is no over-order condition to
report. A manual case may still exceed the current stock gap; that is an
editorial observation on the case, not a stored contract field.

### 5.3 Versioning consequence

- The weights **values** survive: migration `0011` renames the column and keeps
  the rows, so no re-seed is required and no stored version becomes invalid.
  The contract field rename is breaking, which is why the contract version is
  `0.3.0`.
- The formula version changes. Stored `priority_components` blobs produced by
  `priority-v1` contain `DEMAND_PRIORITY` and `PROCUREMENT_DEMAND` and would
  cite an entity that no longer exists. **They are not kept as published
  components.** Migration `0011` resets every stored blob to the existing
  "not scored yet" representation (`priority_components = '{}'`,
  `priority_score = 0`, `confidence = 0`, ADR-0014 R-06) for rows whose
  `formula_version` is not `priority-v2`; the API renders that as
  `priority_components: null` and `score_state` is absent, i.e. the case is
  explicitly unscored, not lowest priority.
- The v0.3 seed recreates the eight LIVE cases and their v2 components
  (D-92/T1-72), so the acceptance path is unaffected. A non-seed LIVE case in a
  demo database stays unscored until it is re-seeded or re-scored by a
  follow-up maintenance command. That is a visible consequence, not a silent
  re-interpretation; it is flagged for owner confirmation in §10.3.

---

## 6. Decision — the change log is its own global, role-gated read (D-94)

- **`GET /changes`** is a new read family: ADMIN and MANAGER only, **global**
  (no `region_id` filter or derivation), mode-scoped, newest first. It is not
  `/admin/audit` with a new name and does not share its scoping.
- **One row per change, sourced from `AuditLog`.** `ChangeRow` carries
  `id`, `created_at`, `mode`, `actor {type, id, username}`, `action`,
  `entity {type, id}`, `before`, `after`. It never writes and never deletes.
- **Auth and session events are excluded by the endpoint**: every
  `action LIKE 'auth.%'` row (`auth.login_succeeded`, `auth.login_failed`,
  `auth.login_rate_limited`, `auth.logout`, and future auth actions) is
  filtered out before paging, so a page is always a page of domain changes.
  The exclusion is a server-side predicate, not a client filter.
- **`/admin/audit` keeps the D-52 matrix unchanged**: admin all rows, manager
  in-scope rows, specialist own-case rows, out-of-scope rows absent. The
  specialist `403` on `/changes` is therefore a real difference, and the
  contract documents it on the operation and in the README.
- **Why a separate endpoint rather than widening `/admin/audit`.** The panel
  needs a global, one-row-per-change, before/after stream with a stable
  envelope; `/admin/audit` is a scoped investigation tool whose manager view is
  derived per row, and widening it for the panel would either leak another
  region's rows to a manager or force the panel to explain away missing rows.
  Two reads, one source, two contracts.
- The section footer buttons open a panel filtered to case entities and to
  stockpile entities; the filter is a query, not a second endpoint. The UI
  button is convenience; the `403` is the authorization.

---

## 7. Contract delta `v0.2.0 → v0.3.0`

### 7.1 Removed (no deprecated aliases, D-93)

Paths / operations (4 / 5):

| Path | Operations |
|---|---|
| `/regions/{region_id}/demands` | `GET` |
| `/demands` | `POST` |
| `/demands/{demand_id}` | `GET`, `PATCH` |
| `/overview/orders` | `GET` |

Schemas (15): `DemandCreate`, `DemandListResponse`, `DemandOut`,
`DemandStatus`, `DemandUpdate`, `OrderScope`, `OrderPeriod`,
`OrderProgressState`, `OverviewOrderRow`, `OverviewOrdersResponse`,
`VolumeTotals`, `OverviewPeriodTotals`, `ImpactMatchingOrder`,
`WorkspaceOrder`, `CaseWarning`.

Also removed: `CaseWarning` (and `Case.over_target` / `Case.warnings[]` /
`SpeciesLine.over_target`, because v0.3 has no per-line order target),
`ManualCaseCreate.demand_id`, `CaseDetail.demand_ids`,
`SpeciesLine.demand_id`, `SpeciesLineCreate.demand_id`,
`SpeciesLineInput.demand_id`,
`NotificationEntityType.PROCUREMENT_DEMAND`,
`PriorityComponentInput.source_entity_type: PROCUREMENT_DEMAND`,
`PriorityComponent.key: DEMAND_PRIORITY`, `source_demand_id`.

### 7.2 Added (5 paths / 6 operations)

| Path | Operation | RBAC |
|---|---|---|
| `/stockpiles` | `GET` | any authenticated role; mode-scoped |
| `/regions/{region_id}/stockpiles` | `GET` | any role with region access; region-scoped |
| `/stockpiles/{stockpile_id}` | `PATCH` (`desired_m3`) | ADMIN, MANAGER |
| `/stockpiles/{stockpile_id}/movements` | `POST`, `GET` | ADMIN, MANAGER (history read is the same set) |
| `/changes` | `GET` | ADMIN, MANAGER (global) |

New schemas (17): `PointRef`, `StockpileSpecies`, `StockpileRow`,
`StockpileListResponse`, `RegionStockpileRow`, `RegionStockpileListResponse`,
`StockpileDesiredUpdate`, `StockMovement`, `StockMovementCreate`,
`StockMovementListResponse`, `StockTotals`, `AuditActor`, `ChangeEntity`,
`ChangeRow`, `ChangeListResponse`, `WorkspaceStock`, `ImpactMatchingStock`.

### 7.3 Changed in place

- `OpportunityStatus` and its four inline copies (`Case.status`,
  `TransitionRequest.to`, `ShortlistResponse.case_status`,
  `CaseMetricRow.status`) become exactly `OPEN, IN_PROGRESS, IN_TRANSPORT,
  FAILED, CLOSED`.
- `Case`/`CaseDetail`/`WorkspaceCase` gain nullable `point` (`PointRef`);
  `CaseDetail` gains `confirmation_reference` and `confirmed_at`;
  `CaseDetail.demand_ids` removed.
- `TransitionRequest` gains optional `confirmation_reference`/`confirmed_at`,
  drops the old status values and its old-status prose, and keeps every other
  property (`to`, `version`, `reason`, `checklist`, `owner_id`,
  `acquired_volume_m3`, `effort_hours`, `species_lines`).
- `GET /regions/{region_id}/cases` gains a repeated `status` query parameter
  (`style: form`, `explode: true`, i.e. `?status=FAILED&status=CLOSED`), so the
  historical map layer fetches both terminal states in one call. `open_cases`
  in the workspace stays open-only.
- `/overview/overview`: `periods` is replaced by `stock` (`StockTotals`);
  `OverviewKpis` loses `open_orders`/`orders_without_progress` and gains
  `stock_species_with_gap`.
- `/overview/regions`: `period`/`period_start`/`period_end` and
  `orders` are removed; rows gain `stockpile_species_with_gap` (count, never a
  quantity) and keep every case/alert field.
- `/overview/contractors[/{id}]`: the order-period parameters are replaced by a
  generic `since`/`until` reporting window (no order concept).
- `Export`: `ConversionBucket` and `CaseMetricBuckets` become `ACQUIRED`,
  `CLOSED_WITHOUT_ACQUISITION`, `FAILED`, `IN_PROGRESS`; every one of the five
  statuses is mapped explicitly and the default raises. The CSV row columns
  (the `CaseMetricRow` order) are unchanged.
- `Priority*`: the rename table in §5.1, `formula_version: [priority-v2]`,
  `components` order `SEVERITY, URGENCY, STOCK_GAP, FRESHNESS`.
- `CaseOutcome` and `OutcomeGroup` keep their names; the `CaseOutcome`
  description is rewritten to D-91. `Case.closed_at` is set on `FAILED` and
  `CLOSED`. `Case.over_target`, `Case.warnings[]`, `SpeciesLine.over_target`
  and `CaseWarning` are removed (no per-line order target, specs/03 §2.4).
- `ShortlistResponse.restricted_material` and
  `DELETE /admin/species/{species_id}` refer to the case's species and the
  stockpile instead of a linked demand.
- `SpeciesLinesUpdate.lines` gains `maxItems: 20`, closing OD-19.

**Still intact:** auth, regions, points, forecast, warnings, species,
contractors, cases (other operations), catalogue, shortlist, audit,
integrations, map tiles, replay, admin, notifications, export shape, LIVE/REPLAY
wording, `UNKNOWN`/`STALE`/`PARTIAL` semantics and the 403/404/409/422
conventions.

Final surface: **67 paths / 77 operations / 197 schemas**, `info.version:
0.3.0`. Verification is in §11.

---

## 8. Migrations: `0010` expand/backfill, `0011` retire the demand model

The original T1-66 design put the demand-table drop in `0010`. **Amendment
2026-12-09** (see §12) splits it: `0010` is additive/backfill only (T1-68),
and the destructive demand retirement moves to `0011` (T1-71). The reason is
mechanical: `app/api/router.py` imports `app.demand.routes`, which imports
`app.models.demand`; dropping `procurement_demands` or deleting the model in
T1-68 would make the application fail to import and turn the backend suite red
before T1-71 rewires the consumers. `0010` therefore drops nothing.

### 8.1 `0010` — expand and backfill (T1-68)

1. **Status vocabulary.** Drop the existing `opportunity_status` `CHECK`
   (`native_enum=False`, so it is a check constraint, not a PG enum type).
   Backfill the twelve statuses in one `UPDATE` (D-91):
   `DETECTED → OPEN`; `UNDER_REVIEW`, `CONTRACTOR_CONTACTED`,
   `AVAILABILITY_REPORTED`, `COMPLIANCE_REVIEW` and `RETURNED_FOR_EVIDENCE →
   IN_PROGRESS`; `APPROVED → IN_TRANSPORT`; `UNAVAILABLE`, `REJECTED`,
   `DISMISSED` and `EXPIRED → FAILED`; `CLOSED → CLOSED`. Set the column
   default to `OPEN`. Add the five-value `CHECK`. This order is mandatory: the
   old check rejects `OPEN`/`FAILED` during the backfill, and a default left at
   `DETECTED` would fail the new check on any insert that omits the column.
   This is the one narrowing step kept in `0010` by the owner's amendment;
   T1-68 updates `models/enums.py` and the case ORM default in the same change
   set, and T1-70 rewrites the code that still names a removed value. The
   suite is expected to be red between `0010` and T1-70 for those references —
   W5 sequences T1-70 immediately after T1-68.
2. **Stockpile + movements.** Create `species_stockpiles` and
   `stockpile_movements` with the constraints in §2.1/§2.4. No rows are
   invented: targets are seed data (T1-72).
3. **Case columns.** Add nullable `point_id` (FK, index), `confirmation_reference`
   (`varchar(200)`) and `confirmed_at` (`date`) to
   `acquisition_opportunities`. Both confirmation columns stay `NULL` for every
   existing row: nothing is backfilled from a contractor claim or a guess
   (D-98), and the seeded `IN_TRANSPORT` cases populate them explicitly
   (T1-72).
4. **Point backfill.** First `TRIGGER` alert per case ordered by
   `(fetched_at, id)`, same mode and region, non-null point; everything else
   stays `NULL` (D-95).
5. **Stock materialisation.** Materialise the single recoverable legacy species
   line (§2.3) **while the pre-drop `case_species_lines.demand_id` /
   `opportunity_demands` links still exist**. This step must run in `0010`
   because `0011` is what removes the links; a truly line-less case stays
   line-less and is disclosed through `StockTotals.unattributed_*`.
6. **Legacy `CLOSED` rows** are not rewritten (D-99).

`0010` does **not**: drop `opportunity_demands`, `case_species_lines.demand_id`
or `procurement_demands`; recreate the species-line unique key; rename
`priority_weight_versions.demand_priority_weight`; reset stored
`priority_components`; delete `PROCUREMENT_DEMAND` notifications; or delete
`app/models/demand.py` / `app/demand`.

### 8.2 `0010` safety notes, downgrade and reset

- **No unique-key change here.** The materialisation reads the pre-drop links
  and may insert one line per legacy case; the unique `(opportunity_id,
  species_id)` key is still the old three-column one, so the duplicate-line
  risk stays in `0011` (§8.3).
- **Downgrade is fail-closed.** Dropping the new tables/columns is refused as
  soon as a stockpile row, movement, `point_id` or confirmation value exists —
  those are new facts the old schema cannot hold. The status reversal is also
  fail-closed: `IN_PROGRESS`/`IN_TRANSPORT`/`FAILED` are many-to-one and cannot
  recover their twelve-value ancestor, so the downgrade refuses while any such
  row exists. On a clean v0.3 domain (`OPEN`/`CLOSED` only, no new rows) it
  drops the additions, restores the old default and the twelve-value check, and
  maps `OPEN → DETECTED` / `CLOSED → CLOSED`, so a structural
  upgrade/downgrade round-trip remains testable (T1-80). A populated rollback
  is a restore-from-backup, not a migration.
- **REPLAY reset.** `stockpile_movements` REPLAY rows and REPLAY `desired_m3`
  restore are scenario data: the existing reset path deletes REPLAY movements
  and resets REPLAY stockpile rows to seed values, under the same
  `mode = REPLAY` predicate as every other scenario table (D-50 family). LIVE
  stock never resets (outside the pre-existing seed-reset exemption for config
  tables).

### 8.3 `0011` — retire the demand model (T1-71)

1. **Preflight the uniqueness collapse.** `(opportunity_id, species_id,
   demand_id)` allows a manual line and a demand-matched line for the same
   species on one case; the new `(opportunity_id, species_id)` unique fails if
   such pairs exist. Run `GROUP BY … HAVING count(*) > 1` and **fail closed**
   with the offending case ids and counts. Do not auto-merge: summing stored
   volumes without an audit row is a silent modification (BR-09). The
   documented fix is to merge or remove the redundant line by hand (or reset
   the demo seed) and re-run.
2. **Drop the demand contracts.** Drop `opportunity_demands`, then
   `case_species_lines.demand_id` (FK, index, column), the old unique
   `(opportunity_id, species_id, demand_id)`, and `procurement_demands`; create
   the `(opportunity_id, species_id)` unique. The demand/order enums and their
   checks disappear with the model.
3. **Priority rename.** Rename
   `priority_weight_versions.demand_priority_weight` to `stock_gap_weight`
   (values preserved, no re-seed). Reset every stored `priority_components`
   blob whose `formula_version` is not `priority-v2` to `'{}'` with
   `priority_score = 0`, `confidence = 0` (§5.3). Both are in `0011`, not
   `0010`, because `app/priority` still reads the old column until T1-71
   rewires it in the same change set.
4. **Notifications.** Delete rows with
   `entity_type = 'PROCUREMENT_DEMAND'`: they point at a dropped entity and the
   v0.3 contract no longer has the enum value. The seeded notifications are
   recreated by the seed; no audit row is involved (notifications are not audit
   records).
5. **Delete the code in the same change set.** `app/models/demand.py` and
   `app/demand/` go with this migration, and T1-71 rewires every consumer
   (`router.py`, correlation, overview, alerts, shortlist, catalogue, priority,
   seed). Leaving the model or the router import behind is exactly the failure
   this split exists to prevent.

### 8.4 `0011` downgrade / irreversibility

`0011` is **forward-only**. Its downgrade raises a named
`IRREVERSIBLE_DEMAND_RETIREMENT` error unconditionally rather than recreating
demand tables or `case_species_lines.demand_id`: the old rows cannot be
restored without inventing which order a line came from, and an empty
recreated schema would not restore the deleted `app/demand` code. A rollback
is a restore-from-backup of the pre-`0011` database, not a migration. T1-80
therefore exercises the upgrade/downgrade round-trip on `0010` and asserts
that `0011`'s downgrade refuses.

## 9. Alternatives rejected

| Alternative | Why rejected |
|---|---|
| Keep the twelve statuses, hide them behind five in the UI | Every API, export, KPI and audit row would still carry states the owner removed; "returned for evidence" would remain a status instead of a checklist state; the seven terminal-set copies would keep drifting. D-91 is a model change, not a label change. |
| Keep the per-region / per-period ledger and add a stockpile beside it | Two order concepts (D-93) and two definitions of "target". The ledger's `received`/`potential`/`remaining` are derivable from the stockpile plus cases; keeping both guarantees they disagree. |
| Allow negative `in_stock_m3` | Stock is a physical quantity. A negative row would be a made-up number that reaches `to_acquire_m3` and the priority input; D-90 explicitly forbids showing negative stock. The floor is enforced under a row lock, not by clamping. |
| Make movements editable or deletable | Then the stock is no longer derivable from an append-only history, and an audit trail cannot reconstruct why a target moved. D-90's reversing movement preserves the mistake and the fix. |
| A per-region stockpile or a region-allocated target | Adds an allocation dimension the owner removed, requires a split rule, and lets two regions claim the same cubic metre. Regions are an access scope; the stockpile is global. |
| Keep a read-only "orders" view beside the stockpile for compatibility | It would be a second order concept under a new name, with its own period, scope and progress semantics; D-93 says remove, not alias. |
| Omit the unattributed-volume disclosure and let line-less closed cases contribute nothing silently | Silently losing a recorded acquisition volume makes the stock look smaller than reality and violates C-09/C-16. The count and m³ are published on `StockTotals`. |
| Re-score every legacy case inside the migration | The scoring function is Python, not SQL; a migration that imports application code is brittle and can change behaviour under a later release. The migration marks the rows unscored and the seed/upgrade path re-scores. |
| Keep `/admin/audit` and add a `global=true` switch | Widening the audit read changes D-52's manager/specialist scoping and would make out-of-scope rows appear or disappear depending on a flag. A separate read keeps both contracts explicit. |

---

## 10. Consequences and follow-ups

### 10.1 Positive

- One target per species, one derivation, no double count; surplus and
  unattributed volume are visible rather than clamped or dropped.
- Five statuses remove the state machine's dead branches and give the case point
  and historical layer a stable vocabulary.
- The change log reuses the existing audit table; no new write path and no new
  service (C-18).

### 10.2 Remaining T1-67 spec delta (this task cannot edit specs)

The working tree on 2026-12-09 already carries a partial T1-67 rewrite:
`specs/03` (§2.2/§2.4/§5/§5.1/§6/§7/§8/BR-12) and the body of `specs/04`
P1-09/P1-10 are stockpile-shaped, and `specs/12` has D-89…D-99. What remains
inconsistent, and must be fixed by T1-67 before this contract is merged:

1. `specs/04` P1-09 **heading** still reads "Procurement orders (endless
   ledger)" over the stockpile body; P1-10's last paragraph still says
   "Automatic correlation is otherwise unchanged by v0.2: event + region +
   matching `ACTIVE` demand + supply context", contradicting D-89 and the
   paragraph above it. (P1-16 has already been updated to the D-92 floors.)
2. `specs/06` has no RBAC rows for `PATCH /stockpiles/{id}`, the movement
   writes/reads, `GET /changes`, the `IN_TRANSPORT` `forbid_owner` rule or the
   specialist `FAILED` edge.
3. `specs/08` is still order-based: §3's demand-coverage graph, §4.3's
   "matching open orders", §4.8 "Orders (procurement demands)" and the
   `POST /demands` seam. It needs the global stockpile screen (editable),
   the region table (desired only), the movement history, the change-log
   panels, the case point / `UNKNOWN` fallback, the five-state labels and the
   off-by-default historical map layer.
4. `specs/10` still has demand acceptance criteria: AC-03/AC-06 wording,
   AC-07's "matching open orders", AC-24's "matching open orders with
   remaining m³", AC-25's ledger criterion, AC-26's over-order clause, AC-30
   (order row detail popup) and the P1-09/BR-04/BR-12 traceability rows. AC-21
   needs the historical layer, AC-27 the change-log scope and the specialist
   `403`, AC-28 the five-state outcome.
5. `specs/12` still joins D-97/D-98/D-99 with literal `\n` escapes inside one
   row (a table-formatting defect), and several older rows still describe the
   removed model: D-34 lists `demands` as a region path, D-56 and D-63 mention
   `demand_id`/order over-run, D-67's candidate rule and coverage floors use
   `ACTIVE` orders, PD-04's weight is "demand", A-14 derives restricted material
   from the linked demand, and OD-21/OD-22/OD-23 are demand-shaped. They should
   be marked historical or restated as stockpile concerns; the ADR index needs
   `ADR-0020-…`.
6. `specs/12` D-90 says a negative movement is rejected with `422`/`409`; the
   contract freezes `409 INSUFFICIENT_STOCK` as the executable spelling. D-90's
   "`PRODUCTION_USE` for a consumption, `CORRECTION` for a reversal" matches the
   contract.
7. `specs/03` §2.2 says a single-species `CLOSED` case **with no lines**
   contributes its case-level volume; the derivation can only do that when the
   species is known, so §2.2 should say "a single-line case whose line has no
   acquired volume" (this ADR's §2.3 reading). Migration `0010` materialises
   the legacy single species before `0011` drops the link columns; a truly
   line-less case is disclosed in `StockTotals.unattributed_*`.
8. `specs/03` §2.4 still says lines are editable "while the case is
   non-terminal"; the contract keeps that and closes only compliance review
   submission at `IN_TRANSPORT`, matching §6. No change needed unless the owner
   wants the wider closure.

### 10.3 Owner-confirm items

1. **Non-seed LIVE cases lose their derived score on upgrade** (§5.3). The
   seeded demo set is re-scored by T1-72; a non-seed case stays `UNKNOWN` until
   re-seeded or re-scored by a follow-up maintenance command. Alternative:
   accept the old score with a historical component key, which would leave a
   dropped entity in a published field.
2. **`CLOSED` is not owner-forbidden** (§3.1). Segregation sits on
   `IN_TRANSPORT`; a manager who confirmed may also close. If the owner wants
   four-eyes on both edges, the close edge gains `forbid_owner`.
3. **Movements in REPLAY** are allowed and reset with the scenario, not frozen
   like `rule_thresholds`/priority weights. If REPLAY stock must be
   seed-immutable, the movement write gets an additional `409` in REPLAY.
4. **`StockTotals.unattributed`** is an addition beyond the frozen row fields;
   it exists so C-09 is satisfied for a line-less closed case. The owner may
   drop it, but then the volume must be dropped silently instead.
5. **The dedup key loses the species segment**, following specs/03 §7. The
   task brief said only "remove `demand_id`"; the spec's
   `sha256(region_id | trigger_key | mode)` also removes species, so one hazard
   opens one case with several species lines. T1-70 should implement the spec;
   if the owner intended one case per species, specs/03 §7 must change instead.

### 10.4 Risks

| Risk | Mitigation |
|---|---|
| A stock list read on every page adds queries | One grouped derivation query per mode; the global list is ~30 rows; no materialised view (NFR-09). |
| Movement write races | `SELECT … FOR UPDATE` on the parent row; the audit and the movement share one transaction. |
| Legacy duplicate species lines block the unique collapse | `0011` preflights it and fails closed with case ids; documented merge fix. |
| `0010` lands before its consumers are rewired | The five-status vocabulary lands with T1-68's model change; T1-70 follows immediately in W5. The priority rename and the demand drop stay in `0011` with T1-71's code change, so no intermediate commit deletes a model the router still imports. No tag is cut mid-wave. |
| A manager can edit a global target outside their region | D-89's deliberate widening; audited with actor and before/after. |
| The change log leaks across regions to managers | D-94 explicitly makes it global for ADMIN/MANAGER; `/admin/audit` keeps the narrower matrix. Both are documented. |
| A retried movement POST (lost response) consumes twice | There is no idempotency key in v0.3. The client disables the control while in flight and never auto-retries a movement; the API documents this limitation in `docs/contracts/README.md`. |

---

## 11. Verification

- `docs/contracts/openapi.yaml` parses with `yaml.safe_load`; 0 dangling
  `$ref`, 0 duplicate `operationId`, 0 duplicated paths, every path parameter
  declared (script in `docs/contracts/README.md`).
- Counts asserted: 67 paths / 77 operations / 197 schemas, `info.version:
  0.3.0`.
- No `$ref` to a removed schema and no `demand_id`/`PROCUREMENT_DEMAND` in the
  contract (the header comments keep the historical text; the machine-readable
  surface does not).
- Migration `0010` (T1-68) and `0011` (T1-71), and the API behaviour they
  enable, are verified by T1-68…T1-80; this ADR records the design, not a test
  run.

---

## 12. Amendment 2026-12-09 — 0010/0011 split

**Decision (orchestrator, 2026-12-09):** the destructive demand retirement is
removed from migration `0010` and moved to a new migration `0011`, owned by
T1-71.

**Reason.** `app/api/router.py` imports `app.demand.routes`, which imports
`app.models.demand`. Dropping the model/table in T1-68 would make the
application fail to import and turn the backend suite red before T1-71 rewires
the consumers. `0010` is therefore **expand and backfill only**; it drops
nothing, so its downgrade is fail-closed only for the new objects/data it adds.
`0011` carries every removal, together with the code that stops using it.

### 12.1 Revised migration split

| Migration | Owner | Contents | Destructive? |
|---|---|---|---|
| `0010` | T1-68 | `species_stockpiles`, `stockpile_movements`; nullable `point_id`, `confirmation_reference`, `confirmed_at`; the D-91 five-value status backfill/`CHECK`/default `OPEN`; D-99 preservation; stock materialisation and point backfill | No drops. The status narrowing is the one exception kept here by the owner; T1-68 updates the model enum in the same change set and T1-70 follows immediately. |
| `0011` | T1-71 | Drop `opportunity_demands`, `case_species_lines.demand_id` and its unique contribution, `procurement_demands`, the demand/order enums; rename `priority_weight_versions.demand_priority_weight` → `stock_gap_weight`; reset stored `priority_components` to the unscored representation; delete `PROCUREMENT_DEMAND` notifications; delete `app/models/demand.py` and `app/demand` in the same change set | Yes, forward-only. |

### 12.2 What this amendment changes in this ADR

- §2.3: materialisation stays in `0010`, **before** `0011` drops the link
  columns; the drop is attributed to `0011`.
- §5.3: the priority column rename and the stored-component reset move from
  `0010` to `0011` (they are breaking changes that must land with T1-71's
  `app/priority` rewrite, for the same import-safety reason).
- §8: replaced by the two-migration design above (`0010` expand/backfill,
  `0011` retire). The duplicate-line preflight now belongs to `0011`.
- §10.4: the risk table names `0011` for the uniqueness preflight and adds the
  wave-sequencing risk.
- Header/scope: "one migration `0010`" becomes `0010` plus `0011`.

### 12.3 Downgrade / irreversibility policy

- `0010` **can** be downgraded on a clean v0.3 domain: it drops the new objects
  when they hold no data and restores the twelve-value check/default when no
  ambiguous status (`IN_PROGRESS`/`IN_TRANSPORT`/`FAILED`) exists. A populated
  0010 rollback is a restore-from-backup.
- `0011` is **forward-only**: its downgrade raises
  `IRREVERSIBLE_DEMAND_RETIREMENT` unconditionally. Recreating demand tables or
  `case_species_lines.demand_id` would fabricate which order a line came from,
  and recreating an empty schema would not restore the deleted `app/demand`
  code. Rollback is a restore-from-backup of the pre-`0011` database.
- T1-80's upgrade/downgrade round-trip therefore covers `0010`; for `0011` it
  asserts that the downgrade refuses.

### 12.4 Consequences

- W5 becomes: T1-68 (`0010`) → T1-69 / T1-70 / T1-73 in parallel. `0011` ships
  with T1-71 in W6, in the same change set as the consumer rewiring and the
  `app/demand` deletion.
- Between `0010` and T1-70 the five-state vocabulary is live in the database
  while some workflow code still names a removed value; that is the documented
  red window of the wave, not a release state. No tag is cut mid-wave.
- `docs/contracts/openapi.yaml` is unchanged by this amendment: v0.3.0 already
  removes the demand surface, and the split is a migration/sequencing detail,
  not a contract change.
