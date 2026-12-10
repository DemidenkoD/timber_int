# ADR-0019 — Alert-First Tracking, Orders Ledger and Derived Attribution

**Status:** proposed (owner-directed 2026-12-07; **G2 re-acceptance pending**).
Decisions **D-60…D-67** are owner-locked and recorded in `specs/12`;
**D-68** and **D-69** are orchestrator clarifications recorded with the owner's
right to veto. `specs/03` (BR-11, BR-12, §5.1), `specs/04` (P1-01/03/05/06/07/09/10/13/15/16/17),
`specs/06` (§2, §3), `specs/07` (§5.6), `specs/08` (§2-§5), `specs/10`
(AC-24…AC-28) and `docs/plans/phase-1-v0.2-plan.md` carry the v0.2 amendment.
This ADR is their design basis and freezes the HTTP contract. The G1 approval
stands; nothing here is accepted until the owner re-accepts G2.

**Basis:** `specs/00` C-01, C-04, C-06, C-08, C-09, C-16, C-18;
`specs/03` §2.1, §2.2, §2.3, §2.4, §5.1, §6, §10, BR-02, BR-04, BR-06, BR-08,
BR-09, BR-11, BR-12; `specs/04` P1-01, P1-03, P1-05, P1-06, P1-07, P1-09,
P1-10, P1-12, P1-13, P1-15, P1-16, P1-17; `specs/06` NFR-01/NFR-03/NFR-09, §2,
§3; `specs/07` §5.6; `specs/08` §2-§5; `specs/10` AC-02, AC-09, AC-17, AC-20,
AC-24…AC-28; `specs/12` D-17, D-34, D-36, D-37, D-43, D-47, D-48, D-54,
D-60…D-69, OD-17; ADR-0004, ADR-0010, ADR-0012, ADR-0013, ADR-0014, ADR-0017,
ADR-0018. Contract read at `docs/contracts/openapi.yaml` (65 paths / 74
operations, `info.version: 0.2.0`). Code read at HEAD `baseline` with the spec
lane's uncommitted `docs/` changes.

**Scope:** one additive migration `0007_alert_first_tracking`; **12 new paths /
13 new operations** in `openapi.yaml`; field additions to existing schemas. No
new module, table family, service, container, dependency, worker job or AI
call. No application code in this task; `src/` is untouched.

**Numbering:** D-60…D-69 and OD-17 are recorded in `specs/12`; OD-18 is resolved
by D-68. This ADR does not renumber them; it records the design and the contract
that must match.

---

## 1. Context

### 1.1 What the owner changed

The v0.2 brief (`docs/briefs/0.2-refocus-brief.md`) turns the product from a
weather-plus-sourcing dashboard into an **acquisition tracker**: weather is the
trigger and the evidence, not a destination. The brief asks for a global
portfolio tab, region workspaces that open on a map of alerts and cases, an
endless per-species order ledger, multi-species cases, contractor attribution,
read-only-by-default users, and a workspace whose default view is not weather.
The owner locked eight decisions (D-60…D-67) on 2026-12-07; two implementation
clarifications followed (D-68 m³-only progress, D-69 susceptibility keys). The
spec lane has written the normative v0.2 text; this ADR makes it buildable
without inventing policy.

### 1.2 What the code and contract looked like before v0.2

| Area | Pre-v0.2 shape | Evidence |
|---|---|---|
| Region scoping | One region per operational read as a path segment; named exceptions are notifications (D-36), the admin catalogue read (D-37) and the export (D-43). | `openapi.yaml` pre-v0.2 `:8-13`, `:160-186`, `:1230-1295`; `specs/12` D-17/D-34/D-36/D-37/D-43 |
| Orders | `ProcurementDemand` had a **non-null** `region_id`, no scope, no period and no progress. Create/edit were the global `/demands` routes, region-authorized from the body. | `models/demand.py:28-62`; `specs/03` §2.2 |
| Case | A case had a case-level `acquired_volume_m3` and no species breakdown. `version` is the single mutation token (D-48). | `models/cases.py:50-140`; `specs/03` §2.4 |
| Users | `users.roles` and `users.region_ids` existed; there was no permission list and no user-administration route. | `models/system.py:39-65` |
| Rule config | `rule_thresholds` was append-only with no hazard or impact classification. The rule engine's `alert_type` vocabulary (`WIND`, `PRECIPITATION`, `SEVERE_WEATHER`, `COMPOUND`) is **not** the new `hazard_class`. | `models/rules.py:38-200`; `rules/alerts.py:70-76`; ADR-0010 |
| Species reference | `SpeciesDistribution` had presence, provenance and `last_reviewed_at`, but no habitat, susceptibility or salvage profile. | `models/reference.py:126-156` |
| Warnings | Point/area provenance is fixed (ADR-0018), including overlay-provider rules. | `warnings-point-events.md`; ADR-0018 §2-§6 |
| Contract | 53 paths / 61 operations, `info.version: 0.1.0`, no `tags:` block. | pre-v0.2 `openapi.yaml:1-17` |

Seed reality matters here: 35 distribution rows gave **CHN-YUN 4** and
**IND-WGH 5** present species (below the new ≥6 floor), 11 demands (10 `ACTIVE`,
one `PAUSED` in SAM-AMZ), no contractor held a `RESTRICTED_MATERIAL`
qualification, and no region had a seeded ongoing REPLAY case. D-67 is therefore
a real seed delta, not a restatement of what exists.

### 1.3 Invariants that must not move

- **C-01** no generated text: every note, banner and warning message is a fixed
  server string.
- **C-04** LIVE and REPLAY never mix; every new table and query is mode-scoped.
- **C-06** the server authorizes every read and write; the global tab is an
  exception to *scoping*, never to authorization.
- **C-08** provenance is never rewritten; the impact tier and the case outcome
  are derived, so they cannot drift from the fact they describe.
- **C-09** absence is not an all-clear: hidden advisory/context counts,
  `UNKNOWN` classifications, null progress and empty scopes are explicit.
- **C-16** no invented operational data: no fabricated candidate species, no
  guessed classification, no clamped remaining volume, no unit conversion.
- **C-18 / NFR-09** 2 vCPU / 4 GB / 20 GB: SQL over existing tables and small
  supporting indexes only.
- **D-48** one case `version` token for every case mutation.
- **D-54** existing-but-out-of-scope is `403`, unknown or other-mode is `404`.
- **D-40** the case history/evaluation export keeps its exact row and aggregate
  shape.

### 1.4 What this ADR deliberately does not do

No new domain module — `/overview/*` is a thin read-only projection package
(`app/overview/`) composed from the `workflow`, `demand`, `contractors` and
`regions` services and mounted as an `api` router, with no new dependency edge.
No materialised view, cache tier or scheduled
rollup. No change to rule evaluation, correlation, `priority_score`,
notifications, the compliance gate or the case status enum. No per-species
compliance evidence (OD-17). No unit conversion (D-68).

### 1.5 Decision summary

The sections below are ordered by decision ID. The brief's reading order maps as
follows: global reporting §1 → ADR §2; order ledger §2 → ADR §4; impact lens
§3 → ADR §3; multi-species §4 → ADR §5; outcome/attribution §5 → ADR §6;
permissions §6 → ADR §7; weather §7 → ADR §8; knowledge base §8 → ADR §9. §4.3
is the D-68 detail; §3.5 and §9 are the D-69 profile detail.

