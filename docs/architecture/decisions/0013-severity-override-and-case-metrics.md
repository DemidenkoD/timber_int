# ADR-0013 — Human Severity Override and Case Evaluation Metrics

**Status:** accepted · **Date:** 2026-12-06

**Basis:** §2–§4 (normalized override, "never feeds the score", write-once close
fields) are the project owner's decision of 2026-12-06. §5 (`lead_time_hours`
definition), §7 (global `/export/cases` path, recorded as D-43) and §4's
requiredness rules are architect resolutions; the orchestrator applied the §11
spec deltas to `specs/03` §2.4/§6, `specs/04` P1-17, `specs/06` §2 and
`specs/12` (D-39, D-40, D-43) on 2026-12-06, so this ADR is no longer a
proposal. D-43 remains an owner-visible exception to D-34 to be re-confirmed at
G2.

**Numbering note:** `specs/12` §7 reserves ADR-0012 for
`0012-region-scoping-in-http-contract.md` (still pending). This record therefore
takes 0013 rather than colliding with the reserved slot.

**Scope:** `correlation` (T1-13, migration `0004`), `workflow` (T1-15),
`audit`/`export` (T1-17), `docs/contracts/openapi.yaml`.
**Related:** P1-13, P1-17, D-39, D-40, BR-01, BR-09, C-02, C-06, C-08, C-16,
AC-07, AC-09, AC-17, AC-21, NFR-02, NFR-09.

## 1. Context

- `specs/03` §2.4 already lists `human_severity_override?`,
  `severity_override_reason?`, `severity_override_by?`, `severity_override_at?`,
  `acquired_volume_m3?` and `effort_hours?` on `AcquisitionOpportunity`, and
  §6 adds the override rule. None of those columns exist yet:
  `src/backend/app/models/cases.py` ships only the T1-02 shape.
- **D-39** allows a Specialist or Manager with region access to record a
  severity/category override with a mandatory reason, actor and timestamp,
  audited, while the `WeatherAlert` severity stays immutable provenance.
- **D-40** requires the P1-17 export to carry derived `lead_time_hours`,
  terminal conversion outcome, `acquired_volume_m3` and `effort_hours`.
- **C-08** means the override must not overwrite provider provenance;
  **C-02** and `specs/04` P1-11 fix the priority score as a pure deterministic
  function; **C-16** forbids inventing operational data (so a lost case must not
  be recorded as "0 m³ acquired").
- **Schema facts that constrain the design:** `OpportunityStatus` has 12 values
  and no `WON`/`ACQUIRED` member; `OpportunityAlert` is many-to-many, so one
  case can have several `TRIGGER` rows; `WeatherAlert.severity` is a free
  `String(32)` provider label (never a normalized enum), which is exactly why
  the override needs its own normalized level plus a separate raw snapshot.
- **NFR-09 / C-18:** no new service and no new table if a column or the existing
  `AuditLog` will do.

## 2. Owner decisions (2026-12-06, not open for redesign)

1. `human_severity_override` is a **normalized level** `LOW | MEDIUM | HIGH |
   EXTREME`, and the provider's original label is kept **separately as
   read-only provenance** on the case, so the case can show both.
2. The override is **display + triage + notification only**. It **must not feed
   the priority score**. The score stays a pure, reproducible function of
   provenance data. No human (and no AI) may silently move scoring.
3. `acquired_volume_m3` and `effort_hours` are **written once on the close
   transition and immutable afterwards**; a correction is a **new audited
   adjustment event**.

## 3. The override model

### 3.1 Normalized + raw

| Column | Meaning | Mutability |
|---|---|---|
| `human_severity_override` | Human triage level, `LOW`/`MEDIUM`/`HIGH`/`EXTREME`. | Set/cleared only through the override endpoints; audited. |
| `human_severity_override_raw` | The provider's label as displayed (`WeatherAlert.severity`, e.g. `Orange`, `Severe`), snapshotted from the linked `TRIGGER` alert **at override time**. | Server-written only; never accepted from a client; never updated by later `warning_versions`. |
| `severity_override_reason` | Mandatory human justification. | Required while an override is active. |
| `severity_override_by` | `users.id` of the human. | Server-written. |
| `severity_override_at` | UTC timestamp. | Server-written. |