| ID | Decision | Section |
|---|---|---|
| D-60 | Global read-only reporting (`/overview/*`, scope intersection, `scope{}`, empty-scope honesty, no mixed-region mutation) | §2 |
| D-61 | Threshold `hazard_class`/`impact_tier`; per-alert tier derived at read; honest lens | §3 |
| D-62 | Endless `ProcurementDemand` ledger (scope, period, nullable region, derived progress, no cross-scope summing, never delete) | §4 |
| D-63 | Multi-species cases (`case_species_lines`, over-order warning, close-sum invariant, export unchanged, OD-17 deferred) | §5 |
| D-64 | Derived outcome and audited contractor attribution; performance from closed cases | §6 |
| D-65 | Read-only users by default; `CASE_OPEN`; admin user management; no delete; password never echoed/logged/audited | §7 |
| D-66 | Weather as evidence; alert+case default layers; acquisition windows; ingestion and endpoints retained | §8 |
| D-67 | Demo knowledge base and checked seed coverage | §9 |
| D-68 | Ledger progress is m³-only; non-m³ rows are `KNOWN`/`UNKNOWN` with null figures and are excluded from every m³ aggregate | §4.3 |
| D-69 | Susceptibility keys mirror the hazard classes (`WIND`/`STORM`/`FLOOD`/`PRECIP`/`FIRE`); `OTHER`/`UNKNOWN` candidates render `UNKNOWN`, never an empty list | §3.5, §9 |
| D-70 | Geographic attribution on overview rows: `region_id`, null only on a `GLOBAL` order row, `coverage_regions[]` on a contractor summary row | §2.2 |

---

## 2. Decision 1 — D-60: global read-only reporting

**`/overview/*` is a `GET`-only reporting family with no region path segment. It
intersects every query with the caller's permitted regions, returns
`scope{regions_included[], scope_complete, coverage_note}` on every response,
and puts `region_id` on every row. It is a named exception to D-17/D-34, in the
same family as D-36/D-37/D-43. Operational views and every mutation stay
region-scoped.**

### 2.1 Scope semantics

1. `permitted` = the caller's effective region scope in `mode` (D-53 expansion;
   `["*"]` = all active regions).
2. `requested` = the optional `region_id` query filter.
3. `regions_included` = active regions in `mode` ∩ `permitted` ∩ `requested`,
   ordered by `regions.code`; each entry is the region **UUID** (the caller's
   `/regions` read supplies codes and names).
4. `scope_complete` follows D-60 verbatim: **true for ADMIN and MANAGER (all
   regions), false for a SPECIALIST**, even if a specialist's permitted union
   happens to cover every region. It is a role/coverage statement, not a
   per-row completeness computation, so a union is never presented as a global
   total.
5. `coverage_note` is a fixed server string, not generated text (C-01):
   - complete (`scope_complete = true`): `"All operational regions in this mode
     are included."`
   - specialist union with fewer than all regions: `"Reporting is limited to N of
     M operational regions; absence of a row is not an all-clear."`
   - specialist union that happens to include every region: `"This is a
     permitted-region union, not a complete portfolio view."`
   - empty: `"No operational region is in the caller's scope; this report is
     empty, not an all-clear."`
6. An out-of-scope `region_id` filter yields an empty result with the empty note,
   never `403` (the D-43 export precedent). `403` is returned only for a caller
   with no reporting role.
7. An empty `regions_included` returns `200` with empty items, null volumes and
   `progress_state = UNKNOWN`. It is never an all-clear (C-09).

### 2.2 Rows and envelopes

Every row carries `region_id` as a property. A `GLOBAL` order row carries
`region_id = null` because it has no region by definition (D-62); `null` is
never a wildcard and never means "all regions". A contractor summary row has no
single region and reports `coverage_regions[]` instead; its per-region history
row carries `region_id` (D-70). Case, region and alert rows always carry a
non-null region. Order rows in `/overview/orders` and
`/overview/overview` follow D-68: `received`, `potential` and `remaining` are in
m³, a non-m³ row is `progress_state = UNKNOWN` with all three `null` and a
`progress_note`, and it is excluded from every m³ total rather than converted.

Every envelope carries `generated_at`, `mode`, the `scope` object and the
report's own counts/paging (`count`, `total`, `page`, `page_size` where rows can
grow). The contractor detail additionally carries the per-region history and the
recent closed cases; it is still a read-only reporting projection.

### 2.3 Read-only enforcement

There is no `POST`/`PUT`/`PATCH`/`DELETE` under `/overview`; a write is `405`
from the router, not a hidden mutation. Reads write no audit row, matching the
other read endpoints. The reporting exception grants no write and no widening of
any region-scoped route.

### 2.4 Cost

Five regions and a demo dataset of ≤ 10² cases/orders/lines. Each overview read
is a bounded aggregate over existing tables, supported by the new order unique
index and the existing case `(region_id, status, created_at)` index. No
materialised view, cache or worker change; NFR-09 is untouched (specs/06 §1).

---

## 3. Decision 2 — D-61: the alert impact lens

**`rule_thresholds` gains append-only `hazard_class` and `impact_tier`. The tier
of an individual alert is derived at read time from the immutable threshold row
it cites (internal) or from the single documented event-type map (official),
never stored. The workspace defaults to `IMPACTFUL` + `ACTIVE`/`UPDATED` and
always reports what it hid. Correlation, priority, compliance and the full alert
list are unchanged.**

### 3.1 Configuration model

- `rule_thresholds.hazard_class` ∈ `WIND`, `STORM`, `FLOOD`, `PRECIP`, `OTHER`;
  `rule_thresholds.impact_tier` ∈ `IMPACTFUL`, `ADVISORY`. Both `NOT NULL` after
  the migration backfill and never updated in place: an admin edit inserts
  `version + 1` (ADR-0010), so an alert that cites threshold `id = X` keeps
  citing its own row/version and its tier cannot drift.
- `ThresholdCreate` accepts both fields as **optional**, so a v0.1 client keeps
  working. Omitted `hazard_class` uses the legacy metric mapping
  (`WIND_GUST`/`WIND_SPEED` → `WIND`; `PRECIP_ACCUM`/`PRECIP_*` → `PRECIP`;
  otherwise `OTHER`). Omitted `impact_tier` is **`ADVISORY`** (fail-closed): a
  new rule never becomes `IMPACTFUL` on a guess; the admin says so explicitly.
- `ThresholdOut` always returns the resolved values.
- `REPLAY` thresholds stay seed-owned and immutable through the API (ADR-0010).

Migration backfill for existing rows (D-61): the metric mapping above, and
`impact_tier = IMPACTFUL` for a row that was already an **enabled trigger rule**,
so the pre-v0.2 workspace shows the same alerts on day one. The seeded
`GULF-GUST-01` is a trigger rule and therefore starts `IMPACTFUL`; if the demo
wants it advisory, that is a new appended version, not a data edit.

### 3.2 Derivation at read

| Source | `impact_tier` | `classification_source` | `hazard_class` |
|---|---|---|---|
| Internal alert with its cited threshold row | that row's `impact_tier` | `RULE_THRESHOLD` | that row's `hazard_class` |
| Internal alert whose threshold row cannot be loaded (should not happen) | `ADVISORY` | `UNCLASSIFIED` | from `rule_facts.metric` via the metric mapping, else `UNKNOWN` |
| Official warning (non-overlay), map hit | map row | `EVENT_TYPE_MAP` | map row |
| Official warning, no map hit | `ADVISORY` | `UNCLASSIFIED` | `UNKNOWN` |
| Overlay provider (`gdacs`) | `ADVISORY` (forced) | `EVENT_TYPE_MAP` / `UNCLASSIFIED` | map value, else `UNKNOWN` |

The presentation enums are wider than the configuration enums:
`AlertHazardClass` adds `UNKNOWN` and `AlertImpactTier` adds `UNKNOWN`, because a
row that could not be classified must still render (C-09). `UNKNOWN` is always
advisory context: hidden by default, counted, never promoted to `IMPACTFUL`.
Overlay providers are never `IMPACTFUL`, regardless of the event type (D-56,
BR-11).

The two list endpoints also publish the derived `hazard_class`/`impact_tier`
(`InternalAlertOut`, `WarningOut`) so a client can filter the full list without a
second call; the full derivation block (provenance, candidates, orders, weather
evidence, linked case) is on the alert detail (§3.5). Publishing the fields does
not filter the list: a v0.2 list still returns every alert (D-61).

### 3.3 The event-type map (normative in `specs/07` §5.6)

`specs/07` §5.6 is the authoritative event-type → hazard-class/impact-tier map;
it is data, loaded from `src/fixtures/warnings/event_type_map.json`, and this ADR
deliberately does not restate its keyword rows (a second copy would drift).
`alert_type` is casefolded and accent-stripped, and the map's first matching row
wins.

The contract-level rules, which do not depend on the keywords:

- only the six mapped event families may make an official warning `IMPACTFUL`;
- an unmapped/unparseable event type is `UNKNOWN`/`ADVISORY`: visible in the
  hidden count, never dropped and never promoted on a guess;
- an overlay provider is always `ADVISORY` context, whatever the map says
  (D-56);
- changing a keyword or language is a new versioned fixture, not an inline edit
  and not a code change.

The map classifies presentation only and never sets severity, urgency, priority,
compliance or case state.

### 3.4 The workspace lens

Default predicate: `impact_tier = IMPACTFUL` AND `context_only = false` AND
`status ∈ {ACTIVE, UPDATED}`. It is a **lens**, never a deletion. The workspace
returns mutually exclusive hidden counts for the same region/mode and the active
window:

| Count | Definition |
|---|---|
| `advisory_count` | tier `ADVISORY`, non-overlay, classified, `ACTIVE`/`UPDATED` |
| `context_count` | `context_only = true` (registered overlay provider) |
| `unknown_count` | non-overlay alert whose class or tier is `UNKNOWN` |

The three are disjoint and cover every hidden `ACTIVE`/`UPDATED` alert. The
`windows` block adds the count of impactful alerts in each acquisition window
(`active_now`, `next_24h`, `next_72h`, `all`) so the "show all" control can
label what it would reveal. A hidden row is always reachable through
`tier=ALL`; a quiet board is never an all-clear.

The lens changes no fact: it does not filter correlation, `priority_score`, the
compliance gate, the notifications or `/regions/{region_id}/alerts`. A test
toggles the lens and asserts the case set and scores are identical.

### 3.5 The alert detail

`GET /regions/{region_id}/alerts/{alert_id}` resolves either fact type and
returns an `impact` block:

- `hazard_class`, `impact_tier`, `classification_source`;
- `rule_id`, `threshold_id`, `threshold_version` for an internal alert;
- `weather_evidence` (provider, fetched-at, validity, point, forecast values,
  ingestion run) for an internal alert; `null` for an official warning;
- `candidate_species[]`, `matching_orders[]`, `linked_case`;
- `context_only`, `presence_known`, `excluded_unknown_presence`,
  `excluded_unknown_susceptibility`, `basis[]` and a fixed `note`.

`candidate_species[]` is the deterministic intersection:

1. **Present** — a `species_distributions` row for the region in the mode with
   `presence_status ∈ {NATIVE, INTRODUCED, CULTIVATED}`. `UNCERTAIN` and
   `UNKNOWN` are not presence (BR-02) and are counted in
   `excluded_unknown_presence`.
2. **In an ACTIVE order** — a `ProcurementDemand` with `status = ACTIVE`, the
   same `species_id`, in the mode, and either `scope = REGIONAL` with this
   `region_id` or `scope = GLOBAL` (D-69 adds `PRECIP` to the susceptibility
   key set, so a rain-driven alert still has candidates).
3. **Susceptible** — when the alert's class has a susceptibility key
   (`WIND`, `STORM`, `FLOOD`, `PRECIP`, `FIRE`), the distribution's key must be
   present (`LOW`, `MEDIUM` or `HIGH`); the value is returned so the UI can rank
   or explain it, but it is not a new threshold. A missing key is `UNKNOWN` and
   is excluded, counted in `excluded_unknown_susceptibility`, never treated as
   "not susceptible". For `OTHER`/`UNKNOWN` there is no dimension: the list is
   the presence ∩ order set with `susceptibility = UNKNOWN` and a `basis` reason,
   never an empty "none available" list (D-69).

`matching_orders[]` returns the ACTIVE orders behind step 2 with
`target`, `received`, `potential`, `remaining`, `unit` and `progress_state`
(D-62/D-68), ordered `REGIONAL` before `GLOBAL`, then `period_start`, then
`demand_id`. If the region has no presence rows at all, `presence_known = false`
and the note says presence is `UNKNOWN`, not absent. None of this is ever
rendered as "no wood here".

---

## 4. Decision 3 — D-62: the orders ledger

**`ProcurementDemand` becomes one line of an endless per-species ledger:
`scope` (`REGIONAL`/`GLOBAL`), `period` (`MONTH`/`QUARTER`/`YEAR`), `period_start`
(the first day of the period), and a nullable `region_id` that is null exactly
when `scope = GLOBAL`. The target is `quantity` + `unit`. Rows are never deleted.
Progress is derived from case species lines and global and regional rows are
never summed together.**

### 4.1 Schema

- `scope` `VARCHAR(16) NOT NULL`, `CHECK (scope IN ('REGIONAL','GLOBAL'))`,
  default `REGIONAL`.
- `period` `VARCHAR(16) NOT NULL`, `CHECK (period IN ('MONTH','QUARTER','YEAR'))`,
  default `MONTH`.
- `period_start` `DATE NOT NULL`, `CHECK` that it is the first day of the
  declared period (month day 1; quarter month ∈ {1,4,7,10} and day 1; year
  month 1 and day 1). The API validates the same rule and returns `422`.
- `region_id` becomes nullable with
  `CHECK ((scope = 'REGIONAL' AND region_id IS NOT NULL) OR (scope = 'GLOBAL' AND region_id IS NULL))`.
- Unique business key on
  `(mode, species_id, scope, region_id, period, period_start)` using
  `UNIQUE NULLS NOT DISTINCT` (PostgreSQL 16, the pinned image
  `postgis/postgis:16-3.4`). A plain unique index would treat every `GLOBAL`
  row's `NULL` region as distinct and allow duplicates.
- `quantity > 0`, `unit` length and priority bounds are unchanged. `target_date`
  stays; it is a business date, while `period_start` is the ledger key.

Backfill of the 11 existing rows: `scope = REGIONAL`, `period = MONTH`,
`period_start = date_trunc('month', target_date)`, `region_id` unchanged. The
11 seeded rows are distinct on the new key; the migration re-checks and fails
before creating the index if not.

### 4.2 Mutation route and authorization