Names follow `specs/03` §2.4 (`severity_override_*`), not the shorthand
`human_severity_override_by/_at` used in the task brief; the spec is the
domain model of record. Only `human_severity_override_raw` is a new field name;
it is proposed for `specs/03` §2.4 (§11).

### 3.2 Invariants

- **All-or-none:** either all five columns are null, or the level, reason
  (non-blank), actor and timestamp are present. Raw is present when the provider
  supplied a label and null otherwise. Enforced by a CHECK, not only by the API.
- **Provenance is never rewritten.** The endpoint reads the alert severity and
  writes a snapshot; `weather_alerts` and `warning_versions` are not touched
  (C-08, BR-01).
- **Clearing restores provenance:** clearing nulls all five columns; the display
  falls back to the alert's own severity. The cleared values survive in the
  `AuditLog` row's `before` (BR-09; audit retention 1 year, PD-07).
- **Open cases only.** Override allowed while status is not `DISMISSED`,
  `EXPIRED` or `CLOSED` (the three terminal statuses of `specs/03` §5).
  `REJECTED` and `UNAVAILABLE` are pre-terminal (they still transition to
  `CLOSED`) and accept an override. Otherwise `409`.
- **Server-enforced RBAC:** `SPECIALIST` or `MANAGER` with region scope on the
  case region; `ADMIN` alone is denied (D-39 names Specialists and Managers),
  but a multi-role account holding one of those roles is allowed (the seeded
  operator is `admin,manager`). Viewer/read-only callers receive `403`.

### 3.3 The override never feeds the score

```
priority = w_sev * severity_norm            # WeatherAlert.severity (provenance)
         + w_urg * urgency_norm             # WeatherAlert.urgency
         + w_dem * demand_priority_norm      # ProcurementDemand.priority
         + w_fresh * freshness_norm          # fetched_at age
```

`human_severity_override` is **not** an input, is **not** in
`AcquisitionOpportunity.priority_components`, and never triggers a recompute.
A human changing the case severity does not change `priority_score` — the two
are shown side by side ("provider says X, operator triaged as Y"). This follows
C-02 (deterministic priority is not advisory-adjustable) and extends the same
rule to humans; `specs/03` §8 already makes legal restrictions hard gates rather
than score components. Enforced by a regression test, not by convention: setting
and clearing an override must leave `priority_score` **and**
`priority_components` byte-identical.

## 4. Close metrics: single write, then immutable

- The transition into `CLOSED` (the only close transition) writes
  `acquired_volume_m3` and `effort_hours` **in the same UPDATE** as `status`,
  `closed_at` and the transition audit row (NFR-02 transactional).