`POST /demands` and `PATCH /demands/{demand_id}` are already global paths; they
are the mutation routes for both scopes and need no new nested route (the P1-09
"still to be settled" point). Authorization:

| Scope | Create / edit / status change |
|---|---|
| `REGIONAL` | `specs/06` §2 order-row role (`admin`/`specialist`/`manager`) and the region must be in the caller's scope; a non-`ACTIVE` status needs manager/admin. |
| `GLOBAL` | The same order-row role (`admin`/`specialist`/`manager`). A GLOBAL row has no region to intersect, so the check is role-only for that row and every write is audited. This is the matrix as written; if the owner wants GLOBAL rows ADMIN-only, that is a new decision, not a silent implementation rule (R17). |

The region endpoint `/regions/{region_id}/demands` keeps returning **regional
rows only**; GLOBAL rows are read through `/overview/orders?scope=GLOBAL`
(specs/04 P1-09: "reading GLOBAL rows belongs to the reporting exception of
P1-01"). No mixed-region operational list is created, so D-34 is not weakened
beyond the named reporting exception.

Editing is audited by the existing `demand.created` / `demand.updated` rows,
whose `after` summary gains `scope`, `period`, `period_start` and the nullable
`region_id`. There is no delete route; `CANCELLED` stops correlation and keeps
history.

### 4.3 Derived progress (BR-12, D-68)

For one ledger row in `mode` and its period `[period_start, period_end)`:

- **target** = `quantity` in `unit`.
- **received** = Σ `case_species_lines.acquired_volume_m3` over lines with
  `demand_id = row.id` whose case is `CLOSED` and whose `closed_at` falls inside
  the period. A terminal case with no lines contributes nothing (its case-level
  volume is never attributed implicitly).
- **potential** = Σ `case_species_lines.expected_volume_m3` over lines with
  `demand_id = row.id` whose case is non-terminal.
- **remaining** = `target − received − potential`. A negative value means the
  open pipeline already over-covers the target: it is returned negative and
  shown as over-order, never clamped to zero.
- A line with `demand_id = null` (manual case) contributes to the case and to no
  ledger row; BR-12 says each line counts exactly once.
- **D-68, m³ only:** progress is computed only when `unit` is `m³`. A row in any
  other unit reports `progress_state = UNKNOWN`, `received`/`potential`/
  `remaining` null, a fixed `progress_note` naming the unit, and is excluded
  from every m³ aggregate (`VolumeTotals.excluded_non_m3_orders`). There is no
  conversion table and no silent coercion.
- `progress_state` is `KNOWN` when the row is m³ (0 is a real zero when no line
  contributes) and `UNKNOWN` when the unit is not m³.
- A `GLOBAL` row's progress is summed from its own lines, whatever region the
  case belongs to: the row is the attribution point, and each line names at
  most one row. Regional and global rows are never summed together, and a
  partial scope (`scope_complete = false`) is labelled by the envelope rather
  than by changing a row's figures.
- `VolumeTotals` (overview totals) is `KNOWN` only when at least one m³ row
  contributed; an empty or entirely non-m³ set is `UNKNOWN`, never a
  zero-progress all-clear.

Global and regional rows are returned in separate lists/tables and as separate
`VolumeTotals` objects. **No response adds a global total to a regional total.**
A case line belongs to at most one row, so summing them would double count.

### 4.4 Correlation is unchanged

`build_snapshot` matches `ACTIVE` demands by `region_id`. A `GLOBAL` row has
`region_id = null` and therefore creates no automatic case; it is a portfolio
target and a manual-case reference. This is a deliberate consequence, not an
oversight: making global rows correlate would change P1-10/BR-04 beyond the
owner's decision. `ACTIVE` remains the only correlating status (BR-04).

---

## 5. Decision 4 — D-63: multi-species cases

**A case itemises several species in `case_species_lines`. `POST /cases`
accepts optional `species_lines[]`; lines are replaced while the case is
non-terminal using the case `version`; over-ordering is a non-blocking warning;
on `CLOSED` the sum of acquired line volumes must equal the case
`acquired_volume_m3` when lines exist.**

### 5.1 Table

`case_species_lines`:

| Column | Type | Rule |
|---|---|---|
| `id` | uuid PK | |
| `opportunity_id` | uuid FK → `acquisition_opportunities.id` `ON DELETE RESTRICT` | indexed |
| `species_id` | uuid FK → `timber_species.id` `ON DELETE RESTRICT` | |
| `demand_id` | uuid FK → `procurement_demands.id` `ON DELETE RESTRICT`, nullable | manual case without an order |
| `expected_volume_m3` | `numeric(12,3)` nullable, `>= 0` | nullable = not stated, never 0 |
| `acquired_volume_m3` | `numeric(12,3)` nullable, `>= 0` | nullable = not recorded, never 0 |
| `unit` | `varchar(16) NOT NULL DEFAULT 'm³'` | v0.2 supports m³ only: `CHECK (unit = 'm³')` |
| `mode` | `varchar(8) NOT NULL` | must equal the case mode (service guard + test) |
| `created_at` | timestamptz NOT NULL | |

Unique `(opportunity_id, species_id, demand_id)` with `NULLS NOT DISTINCT`, so a
case cannot carry two demand-less lines for the same species. `acquired` on a
line is reconciled on close; the case total remains the export authority (D-40).

### 5.2 Create

`ManualCaseCreate.species_lines[]` (optional; 1…20 when present) with
`species_id`, optional `demand_id`, optional `expected_volume_m3`:

- A manual case may omit `demand_id` and may omit it on every line (P1-10
  unchanged).
- `422 SPECIES_NOT_PRESENT_IN_REGION` when the species has **no**
  `species_distributions` row for the case region in the mode. A row whose
  `presence_status` is `UNKNOWN`/`UNCERTAIN` is accepted: unknown is not absent
  (C-09), and the catalogue list only exposes species with a presence row.
- A `demand_id` from another mode, another species, another region, or a GLOBAL
  row is accepted only when the row's `species_id` matches and the row is in the
  same mode; otherwise `422`.
- Over-target is allowed. The response carries `over_target: boolean` and a
  `warnings[]` list with `OVER_TARGET` (and the species/order it concerns). It
  is a warning, never a rejection, and never changes priority, compliance or the
  score.
- `CASE_OPEN`: effective creation = role (`admin`/`specialist`/`manager`) **and**
  the per-user grant (D-65). `403` when either is missing.

### 5.3 Replace

`PUT /cases/{id}/species-lines` with `{version, lines[]}` replaces the line set
of a non-terminal case. `version` is the **case** version (D-48); lines have no
version of their own, so a stale token is `409 STALE_VERSION` and the whole
request is atomic. A line may carry its existing `id` to keep identity; lines
omitted from the payload are removed. Every edit writes one
`case.species_lines_updated` audit row with the before/after line summaries.
On a terminal case the request is `409 CASE_TERMINAL`. `403`/`404` follow D-54.

### 5.4 Close invariant

The close transition (`POST /cases/{id}/transition`, `to = CLOSED`) may carry
`species_lines[]` of `{id, acquired_volume_m3}` (`SpeciesLineCloseInput`). When
the case has at least one line, the transition is `422
SPECIES_LINE_TOTAL_MISMATCH` unless the sum of the supplied per-line acquired
volumes equals `acquired_volume_m3`. Nothing is written when the check fails.
The per-line close input is rejected on a loss close and on every non-`CLOSED`
transition. `acquired_volume_m3` stays the case-level export value; lines never
add or reorder export columns.

> **Resolved 2026-12-07:** `specs/03` §11 now states `422
> SPECIES_LINE_TOTAL_MISMATCH` for a close-sum mismatch (semantic validation),
> keeping `409` for a stale `version` or a terminal case. Spec and contract
> agree; implementation returns one code.

### 5.5 No double counting and no compliance change

Each line belongs to one case and at most one demand row. The v1 compliance
checklist stays case-level; a multi-species case needs one passing review
exactly as before. Per-species evidence is OD-17, not a v0.2 requirement.

---

## 6. Decision 5 — D-64: outcome and contractor attribution

**`outcome` is derived at read time; no status value is added. A nullable
`awarded_contractor_id` is set or cleared by an audited field action while the
case is non-terminal; `NULL` renders `UNKNOWN`. Contractor performance is
derived from closed, awarded cases.**

### 6.1 Outcome

Computed on every read, never stored (`specs/03` §5.1):

| Status | Acquired | `outcome` |
|---|---|---|
| `DETECTED` … `APPROVED` (all non-terminal statuses) | any | `ONGOING` |
| `CLOSED` | `> 0` | `SUCCESS` |
| `CLOSED` | `0` or null | `FAILED` |
| `UNAVAILABLE`, `REJECTED`, `DISMISSED`, `EXPIRED` | any | `FAILED` |

The state diagram, guards and transition matrix are untouched. Mapping to the
D-40 export buckets is one-to-one in intent (`SUCCESS` ↔ `ACQUIRED`; `FAILED` ↔
`REJECTED`/`DISMISSED`/`EXPIRED`/`UNAVAILABLE`/`CLOSED_WITHOUT_ACQUISITION`;
`ONGOING` ↔ `IN_PROGRESS`) but `outcome` is **not** added to the export.

### 6.2 Award

- `acquisition_opportunities.awarded_contractor_id` uuid FK →
  `contractors.id` `ON DELETE RESTRICT`, nullable, partial index where not null.
- `PUT /cases/{id}/awarded-contractor` with `{contractor_id|null, version?}`.
  Roles are the D-39 set: `specialist`/`manager` with region access; `admin`
  alone is `403` (a multi-role account that also holds specialist/manager may
  proceed). The award is **not** a transition: it changes no status, priority,
  compliance, eligibility or shortlist rank.
- The contractor must exist in the same mode and be visible to the caller
  (coverage in a region in the caller's scope); otherwise `422`. Approval status
  is **not** a gate: the field records what happened, it does not authorize a
  purchase (BR-01/BR-03).
- Non-terminal only. A terminal case is `409`; a supplied stale `version` is
  `409 STALE_VERSION`; an unknown case is `404`; out-of-scope is `403` (D-54).
- Setting writes `case.awarded_contractor_set`; clearing writes
  `case.awarded_contractor_cleared` with the cleared value in `before`, both
  `actor_type = USER` with actor, before/after and the request id. Every
  successful write bumps the case version. `version` is optional; when supplied
  it is enforced.
- Migration backfill: the earliest contractor-linked `Communication`
  (`occurred_at`, then `created_at`, then `id`, same mode) becomes the attributed
  contractor for an existing case. A case with no such communication stays
  `NULL` and renders `UNKNOWN`; the backfill invents nothing.

### 6.3 Derived contractor performance

Performance is computed from cases with `awarded_contractor_id = C` and status
`CLOSED`: case count, success count (`acquired > 0`), acquired volume total,
mean `lead_time_hours` (only rows with a non-null value, count shown as the
denominator). A contractor with no closed awarded case renders `UNKNOWN`, never
`0`. The figure is context beside the shortlist, never an eligibility source or
ranking key (P1-12).

---

## 7. Decision 6 — D-65: read-only users and `CASE_OPEN`

**`users.permissions` is a JSONB allowlist defaulting to `[]`. Effective case
creation = role check AND the `CASE_OPEN` grant. An admin creates and patches
accounts; passwords are Argon2id-hashed server-side and never echoed, logged or
audited. Accounts are never deleted.**

### 7.1 Model and backfill

`users.permissions JSONB NOT NULL DEFAULT '[]'` with a type check. Migration
`0007` backfills **existing** rows with `["CASE_OPEN"]` so the seeded demo path
and AC-06/AC-09 keep working. Accounts created afterwards start `[]`. Only
`CASE_OPEN` is defined in v0.2; an unknown value is `422`, and permissions are
never accepted from a client on an operational request or a token claim.

### 7.2 Authorization

- `POST /cases` requires `role ∈ {admin, specialist, manager}` **and**
  `CASE_OPEN`, plus the normal region scope. Either check failing is `403`.
- The grant never widens role or region scope and applies only to case creation;
  assignment, transitions, evidence and compliance stay role-scoped (specs/06
  §2).
- The principal (roles, region scope, permissions) is re-read from the user row
  on every request; the access token carries no permissions claim, so a grant or
  revocation applies on the next request. A deactivated account is refused on
  its next request.
- Implementation note: `app/auth/permissions.py` is the single implementation
  (`CASE_OPEN`, `normalize_permissions`, `effective_permissions`,
  `has_permission`, `require_permission`), and `CurrentUser` carries both the
  stored grants and the effective ones so `/auth/me` can show the difference.
  Feature modules import it; none re-reads the JSONB column itself.

### 7.3 Administration

- `GET /admin/users` (ADMIN only): paginated, optional `q`, `active`, `role`.
  Returns `UserOut` without `password_hash`.
- `POST /admin/users`: `username`, `display_name`, `password`, `roles`
  (≥ 1, lowercase storage values `admin`/`specialist`/`manager`), `region_ids`
  (LIVE ids or `["*"]`; `["*"]` only with the `admin` role, D-47), optional
  `permissions`. `201` returns `UserOut`. A duplicate username is `409`; an
  invalid role/region/permission or a password below the floor is `422`.
  The password is hashed with Argon2id and never appears in the response,
  a log line or the audit `before`/`after`.
- `PATCH /admin/users/{user_id}`: only `display_name`, `active`, `roles`,
  `region_ids`, `permissions`. No `username`, no password (`422` as an unknown
  property), no delete. An empty patch is `422`.
- Audit: `user.created` / `user.updated`, one row per write, `actor_type = USER`,
  with actor, target user id, username and the changed fields; the password is
  never in the payload.
- `404` for an unknown user id; `403` for a non-admin before any id resolution
  (specs/06 §2). `GET /auth/me` returns `permissions` (stored grants) and
  `effective_permissions` (what the server will honour, e.g. `CASE_OPEN` only
  when the role also permits creation), so the UI can disable what the server
  would reject.

There is no self-service password change or reset in v0.2 (specs/04 §4).

---

## 8. Decision 7 — D-66: weather as evidence

**There is no standalone weather destination. The workspace defaults to
impactful alerts + open cases; weather, points, region, species and contractor
layers are opt-in. The time selector is acquisition-shaped. Weather ingestion,
endpoints and provenance are unchanged.**

No contract removal: `/regions/{region_id}/points`,
`/regions/{region_id}/weather/forecast` and the OWM tile routes stay published
and keep running. The workspace response carries no forecast or point payload;
weather values are read by the alert detail from the existing endpoints and the
`AlertWeatherEvidence` block. `GET /regions/{region_id}/workspace` takes
`window ∈ {now, next_24h, next_72h, all}` and `as_of`:

| `window` | Alert predicate (in addition to the lens) |
|---|---|
| `now` | `valid_from <= as_of AND (valid_to IS NULL OR valid_to >= as_of)` |
| `next_24h` | `valid_from <= as_of + 24h AND (valid_to IS NULL OR valid_to >= as_of)` |
| `next_72h` | `valid_from <= as_of + 72h AND (valid_to IS NULL OR valid_to >= as_of)` |
| `all` | no validity bound |

`as_of` defaults to the mode clock (the REPLAY scenario clock in REPLAY), so a
replay is deterministic. Cases and orders in the workspace are not time-filtered;
the window applies to alerts. `windows` reports the impactful count in each
window. `freshness` is the compact per-provider feed state for the region. The
map's weather horizon control (`NOW`, `+24h`, `+48h`, `+72h`) remains a
weather-layer control once that opt-in layer is on (AC-02).

---

## 9. Decision 8 — D-67/D-69: knowledge base and seed coverage

**`species_distributions` gains `habitat`, `hazard_susceptibility` and
`salvage_suitability` as demo-curated broad reference data. Every region gets a
checked seed floor, and the seed prints a coverage report.**

### 9.1 Columns

- `habitat` `text NULL` — short qualitative text.
- `hazard_susceptibility` `JSONB NOT NULL DEFAULT '{}'` — object keyed by
  `WIND`, `STORM`, `FLOOD`, `PRECIP`, `FIRE` (D-69 adds `PRECIP` to the four
  keys D-67 listed; the four are a minimum, not an exhaustive enum); values
  `LOW`, `MEDIUM`, `HIGH`. Keys are optional; a missing key is `UNKNOWN`, never
  "not susceptible" (specs/03 §2.1). Validated at write;
  `jsonb_typeof = 'object'` is also a DB check.
- `salvage_suitability` `text NULL` — short qualitative text.
- The source reference uses the **existing** `provenance` object (`source`,
  `url`, `accessed_at`, `resolution`, `note`) and `last_reviewed_at`; no new
  source column is added. The curated source/date are exposed by the existing
  `source`/`source_url`/`accessed_at`/`last_reviewed_at` fields.
- The profile is labelled A-17 reference data: not an ecological, commercial or
  legal claim. No candidate species, order or compliance decision may be inferred
  from it beyond the deterministic intersection in §3.5.

### 9.2 Seed coverage (checked invariant)

`./app.sh seed` prints one line per region and a test asserts it:

| Guarantee | Purpose |
|---|---|
| ≥ 6 present species (`NATIVE`/`INTRODUCED`/`CULTIVATED`) | a region can offer candidates |
| ≥ 2 `ACTIVE` orders, at least one in m³ | the ledger has a target |
| ≥ 1 enabled `IMPACTFUL` LIVE rule | the lens has something impactful to show |
| ≥ 1 `APPROVED` + verified `SALVAGE` + `RESTRICTED_MATERIAL` contractor | the shortlist can pass its hard gates |
| ≥ 1 open REPLAY case (S1/S2, synthetic) | the replay demo opens on a case |

The current gaps are closed by adding distributions for CHN-YUN and IND-WGH,
LIVE rules for those regions, a restricted-material qualification per region, a
second `ACTIVE` order for SAM-AMZ, and one open REPLAY case. The seed also
populates `PRECIP` susceptibility for the seeded species so a rain-driven alert
has candidates (D-69). The coverage report is printed, never silently assumed;
`SeedDataError` on an unmet guarantee is the fail-closed behaviour.

---

## 10. API contract deltas (frozen in `openapi.yaml`)

### 10.1 New paths and operations

| Path | Op | Roles | Response |
|---|---|---|---|
| `/overview/overview` | `GET` | admin/manager/specialist | `OverviewResponse` (KPIs + month/quarter/year totals) |
| `/overview/regions` | `GET` | same | `OverviewRegionsResponse` |
| `/overview/cases` | `GET` | same | `OverviewCasesResponse` (`outcome_group`) |
| `/overview/orders` | `GET` | same | `OverviewOrdersResponse` |
| `/overview/contractors` | `GET` | same | `OverviewContractorsResponse` |
| `/overview/contractors/{contractor_id}` | `GET` | same | `OverviewContractorDetailResponse` |
| `/regions/{region_id}/workspace` | `GET` | same | `WorkspaceResponse` |
| `/regions/{region_id}/alerts/{alert_id}` | `GET` | same | `AlertDetailResponse` |
| `/cases/{id}/species-lines` | `PUT` | role + scope | `Case` |
| `/cases/{id}/awarded-contractor` | `PUT` | specialist/manager | `Case` |
| `/admin/users` | `GET`, `POST` | admin | `UserListResponse` / `UserOut` |
| `/admin/users/{user_id}` | `PATCH` | admin | `UserOut` |

Counts: **53 → 65 paths, 61 → 74 operations**, `info.version` 0.1.0 → 0.2.0.
Every `/overview/*` operation is tagged `overview`; the tag is declared at the
document root and described as read-only.

### 10.2 Changed schemas

| Schema | Delta |
|---|---|
| `Case` | `+ species_lines[]`, `+ outcome`, `+ awarded_contractor` (nullable), `+ over_target`, `+ warnings[]`; all required on read |
| `CaseDetail` | inherits the above through `allOf`; no new required field of its own |
| `ManualCaseCreate` | `+ species_lines[]` (optional, 1…20) |
| `TransitionRequest` | `+ species_lines[]` close input (optional, CLOSED only) |
| `DemandCreate` / `DemandOut` / `DemandUpdate` | `region_id` nullable; `+ scope`, `+ period`, `+ period_start`; `DemandOut` gains `received`, `potential`, `remaining`, `progress_state`, `progress_note` |
| `ThresholdCreate` / `ThresholdOut` | `+ hazard_class`, `+ impact_tier` (optional on write, resolved on read) |
| `InternalAlertOut` / `WarningOut` | `+ hazard_class`, `+ impact_tier` (derived, read-only) |
| `DistributionIn` / `DistributionOut` / `PresenceOut` | `+ habitat`, `+ hazard_susceptibility`, `+ salvage_suitability` |
| `ContractorSummary` / `ContractorDetail` | `+ performance` (derived; closed awarded cases only, denominator explicit) |
| `UserResponse` / `UserOut` / `UserCreate` / `UserUpdate` | `+ permissions`, `+ effective_permissions` (response); roles/region_ids/permissions on write; no password on patch |
| `Case` queue list | `GET /regions/{region_id}/cases` gains `outcome_group` |

New supporting schemas: `OverviewResponse`, `OverviewRegionsResponse`,
`OverviewCasesResponse`, `OverviewOrdersResponse`, `OverviewContractorsResponse`,
`OverviewContractorDetailResponse`, `WorkspaceResponse`, `AlertDetailResponse`,
`AlertImpact`, `AlertWeatherEvidence`, `AlertLinkedCase`, `SpeciesLine`,
`SpeciesLineCreate`, `SpeciesLineInput`, `SpeciesLinesUpdate`,
`SpeciesLineCloseInput`, `CaseWarning`, `AwardedContractorUpdate`, `UserOut`,
`UserListResponse`, `UserCreate`, `UserUpdate`, `ReportingScope`, `VolumeTotals`,
`OrderScope`, `OrderPeriod`, `OrderProgressState`, `CaseOutcome`, `OutcomeGroup`,
`HazardClass`, `AlertHazardClass`, `ImpactTier`, `AlertImpactTier`,
`ClassificationSource`, `HazardSusceptibility`, `ContractorRef`,
`ContractorPerformance`, `UserPermission`, `UserRoleValue`.

### 10.3 Invariants applied to the file

- Valid YAML, no duplicate keys, no dangling `$ref`.
- Existing paths, operations and schema properties are not removed or renamed.
  The intentional shape changes are `Case`/`DemandOut` gaining **required** read
  fields and `region_id` becoming nullable; both are listed here because they
  are not purely additive for a strict client validator.
- New response envelopes reuse the shipped conventions: `generated_at`, `mode`,
  `count`/`total`/`page`/`page_size`, the `Problem` error envelope and the
  existing parameter components.
- `mode` defaults to `LIVE` on every new read (D-35).

---

## 11. Consequences

### 11.1 One additive migration

`0007_alert_first_tracking` (down_revision `0006_document_metadata`):

1. `users.permissions` + `["CASE_OPEN"]` backfill.
2. `rule_thresholds.hazard_class` / `impact_tier` + metric/enabled-rule backfill
   + checks.
3. `procurement_demands` scope/period/period_start, `region_id` nullable, the
   scope/region check and the `NULLS NOT DISTINCT` unique index.
4. `case_species_lines` created.
5. `acquisition_opportunities.awarded_contractor_id` + earliest-communication
   backfill.
6. `species_distributions.habitat` / `hazard_susceptibility` /
   `salvage_suitability`.

All changes are additive except `region_id NOT NULL → NULL` (a widening) and the
new unique index (which fails closed if existing rows collide). Downgrade drops
the new columns, the new table and the index and restores `NOT NULL` after
checking for null regional rows.

### 11.2 No new runtime component

No service, container, queue, cache, scheduled rollup, dependency or AI call.
The overview aggregates are SQL over the existing tables and `specs/06` NFR-09
states this explicitly. The worker, logs, ingestion and resource budget are
unchanged.

### 11.3 Acceptance re-runs

- **AC-02** — workspace defaults, data layers and the acquisition window.
- **AC-09** — `CASE_OPEN` default-deny, grant/revoke immediacy, user audits.
- **AC-17** — every new query is mode-scoped; `case_species_lines.mode` follows
  the case; REPLAY uses the scenario clock for `as_of`.
- **AC-20** — five regions only, no new operational scope; `/overview/*` is the
  only new cross-region read and never implies coverage.
- New: **AC-24…AC-28** (impact lens, ledger, multi-species/outcome, global
  read-only/users, contractor attribution).

### 11.4 Unchanged

- The D-40 export row, aggregate and CSV columns are byte-for-byte unchanged;
  `outcome` and species lines do not enter the export.
- The case status enum, transition matrix, compliance v1 gate, priority score,
  correlation and notification types are unchanged.
- The warning and weather endpoints, ingestion and provenance are unchanged.
- No spec is edited by this task; the v0.2 text already exists. `docs/plans/`
  and `docs/specs/10` remain orchestrator-owned.

---

## 12. Alternatives rejected

| Alternative | Why rejected |
|---|---|
| Region-scoped overview only (no global family) | Does not answer the brief's global tab; a union of five region screens cannot state `scope_complete` honestly. |
| Materialised reporting views or a rollup worker | Adds an always-on component and a refresh lag for a five-region demo; violates NFR-09's minimum-use rule. |
| Store `impact_tier` on `WeatherAlert`/`WarningVersion` | Contradicts D-61, freezes a configuration-derived display attribute into an immutable fact and forces a rewrite on reclassification. |
| Add `CONTEXT` as a third configuration tier | The owner locked two values; `context_only` + `UNKNOWN` presentation carries the overlay/unclassified rules without changing the config vocabulary. |
| Convert non-m³ order units | D-68: no conversion table; a converted figure would be an invented fact (C-16). Non-m³ rows are `UNKNOWN` and excluded from m³ totals. |
| Add only the four susceptibility keys D-67 listed | D-69: `PRECIP` is added so a rain-driven alert has candidates; a missing key is still `UNKNOWN`, never "not susceptible". |
| A separate `orders` table | Duplicates `ProcurementDemand`'s target/unit/priority and splits correlation; the ledger is the existing entity. |
| Sum global + regional orders | Double counts: a line belongs to one row, and a global target is not a regional allocation. |
| Put species volumes on `OpportunityDemand` | That table is a correlation link without quantities and is not the case's itemisation; a new line table is the honest model. |
| Per-line version token | D-48 already defines one case `version`; a second token would allow a line write to race a transition. |
| Store `outcome` as a status | Changes the frozen enum and the state machine; the outcome is a read-model group of existing states. |
| Per-species compliance checklist | OD-17; v0.2 keeps the case-level v1 gate to avoid inventing legal evidence rules. |
| Role-only create permission | Violates D-65; a default read-only user must be denied without a grant. |
| Generate passwords or seed them in git | C-10 / D-47; the admin supplies the initial password and the hash never leaves the server. |
| Add a weather destination endpoint | D-66 makes weather evidence; the existing read endpoints already serve it. |

---

## 13. Risks and open items

| # | Risk | Mitigation / status |
|---|---|---|
| R1 | Global aggregates leak cross-region data | One scope helper for every `/overview` query; negative tests per role; `scope_complete` and the empty-scope note. |
| R2 | The lens becomes a silent filter | Mutually exclusive hidden counts + `windows`; `UNKNOWN` rendered as advisory context; test toggling the lens and comparing cases/scores. |
| R3 | Overlay events accidentally become impactful | Forced `ADVISORY` + `context_only` for registered overlay providers; test every overlay row. |
| R4 | A non-m³ row is read as zero | D-68: `progress_state = UNKNOWN`, null figures, `progress_note`, excluded from `VolumeTotals`; test every unit branch. |
| R5 | Global orders double count or look regional | Separate tables/lists and separate `VolumeTotals`; a global row carries `region_id = null`; no endpoint sums them. |
| R6 | GLOBAL orders never correlate automatically | Intentional (P1-10 unchanged); a global row is a portfolio target and a manual-case reference. Recorded for the demo script. |
| R7 | Unique index on existing demands | 11 seeded rows, verified distinct on the new key; the migration fails before the index if not. |
| R8 | `UNIQUE NULLS NOT DISTINCT` requires PostgreSQL 15+ | Pinned image is `postgis/postgis:16-3.4`; verified in this repo's Compose file. |
| R9 | Close mismatch confuses the operator | `422 SPECIES_LINE_TOTAL_MISMATCH` names the expected and actual totals; the UI shows the delta before confirmation (specs/08 §4.5). |
| R10 | Award roles differ from Admin expectations | **Resolved 2026-12-07:** `specs/06` §2 now carries the row — `SPECIALIST`/`MANAGER` scoped to the case region, `ADMIN` alone `403` — plus the rule that the award is an audited field action, not a transition. |
| R11 | Last-admin self-lockout via PATCH | Not a decision; no extra policy is invented here. Recorded as an operational risk for the admin UI; the API allows deactivating the acting account. |
| R12 | Password leakage through logs/audit | Explicit test: no password in a response body, log line or audit payload; `writeOnly` in the schema. |
| R13 | Seed coverage is asserted only at seed time | A test asserts the invariant; re-run after any fixture edit; no silent pass. |
| R14 | `Case`/`DemandOut` required-field growth breaks a strict client | Intentional v0.2 shape; `info.version` 0.1.0 → 0.2.0 and the change is listed in §10.2. |
| R15 | Global reporting performance | Five regions, bounded aggregates, no per-row N+1; existing/new indexes only; NFR-05 p95 is measured in AC-18. |
| R16 | Two implementations of the "impact" name (`HazardClass` vs `AlertHazardClass`) | Deliberate: configuration has no `UNKNOWN`; presentation does. Shared fixtures/tests assert the mapping between them. |
| R17 | A GLOBAL order row has no region, so the region part of the order-row authorization cannot apply | **Resolved 2026-12-07 by D-62:** a GLOBAL row is role-checked only (`ADMIN`/`SPECIALIST`/`MANAGER` per `specs/06` §2) and every write is audited; the same permit as a regional row, not a widening of region scope. If the owner later wants GLOBAL rows ADMIN-only, that is a new decision. |

**Open decision:** OD-17 (per-species compliance evidence) remains open and
blocks nothing in v0.2: the case-level gate is explicit. OD-18 is resolved by
D-68.

---

## 14. Testing implications

| Layer | What must be proven |
|---|---|
| Unit | Event-type map (every row, accents/casefold, `sand`/`dust` exclusion, unknown); tier derivation for internal/official/overlay; outcome table; `over_target`/`warnings[]`; progress formula including a negative `remaining` and every unit branch (D-68); candidate-species intersection including `OTHER`/`UNKNOWN` (D-69). |
| Migration | `0007` upgrades a `0006` database with the 11 demands, existing users, thresholds, cases and distributions; unique index holds; award backfill picks the earliest communication; no data changed beyond the documented backfills; downgrade works. |
| API | `/overview/*` role matrix and `scope_complete`; every response carries `scope`; empty scope is `200` + `UNKNOWN` volumes; no write verb exists; `PUT species-lines` 409/403/404 and atomic replacement; award 403/409/422/audit actions; transition line-sum 422; `POST /cases` without `CASE_OPEN` is `403`; `/admin/users` create/patch audit and password non-disclosure; `/auth/me` returns stored and effective permissions. |
| Contract | YAML parses; no duplicate keys; every `$ref` resolves; the operation count is 65/74; `Case` and `DemandOut` required fields match the server models. |
| Regression | AC-02/09/17/20 re-run; the case export row/aggregate is unchanged; correlation and priority counts are unchanged with the lens on or off. |

---

## 15. What the spec wave must state identically

The following are frozen strings/shapes. A spec, contract or implementation that
differs is a defect, not a preference.

1. **D-60** — `/overview/*` GET-only, scope-intersected,
   `scope{regions_included[], scope_complete, coverage_note}`, every row carries
   geographic attribution (`region_id`; null on a `GLOBAL` order row;
   `coverage_regions[]` on a contractor summary row — D-70), ADMIN/MANAGER
   complete, SPECIALIST union with `scope_complete = false`, empty scope is not
   an all-clear. Same exception family as D-36/D-37/D-43. Six operations,
   including the contractor detail.
2. **D-61** — config `hazard_class ∈ {WIND, STORM, FLOOD, PRECIP, OTHER}` and
   `impact_tier ∈ {IMPACTFUL, ADVISORY}`; presentation `AlertHazardClass` and
   `AlertImpactTier` add `UNKNOWN`; `context_only` for overlays; the `specs/07`
   §5.6 map reproduced verbatim; default predicate and the three hidden counts
   (`advisory_count`, `context_count`, `unknown_count`); the tier is never
   stored; the full list stays unfiltered.
3. **D-62** — `scope ∈ {REGIONAL, GLOBAL}`, `period ∈ {MONTH, QUARTER, YEAR}`,
   `period_start` first day, `region_id` null exactly for GLOBAL, unique
   `(mode, species_id, scope, region_id, period, period_start)`, never deleted,
   `remaining = target − received − potential` (negative allowed), received from
   CLOSED lines, potential from non-terminal lines, no cross-scope summing.
4. **D-63** — table `case_species_lines`, unique
   `(opportunity_id, species_id, demand_id)`, unit `m³`, case `version` token
   and `PUT`, `1..20` species lines, `422 SPECIES_NOT_PRESENT_IN_REGION`,
   non-blocking `over_target` + `warnings[]`, `422 SPECIES_LINE_TOTAL_MISMATCH`
   on close with per-line acquired inputs.
5. **D-64** — outcome values and the exact status map in §6.1;
   `awarded_contractor_id` nullable, audited set/clear while non-terminal,
   `NULL` = `UNKNOWN`; performance from closed awarded cases only; export
   unchanged; audit actions `case.awarded_contractor_set`/`_cleared`.
6. **D-65** — default `[]`, `CASE_OPEN` the only v0.2 grant, effective creation =
   role AND grant, seeded accounts backfilled, new accounts read-only,
   admin-only `GET/POST/PATCH /admin/users`, no delete, no password echo/log/audit,
   `permissions` + `effective_permissions` on `/auth/me`, re-read per request.
7. **D-66** — default presentation is impactful alerts + open cases; data layers
   default off; windows `now`/`next_24h`/`next_72h`/`all`; workspace carries
   `impactful_alerts`, `open_cases`, `hidden`, `windows`, `freshness` and the
   region's open regional orders; weather endpoints and ingestion retained; no
   standalone weather destination.
8. **D-67/D-69** — susceptibility keys `WIND`/`STORM`/`FLOOD`/`PRECIP`/`FIRE`,
   values `LOW`/`MEDIUM`/`HIGH`, missing key = `UNKNOWN`; candidate species
   definition in §3.5 (including the `OTHER`/`UNKNOWN` branch); the five seed
   floors in §9.2 and the printed coverage report.
9. **D-68** — progress is m³-only; `progress_state ∈ {KNOWN, UNKNOWN}`; non-m³
   rows keep target/status, report null `received`/`potential`/`remaining` and a
   `progress_note`, and are excluded from every m³ total; no conversion.

Also frozen: the `overview` tag; the 12 new paths / 13 operations; and the
`info.version` 0.2.0 bump.

---

## 16. Consequences for Phase 2

- **Advisory only, no schema coupling.** D-60…D-69 add no AI column, table,
  embedding or job. Phase 2 reads the same tables and endpoints through the
  existing `ai` module; it must never write `outcome`, `impact_tier`,
  `awarded_contractor_id`, order progress, permissions or compliance state.
- **Removable AI module.** Deleting the `ai` module and its routes leaves every
  v0.2 read and mutation working. Phase 1 imports no `google-genai`, reads no AI
  key and generates no text; fixed UI labels and rule explanations are
  deterministic strings.
- **Evidence, not authority.** A briefing may cite the derived impact block,
  candidate species and order progress, but the existing JSON-schema and
  referential-integrity validation still applies, and a human remains the
  decision maker. AI never changes a case state, priority, eligibility,
  compliance or permission.
- **No quota coupling.** The overview aggregates, the lens and the ledger are SQL
  and indexes; they add no request path that consumes Gemini quota. A Phase 2
  failure leaves Phase 1 unchanged, and AC-24…AC-28 must remain assertable with
  AI disabled.
- **No new contract surface for Phase 2 in this ADR.** If Phase 2 later needs an
  advisory field, it is a separate additive schema with its own ADR; it must not
  reinterpret a v0.2 field as an AI verdict.