- **Won/acquired terminal state:** `OpportunityStatus` has no `WON`/`ACQUIRED`
  value, and `CLOSED` is reached from three states. The acquisition path is
  `APPROVED → CLOSED`; that is the "won" close for this contract.
  - `APPROVED → CLOSED`: `acquired_volume_m3` **required**, `effort_hours`
    **required**, `422` if either is missing.
  - `UNAVAILABLE → CLOSED` / `REJECTED → CLOSED`: `effort_hours` optional;
    `acquired_volume_m3` **rejected with 422** (a loss has no acquired volume;
    writing `0` would assert "nothing acquired" where the truth is "not
    applicable" — C-16).
  - Any other transition: both fields must be absent (`422`). They are never
    accepted on `APPROVED` or on non-close transitions.
- After the close commit the columns are read-only through the API. There is no
  `PATCH /cases/{id}` that can touch them. Corrections use the audited
  adjustment event below.

### 4.1 The adjustment event (no new table)

`POST /regions/{region_id}/cases/{case_id}/metric-adjustment`
body `{field: acquired_volume_m3|effort_hours, value, reason, version}`:

- requires `MANAGER` with region access (values are a management artefact);
- requires `status = CLOSED` and a matching `version`, else `409`;
- rejects `acquired_volume_m3` when the case never recorded one (`409`);
- sets the column and writes exactly one `AuditLog` row
  (`case.metric_adjusted`, `actor_type = USER`, `before`/`after` = the metric
  pair, reason) **in the same transaction**.

`AuditLog` is the append-only history; **no `case_metric_adjustments` table is
created**. Rationale: one row per correction, corrections are rare, audit is
already retained and inspectable (P1-15), and a second table buys nothing on a
4 GB host. Consequence to accept: history is bounded by audit retention (1 year,
PD-07) rather than case retention — acceptable for evaluation metrics, and
recorded here rather than discovered later.

## 5. `lead_time_hours` — one deterministic definition

```
lead_time_hours = round_half_up((closed_at - trigger_fetched_at) / 3600, 2)
trigger_fetched_at = min(WeatherAlert.fetched_at)
                     over OpportunityAlert rows with relationship = 'TRIGGER'
```

- **Start anchor = `fetched_at`, not `valid_from`.** `fetched_at` is when the
  signal became known; it is mandatory provenance (C-08) and never moves.
  `valid_from` is the *weather window* start and can be later than case creation
  (giving a negative "lead time") or earlier by days.
- **Multi-trigger rule:** a case may link several `TRIGGER` alerts
  (`OpportunityAlert` is many-to-many). Use the **earliest** `fetched_at`
  (`MIN`), i.e. "time since the signal we first acted on". `RELATED` and
  `OFFICIAL_CONTEXT` rows never contribute. No other tie-break is needed because
  only the timestamp enters the formula.
- **End anchor = `closed_at`**, written by every terminal transition
  (`CLOSED`, `DISMISSED`, `EXPIRED`). Not "first approval": a case can be
  approved and then closed days later, and lost cases have no approval at all.
- **Nulls are explicit (C-09):** `lead_time_hours` is null while the case is not
  terminal (`NOT_TERMINAL`), and null for a terminal case with no `TRIGGER` row
  (`NO_TRIGGER_ALERT`, e.g. a manual investigation). Never coerced to 0.
- **Reproducible:** same `mode`, same rows, same number. No clock read, no
  "now" in the formula; replay and live obey the same rule.
- **Why not `specs/03` §2.4 / `specs/04` P1-17 as written**
  (`trigger_alert.valid_from - created_at`): it can be negative (a warning that
  starts before the case was opened), it measures creation rather than outcome,
  and it is undefined with several `TRIGGER` rows. Replacement text is in §11.

## 6. Conversion buckets — every status, exactly once

| `OpportunityStatus` | Bucket | Closed-cohort member | `lead_time_hours` |
|---|---|---|---|
| `CLOSED` **with** `acquired_volume_m3` | `ACQUIRED` | yes | computed |
| `CLOSED` **without** `acquired_volume_m3` | `CLOSED_WITHOUT_ACQUISITION` | yes | computed |
| `REJECTED` | `REJECTED` | yes | null until it closes |
| `DISMISSED` | `DISMISSED` | yes | computed |
| `EXPIRED` | `EXPIRED` | yes | computed |
| `UNAVAILABLE` | `UNAVAILABLE` | yes | null until it closes |
| `DETECTED`, `UNDER_REVIEW`, `CONTRACTOR_CONTACTED`, `AVAILABILITY_REPORTED`, `COMPLIANCE_REVIEW`, `RETURNED_FOR_EVIDENCE`, `APPROVED` | `IN_PROGRESS` | no | null |

- 12 statuses → 7 buckets, no status unmapped and none in two buckets.
- `CLOSED` splits on the presence of `acquired_volume_m3`. This is deterministic
  because §4 makes the field required on the acquisition path and forbidden on
  the loss paths, so `CLOSED ∧ volume ≠ NULL ⇔ acquired`.
- `closed_cohort_size = ACQUIRED + CLOSED_WITHOUT_ACQUISITION + REJECTED +
  DISMISSED + EXPIRED + UNAVAILABLE`; `IN_PROGRESS` is reported but excluded
  from the denominator, and the exclusion is visible in the payload.
- `conversion_rate = ACQUIRED / closed_cohort_size`, 4 dp, `null` when the
  denominator is 0 (never `0/0 = 0`).
- Consequence of counting `REJECTED`/`UNAVAILABLE` as outcomes: a case can move
  from `REJECTED` to `CLOSED_WITHOUT_ACQUISITION` and the export changes —
  correct, because the export is a snapshot, not an event log.

## 7. Export surface and metric definitions

**Path: `GET /export/cases`** (chosen over `/admin/export/cases` and
`/export/metrics`).

- Not `/admin/export/cases`: `specs/06` grants "Export case history" to Admin
  **and** Manager; `/admin/*` is otherwise admin-only (the one scoped read is
  `GET /admin/audit`, ADR-0017 §4), so the admin prefix would contradict the
  spec.
- Not region-nested: the report aggregates per region **and** in total, and
  `specs/06` scopes a Manager to their regions rather than to one active region.
  The server still intersects the optional `region_id` filter with the caller's
  scope (C-06). This is a recorded D-34 exception (proposed `D-43`, §11).
- Not `/export/metrics`: the payload is case rows plus aggregate, so naming it
  after metrics alone would hide the case-history half of P1-17.

Per case row: `case_id`, `case_key`, `region_id`, `status`, `conversion_bucket`,
`created_at`, `closed_at`, `lead_time_hours`, `lead_time_basis`,
`acquired_volume_m3`, `effort_hours`, `human_severity_override`,
`human_severity_override_raw`, `mode`.

Aggregate: `cohort_size`, `buckets` (all 7 keys, always present), 
`closed_cohort_size`, `conversion_rate`, `lead_time_hours_count`,
`lead_time_hours_mean` (2 dp, over rows with a value — the count makes the
denominator explicit), `acquired_volume_m3_total` (3 dp),
`effort_hours_total` (2 dp).

Formats: `format=json` (default) or `format=csv` (RFC 4180, header row, same
column order, no aggregate block). CSV is UTF-8; no formula-injection prefix
(`=`, `+`, `-`, `@` at cell start are quoted) because case titles and reasons are
operator text.

Authorization: `ADMIN` (all regions) or `MANAGER` (assigned regions).
`SPECIALIST` and any other caller → `403`, even when they can read an individual
case. Export writes one `AuditLog` row `case.exported` with the filters in
`after` (NFR-03 rate-limits exports; auditing egress is the same intent).

## 8. RBAC and audit summary

| Endpoint | Admin | Specialist | Manager |
|---|---|---|---|
| `PUT`/`DELETE …/cases/{case_id}/severity-override` | — ¹ | S | S |
| `POST …/cases/{case_id}/metric-adjustment` | — | — | S |
| `GET /export/cases` | A | — | S |

¹ Admin is denied unless the account also holds `SPECIALIST` or `MANAGER`
(D-39). `S` = region-scoped on the case region, enforced in the query, not only
in the route guard. `—` = `403`.

Audit event names (existing style `<entity>.<past_tense>`):

| Event | actor_type | When |
|---|---|---|
| `case.severity_override_set` | `USER` | override created or replaced; `before`/`after` hold level, raw, reason, actor, timestamp |
| `case.severity_override_cleared` | `USER` | override removed; `before` retains the cleared values |
| `case.metric_adjusted` | `USER` | metric correction; `before`/`after` hold the metric pair |
| `case.exported` | `USER` | export request; `after` holds filters, format, row count |

The close transition itself is audited by the existing transition row; that row
must include the two close metrics in `after` rather than emitting a second
event.

## 9. Migration `0004` — columns on `acquisition_opportunities`

One Alembic revision, `down_revision = "0003_rule_warning_schema"`, no new
table, no new index (the existing `ix_opportunities_region_status_created`
serves the export filters). Follow the shipped `op.f()` naming convention.

| # | Column | Type | Null | Constraint |
|---|---|---|---|---|
| 1 | `human_severity_override` | `sa.String(16)` (+ explicit CHECK) | yes | `ck_acquisition_opportunities_human_severity_override_values`: `human_severity_override IS NULL OR human_severity_override IN ('LOW','MEDIUM','HIGH','EXTREME')` |
| 2 | `human_severity_override_raw` | `sa.String(32)` | yes | mirrors `weather_alerts.severity` length; no CHECK (free provider label) |
| 3 | `severity_override_reason` | `sa.Text()` | yes | non-blank enforced by constraint 6 |
| 4 | `severity_override_by` | `sa.Uuid()` | yes | `fk_acquisition_opportunities_severity_override_by_users` → `users.id`, `ondelete='RESTRICT'` (no `onupdate`) |
| 5 | `severity_override_at` | `sa.DateTime(timezone=True)` | yes | — |
| 6 | (CHECK, all-or-none) | — | — | `ck_acquisition_opportunities_severity_override_all_or_none`: see below |
| 7 | `acquired_volume_m3` | `sa.Numeric(12, 3)` | yes | `ck_acquisition_opportunities_acquired_volume_non_negative`: `acquired_volume_m3 IS NULL OR acquired_volume_m3 >= 0` |
| 8 | `effort_hours` | `sa.Numeric(8, 2)` | yes | `ck_acquisition_opportunities_effort_hours_non_negative`: `effort_hours IS NULL OR effort_hours >= 0` |

Constraint 6 body:

```
(human_severity_override IS NULL
 AND human_severity_override_raw IS NULL
 AND severity_override_reason IS NULL
 AND severity_override_by IS NULL
 AND severity_override_at IS NULL)
OR
(human_severity_override IS NOT NULL
 AND severity_override_by IS NOT NULL
 AND severity_override_at IS NOT NULL
 AND severity_override_reason IS NOT NULL
 AND char_length(btrim(severity_override_reason)) > 0)
```

Notes for the implementer:

- Use `sa.Enum(..., native_enum=False, create_constraint=False, length=16)` on
  column 1 plus an explicit `op.create_check_constraint` so the CHECK gets one
  predictable `op.f()` name (same pattern as `0003`'s `alert_kind`), or plain
  `sa.String(16)` + the CHECK above. Both match the repo's non-native enum
  convention; do not use a PostgreSQL native enum.
- Do **not** add a status-dependent CHECK (`acquired_volume_m3 IS NULL OR
  status = 'CLOSED'`): the close UPDATE sets status and metrics together, and a
  status CHECK would make an audited adjustment impossible to express in one
  statement without reordering. Close-only writing is enforced by the API.
- Do **not** store `lead_time_hours`: it is derived (§5) and would go stale.
- `downgrade()` drops the two CHECKs, then the FK, then the columns — and, like
  `0003`, raises `RuntimeError` first if any row has a non-null override or
  metric, so a downgrade cannot silently discard evaluation data.
- ORM: `AcquisitionOpportunity` gains the same seven `Mapped[...]` attributes;
  keep the repo's `Numeric`-as-`float` typing convention and let the database
  type own the precision (`numeric(12,3)` / `numeric(8,2)`).

## 10. Contract deltas published with this ADR

`docs/contracts/openapi.yaml` (additive; `31 → 34` paths):

- `Case`: `human_severity_override`, `human_severity_override_raw`,
  `severity_override_reason`, `severity_override_by`, `severity_override_at`,
  `acquired_volume_m3` (`multipleOf 0.001`), `effort_hours`
  (`multipleOf 0.01`), `closed_at`, `closure_reason`, `case_key`,
  `priority_components`, `version`.
- `TransitionRequest`: `acquired_volume_m3`, `effort_hours`, closed schema, and
  the close-only rules of §4 in prose (OpenAPI cannot express "required only
  when the current status is APPROVED").
- New paths: `PUT`/`DELETE …/severity-override`,
  `POST …/metric-adjustment`, `GET /export/cases`.
- New schemas: `SeverityOverrideRequest`, `MetricAdjustmentRequest`,
  `CaseMetricRow`, `CaseMetricAggregate`, `CaseMetricExport`.
- New parameter `CaseIdPath` (`case_id`) beside the untouched `CaseId` (`id`).
- Housekeeping: `/auth/login` documents `username` + `password`
  (`src/backend/app/auth/routes.py` requires `username`; the old `email` shape
  never shipped), and adds the `429` rate-limit response.

## 11. Spec deltas the orchestrator must apply (do not edit specs from here)

**a. `specs/03` §2.4 — `AcquisitionOpportunity` row**
Add `human_severity_override_raw?` to the key-field list and replace the
metrics sentence with:

> Optional human severity override preserves `WeatherAlert` provenance (`D-39`):
> `human_severity_override` is normalized (`LOW`/`MEDIUM`/`HIGH`/`EXTREME`),
> `human_severity_override_raw` snapshots the provider label at override time,
> and neither feeds `priority_score`. Closure/evaluation fields
> (`acquired_volume_m3 numeric(12,3)`, `effort_hours numeric(8,2)`) are written
> once on the close transition and immutable afterwards; corrections are an
> audited `case.metric_adjusted` event (`D-40`, ADR-0013). Derived
> `lead_time_hours` = `closed_at` − earliest `TRIGGER` alert `fetched_at`
> (ADR-0013 §5).

**b. `specs/04` P1-17** — replace `(trigger_alert.valid_from - created_at, Teczka M5)`
with `(closed_at - earliest TRIGGER-alert fetched_at, Teczka M5; ADR-0013 §5)`.

**c. `specs/12` D-40** — replace the parenthetical
`(trigger_alert.valid_from - created_at, M5)` with
`(closed_at - earliest TRIGGER-alert fetched_at, M5; ADR-0013)`.

**d. `specs/12` new decision `D-43`**

> `D-43` **Evaluation export is a global reporting endpoint:** `GET /export/cases`
> is intentionally not region-nested (it aggregates per region and in total) and
> not `/admin/*` (Managers may export, specs/06). The server intersects the
> optional `region_id` filter with the caller's region scope; an empty permitted
> scope returns an empty result. Exception to D-34, like D-36/D-37.
> Owner decision needed at G2.

**e. `specs/12` `D-39`** — add: the override is display/triage/notification
only and never an input to `priority_score`; `human_severity_override_raw`
preserves the provider label.

## 12. Alternatives considered

- **Store only the normalized level** (no raw snapshot): loses the provider
  label from the case and forces a join whose severity may have changed since.
  Rejected by owner decision 1.
- **Reuse `WeatherAlert.severity` verbatim as the override** (no normalization):
  provider vocabularies are free text (`Orange`, `Severe`, `Red`) and not
  comparable across adapters. Rejected.
- **Feed the override into `severity_norm`**: makes the score non-reproducible
  from provenance and lets a human silently move ranking. Rejected by owner
  decision 2 / C-02.
- **Put the override in `priority_components` as an audit note**: same problem,
  and the contract publishes components as score inputs. Rejected.
- **New `case_metric_adjustments` table**: better history than audit, but a
  second table, a second read path and a second retention rule for a rare
  event. Rejected for NFR-09; revisit only if corrections become routine.
- **Allow volume `0` on lost closes**: simple, but states "nothing acquired" for
  cases where acquisition never applied. Rejected (C-16).
- **`lead_time_hours` from `created_at`**: measures queue latency, not lead
  time, and is negative when the weather window predates the case. Rejected.
- **Recompute lead time at read time from `valid_from`**: drifts when a warning
  version changes `valid_from`. Rejected — `fetched_at` is immutable per alert.
- **`/admin/export/cases`**: consistent prefix, wrong authorization (excludes
  Managers). Rejected.

## 13. Verification

- AC-07: override set/clear writes one audit row each, leaves the alert row and
  its `warning_versions` untouched, and the case shows level **and** raw label.
- AC-07/C-02: `priority_score` and `priority_components` are unchanged by
  setting and clearing the override (byte comparison).
- AC-09: `SPECIALIST`/`MANAGER` outside the case region → `403`; `ADMIN` alone →
  `403`; Specialist → `403` on `/export/cases`.
- Close rules: `APPROVED → CLOSED` without either metric → `422`;
  `REJECTED → CLOSED` with `acquired_volume_m3` → `422`; a second write attempt
  through any other endpoint does not change the stored values.
- Adjustment: correction changes the column, writes `case.metric_adjusted`, and
  rejects an attempt on an open case (`409`).
- Export: a fixture with all 12 statuses produces 7 buckets whose counts sum to
  `cohort_size`; `closed_cohort_size` excludes `IN_PROGRESS`; an early
  `TRIGGER` and a later `TRIGGER` on one case yield the earlier `fetched_at`;
  a `RELATED`-only case yields `lead_time_hours = null` +
  `NO_TRIGGER_ALERT`.
- AC-17: the same replay rerun produces identical `lead_time_hours` and buckets.
- Migration: `0004` upgrade/downgrade round-trip on the test database; downgrade
  refuses while metric data exists.

## 14. Risks and unknowns

- **R-01 (contract drift):** T1-13 may hard-code `human_severity_override_by`
  from the task brief instead of `severity_override_by`. Briefed in §9/§10 and
  in the handoff; the contract is the freeze point.
- **R-02 (requiredness):** the "required on the won close" rule upgrades
  `specs/04` P1-17's "optional" wording. If the owner prefers optional, the
  only change is the two `required` notes in `TransitionRequest` — the columns
  and buckets are unaffected.
- **R-03 (audit retention):** adjustment history expires with audit (1 year)
  while cases are retained 1 year after closure — the two windows can differ for
  a case closed late. Accepted and recorded; a table would decouple them.
- **Unverified:** none of the library limits matter here; no new dependency is
  introduced, so nothing needed `context7` verification. `specs/09` contains no
  priority formula (the score is specified in `specs/03` §8 and `specs/04`
  P1-11) — noted because the task brief cited `specs/09` for it.
