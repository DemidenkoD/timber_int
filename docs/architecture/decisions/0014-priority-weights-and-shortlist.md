# ADR-0014 — Priority Weights, Contractor Shortlist and Notification Read State

**Status:** proposed (contract published with this ADR) · **Date:** 2026-12-06

**Basis:** `specs/03` §8/§9, `specs/04` P1-11/P1-12/P1-14, `specs/06` §2,
`specs/08` §3, D-22/PD-04, D-36, ADR-0013 §3. Owner decisions already fixed the
formula weights (`0.30/0.25/0.25/0.20`), "components stored and displayed",
"missing inputs lower confidence", "legal restrictions are hard gates" and
"no automatic outreach". This record resolves the storage, normalisation,
tie-break and notification-surface questions those decisions left open.

**Scope:** `priority` (T1-14), `shortlist` (T1-14), `notifications` (T1-16),
`docs/contracts/openapi.yaml`, migration `0005`.

**Related:** P1-11, P1-12, P1-14, P1-15, BR-03, BR-09, C-01, C-02, C-04, C-06,
C-09, C-14, C-18, AC-05, AC-08, AC-09, AC-17, NFR-02, NFR-09.

**Numbering note:** `specs/12` §7 reserves `0012-region-scoping-in-http-contract.md`
(still unwritten). This record takes `0014` as briefed; it does not collide with
`0013`. ADR-0012 remains a separate pending item.

## 1. Context

- `specs/03` §8 fixes the score shape but not the weight storage, the
  normalisation of the four inputs, the handling of a missing input, or the
  numeric precision. `AcquisitionOpportunity.priority_components` is currently
  an untyped `JSONB` object (`src/backend/app/models/cases.py:90`) with no
  contract schema, so T1-14 cannot publish a stable response.
- `specs/03` §9 fixes the eligibility gates and the five ranking keys, but not
  the candidate universe, the capability vocabulary, the language-match source,
  the workload definition or a total order. Without a total order, two runs can
  swap equal rows and AC-05 fails.
- `Notification` (`src/backend/app/models/system.py:90`) already has
  `mode`, `user_id`, `type`, `entity_type`, `entity_id`, `dedup_key`, `read_at`
  and a `UNIQUE (mode, user_id, dedup_key)`. The contract only publishes
  `GET /notifications`, so the UI cannot mark a row read. There is no
  notification body field and no `region_id` (D-36).
- `specs/04` P1-14 says "configurable by category", while `specs/04` §4 line 276
  defers a "Full notification preference centre". The MVP needs a defensible
  boundary between the two.
- **C-18 / NFR-09:** no new always-on service, no Redis, no heavyweight runtime.
  PostgreSQL is the only stateful component. A small append-only table is
  acceptable; a settings service is not.
- **ADR-0013 §3:** `human_severity_override` is display/triage/notification only
  and is never an input to `priority_score` or `priority_components`. The score
  reads alert provenance only.

## 2. Deterministic priority (P1-11)

### 2.1 Inputs and formula

```
raw            = Σ present  w_i · n_i
weighted_total = raw / Σ all  w_i            (0 when no component is present)
priority_score = round_half_up(100 · weighted_total, 2)
confidence     = round_half_up(Σ present w_i / Σ all w_i, 4)
```

- `priority_score` keeps the existing `numeric(5,2)` / `0…100` column. The
  JSONB `priority_components` is the explanation; the scalar column is the
  sortable value.
- Weights are selected by `(mode, as_of = computed_at)`: the highest `version`
  whose `effective_from <= as_of` (§3). `weights_version` and the four weights
  used are copied into the stored components, so a later admin edit cannot
  rewrite the explanation of a past score.
- **A missing input contributes nothing to the numerator, and the denominator
  stays the full configured weight sum.** All four present reproduces the
  `specs/03` §8 formula exactly (including the "normalised to 1.0" rule); a
  partial case therefore scores lower, and `confidence` falls by the missing
  weight fraction. This is the §8 rule "missing inputs lower confidence and are
  labelled" expressed numerically. The missing value is explicitly flagged,
  never silently zero, and a sparse case cannot out-rank a complete one by
  re-normalising over the surviving weights.
- `score_state`: `COMPUTED` (4/4 present), `PARTIAL` (1–3), `UNKNOWN` (0). For
  `UNKNOWN`, the stored scalar is `0.00` because the column is `NOT NULL`, but
  the UI and the queue must render `UNKNOWN`, not "lowest priority". A
  `confidence = 0.0000` is the machine-readable discriminator.
- Rounding: `Decimal` + `ROUND_HALF_UP` only (no binary float accumulation).
  Normalised components 4 dp, weights 3 dp, `weighted_total` 6 dp, score 2 dp,
  confidence 4 dp.
- No AI call, no AI input, and no override input. A regression test must assert
  that setting and clearing `human_severity_override` leaves `priority_score`
  and the serialised `priority_components` byte-identical (ADR-0013 §3).

### 2.2 Component sources and normalisation

| Key | Source (provenance) | Normalisation | Absent / unrecognised |
|---|---|---|---|
| `SEVERITY` | selected alert's `weather_alerts.severity` (free label) | §2.3 mapping table | `reason_code` in `missing_inputs[]` |
| `URGENCY` | selected alert's `weather_alerts.urgency` | `IMMEDIATE=1.0000`, `EXPECTED=0.6667`, `FUTURE=0.3333`, `PAST=0.0000` (CAP vocabulary, case-insensitive) | absent/unrecognised |
| `DEMAND_PRIORITY` | highest `procurement_demands.priority` among linked demands (1–5) | `(priority − 1) / 4` → `0.00, 0.25, 0.50, 0.75, 1.00` | no linked demand |
| `FRESHNESS` | selected alert's `weather_alerts.fetched_at` | age = `max(0, computed_at − fetched_at)` hours; `≤6 h 1.00`, `≤24 h 0.75`, `≤72 h 0.50`, `≤168 h 0.25`, `>168 h 0.00` | no alert |

The alert selected for `SEVERITY`, `URGENCY` and `FRESHNESS` is one row, so the
three values share a coherent provenance:

1. relationship precedence `TRIGGER` > `OFFICIAL_CONTEXT` > `RELATED`;
2. highest recognised `severity_norm` (unrecognised = `-1`), then highest
   recognised `urgency_norm` (unrecognised = `-1`), then earliest `fetched_at`,
   then lowest `alert_id` string.

The selected `alert_id`, its `relationship` and the raw labels are materialised
in the components. With several linked demands, the highest `priority` wins and
the lowest `demand_id` breaks the tie; `source_demand_id` is materialised.

Freshness buckets are deliberate: they match the 72 h forecast horizon
(`specs/04` P1-04), the 60-minute ingestion default (PD-01) and the 7-day
"clearly stale" boundary. A negative age (clock skew or a future `fetched_at`)
is clamped to zero and noted; it is never allowed to produce a score above 100.
`FRESHNESS` measures how fresh the triggering signal was **when the case was
scored** (`computed_at`), not the live feed age; the dashboard's feed-freshness
strip remains the live `FRESH`/`STALE`/`FAILED` surface (P1-01). This keeps the
stored score reproducible in replay and across two reads (AC-05, AC-17).

### 2.3 `severity_norm` from a free-text provider label

`WeatherAlert.severity` is a free `String(32)` because provider vocabularies are
not comparable (`src/backend/app/models/weather.py:205`). The mapping is a
**read-time scoring function**. It never writes to `weather_alerts`,
`warning_versions` or the case's override columns; the raw label remains the
displayed provenance (C-08, BR-01).

| Normalised level | Accepted labels (trim, case-insensitive) | `severity_norm` |
|---|---|---|
| `EXTREME` | `EXTREME`, `Extreme` | `1.0000` |
| `HIGH` | `HIGH`, `Severe` | `0.7500` |
| `MEDIUM` | `MEDIUM`, `Moderate` | `0.5000` |
| `LOW` | `LOW`, `Minor` | `0.2500` |

- The four canonical tokens are also what `RuleThreshold.severity` stores
  (`CHECK severity IN ('LOW','MEDIUM','HIGH','EXTREME')`), so internal alerts
  map without ambiguity.
- `Severe`/`Moderate`/`Minor` are the CAP English labels present in the warning
  fixtures; mapping them to HIGH/MEDIUM/LOW is an equivalence, not a new
  provider claim.
- **Everything else is unrecognised**, including `UNKNOWN`, national colour
  codes (`Red`, `Orange`, `Yellow`, `Blue`, `Green`) and local-language labels.
  The component is absent with `reason_code = SEVERITY_UNRECOGNISED_LABEL`; the
  weight is excluded and `confidence` drops by that weight. The fallback is
  **not** a guessed mid-point. Colour ordinals differ between providers
  (e.g. Brazil, China, India and Mexico each order colours differently), so a
  global colour mapping would invent provider semantics. A future ADR may add a
  per-provider table; until then the system says it does not know.
- An absent label (`NULL`) uses `reason_code = SEVERITY_ABSENT`, a different
  code from an unrecognised label, so the UI can distinguish "provider omitted
  it" from "we do not recognise it".

### 2.4 Published shape

`Case.priority_components` becomes `PriorityComponents` (nullable only for a
case not yet scored), not a free-form object. It carries:

- `formula_version` (`priority-v1`), `weights_version`, `weights_source`
  (`TABLE`/`DEFAULT_CONSTANT`), `computed_at`;
- `components[]`, exactly four entries in the fixed order severity, urgency,
  demand priority, freshness, each with `key`, configured `weight`,
  `input_present`, `normalised`, `input` (`source_field`,
  `source_entity_type`, `source_entity_id`, `raw`, `numeric`, `unit`) and
  `reason_code`;
- `weights` (the four values plus `sum`), `weighted_total`, `score`,
  `confidence`, `score_state`;
- the selected `severity_level`, `severity_label`, `source_alert_id`,
  `source_alert_relationship`, `source_demand_id`;
- `missing_inputs[]` with `component`, `reason_code` and a fixed-template
  `detail` string;
- `rationale`, a fixed-template plain-language summary assembled from the
  components and weights (P1-11), deterministic and never AI-generated.

`Case.confidence` is published alongside it and must equal
`priority_components.confidence`. The score is a snapshot: reads return the
stored object, so two reads of unchanged inputs are identical. A row still
holding the T1-02 default `{}` (created before T1-14 lands) is serialised as
`null`, not as an invalid empty object; T1-13/T1-14 must write a scored object
at case creation.

## 3. Where admin weights live — one append-only table

**Decision: a mode-scoped, append-only, effective-dated
`priority_weight_versions` table (migration `0005`). Not environment variables,
not a settings row, not a JSONB column on `regions`.**

Why:

- P1-11 requires an admin-configurable weight set, and every score must explain
  which weights produced it. P1-15 is the admin surface that hosts it. A
  version identity (`weights_version`) is the minimum for that explanation.
- The project already has the exact pattern in `rule_thresholds` (ADR-0010):
  append-only versions, `effective_from`, mode scoping, seed-owned `REPLAY`.
  Reusing it keeps one mental model, one audit style and one selection query.
- `REPLAY` must stay reproducible when an admin edits `LIVE` weights (AC-17,
  C-04). Mode scoping gives that for free, exactly as rule thresholds do.
- Environment variables fail all of the above: no version identity, no
  effective date, no audit row, no per-mode value, and a restart is needed.
- A JSONB "settings" column would recreate versioning in application code and
  make the database unable to enforce the weights-sum constraint.

### 3.1 Selection and append-only rules

- A row is never updated or deleted. `PUT` inserts `version + 1`. Deletion happens only through a reset path, never through the API: the REPLAY-only reset purge of REPLAY rows (ADR-0017 §2) and the pre-existing seed-reset exemption for the deterministic seed-owned rows (§7). Neither can delete an admin-created row, and a replay reset never removes a `LIVE` row.
- Effective row = highest `version` with `effective_from <= as_of` for that
  mode. There is no `effective_to`; withdrawing a change is another version.
- `PUT` on `mode = REPLAY` returns `409 REPLAY_CONFIG_IMMUTABLE`; `REPLAY`
  rows are seed-owned (mirrors P1-15 / ADR-0010 §3).
- If no row exists (fresh database before seeding), the service uses the
  in-code bootstrap default `0.30/0.25/0.25/0.20`, records
  `weights_version = 0`, `weights_source = DEFAULT_CONSTANT`, and the UI says
  `DEFAULT`. The seed inserts version `1` for `LIVE` and `REPLAY`.
- **No retroactive rescore.** Changing weights applies from `effective_from` to
  cases scored afterwards. Existing cases keep the weights they recorded, just
  as old alerts keep the threshold row they cite (ADR-0010 §2). A future
  explicit rescore action would be a new contract item, not a silent side
  effect of `PUT`. Accepted consequence: the queue can briefly mix score
  versions; `weights_version` on every row makes that visible.

### 3.2 Validation

- Each weight is `multipleOf 0.001`, `0 ≤ w ≤ 1`.
- `abs(sum − 1.0) ≤ 0.001`; otherwise `422 WEIGHTS_SUM_OUT_OF_TOLERANCE`. A
  value inside the tolerance is echoed as `weights.sum` and the score is
  re-normalised by the actual sum, so the 1.000 slack cannot inflate a score.
- `effective_from` defaults to the current instant; it must not precede the
  latest version's `effective_from` (not just the currently active one), else
  `409 EFFECTIVE_FROM_NOT_MONOTONIC`.
- Concurrent `PUT`s serialise on `SELECT … FOR UPDATE` of the active row; the
  `UNIQUE (mode, version)` constraint is the final guard.

## 4. Contractor shortlist (P1-12)

### 4.1 Candidate universe

A candidate is a `contractor` row with the same `mode` as the case and at
least one `contractor_regions` row for the case region. Contractors with no
coverage for that region are **not candidates** and are not listed; listing
them would leak names across regions to a region-scoped Specialist and would
turn "not applicable" into "excluded". The response says
`candidate_count` explicitly.

### 4.2 Hard gates (never score components)

| Order | Gate | `reason_code` |
|---|---|---|
| 1 | `approval_status = APPROVED` | `NOT_APPROVED` (`PENDING`/`SUSPENDED`/`REJECTED`) |
| 2 | holds `SALVAGE` | `REQUIRED_CAPABILITY_MISSING` |
| 3 | `SALVAGE` is verified (evidence reference present) | `REQUIRED_CAPABILITY_UNVERIFIED` |
| 4 | restricted material → verified `RESTRICTED_MATERIAL` qualification | `RESTRICTED_QUALIFICATION_MISSING` / `RESTRICTED_QUALIFICATION_UNVERIFIED` |
| 5 | no active conflict flag | `ACTIVE_CONFLICT_FLAG` |

- `reason_code` is the first failing gate in this order; `reason_codes[]`
  contains every failure, so the UI can show all of them.
- **"and active" (specs/03 §9 item 1)** has no persisted `Contractor.active`
  column in the model or the spec. Approval status carries it: `APPROVED` is
  active, `SUSPENDED`/`REJECTED` are not. No new column is added; recorded as
  assumption A-12.
- **Conflict flag** is read from the free-form `cooperation_history` document
  (D-41 established that document as the home for contractor extras):
  `cooperation_history.conflict_flag is true`. Absence means "no flag recorded",
  not "proven conflict-free" (C-09).
- **Restricted material** is deterministic: the species of the linked demand
  has a non-null `cites_appendix`. No demand/species → not restricted. Legal
  restrictions remain compliance gates later; this flag only adds the
  contractor qualification gate (BR-03, BR-06). The shortlist does **not**
  replace the additional authorised review that restricted material requires;
  it only withholds candidates lacking the verified qualification.
- Required capability is `SALVAGE` only. The other four canonical capabilities
  (`TRANSPORT`, `MILLING`, `STORAGE`, `EXPORT_DOCS`) are ranking inputs, not
  gates, because the spec does not make them mandatory and inventing that
  requirement would exclude lawful suppliers.

### 4.3 Ranking keys and the deterministic total order

`capability_match_count` = number of **verified** capabilities the contractor
holds among the five canonical capabilities. `coverage_level` is the row for
the case region (`PRIMARY` > `SECONDARY`). `language_match` is defined in §4.4.
Cooperation expands into the stored counts. `workload_open_cases` is the number
of distinct non-terminal cases in the same region/mode that have at least one
`communications` row for this contractor.

Sort ascending by tuple, descending where noted:

1. `capability_match_count` **desc**
2. `coverage_level` **desc** (`PRIMARY=1`, `SECONDARY=0`)
3. `language_match` **desc** (`true` first)
4. `cooperation_positive` **desc**
5. `on_time_deliveries` **desc**
6. `disputes` **asc**
7. `last_engagement` **desc**, nulls last
8. `engagements` **desc**
9. `workload_open_cases` **asc**
10. `casefold(contractor.name)` **asc** (locale-independent, not a DB collation)
11. `contractor.id` **asc** (string form)

Keys 1–3 and 9 are the five §9 keys in their given precedence; keys 4–8 are the
deterministic expansion of "positive cooperation history". The final
`contractor.id` is unique, so the order is total and two runs cannot swap rows.
`ranked_by` echoes this chain in the payload.

### 4.4 Language match

`Region` has no language field. The match therefore uses a documented,
code-level **region working-language constant**, not a database column and not
invented contractor data:

| Region code | Working language tags |
|---|---|
| `SAM-AMZ` | `pt`, `es` |
| `LAT-GULF` | `es` |
| `IND-WGH` | `en`, `hi` |
| `CHN-YUN` | `zh` |
| `SEA-ISL` | `en`, `id`, `ms`, `th`, `vi` |

Matching compares primary subtags (`es-MX` matches `es`; `en-BZ` matches `en`)
and is case-insensitive. It is a ranking key, never an exclusion. A future ADR
may promote this to `Region.languages`; recorded as assumption A-13.

### 4.5 Response, empty state and authorization

- `200` with `eligible[]`, `excluded[]`, all ranking keys materialised on each
  eligible row, and human-readable `reasons[]`.
- `eligible: []` is a normal `200`, never `409`/`404`, with `excluded[]` and a
  `notice` that an empty shortlist is not proof that no lawful supply exists
  (C-09, BR-02).
- Read-only: no contractor is contacted, no communication row is written, no
  case state changes and no notification is generated. "No automatic outreach"
  (C-14, `specs/04` P1-12).
- RBAC: `ADMIN` (all regions) and `SPECIALIST`/`MANAGER` scoped to the case
  region, mirroring "View case" in `specs/06` §2. A case that exists outside the
  caller's region scope → `403`; an unknown region, unknown case, or a case that
  exists only in the other namespace → `404` (D-54; `CaseIdPath` documents the
  contract-side rule).

## 5. In-app notifications (P1-14)

### 5.1 Types, categories and entities

`Notification.type` is a free `String(64)`, so the vocabulary is fixed here and
enforced by a Pydantic enum in the implementation:

| `type` | `category` | `entity_type` | Trigger (producer, not this contract) |
|---|---|---|---|
| `ALERT_NEW` | `ALERTS` | `WEATHER_ALERT` | new internal alert or official warning for a region the user covers |
| `ALERT_UPDATED` | `ALERTS` | `WEATHER_ALERT` | material change/cancel/expiry of a linked warning version |
| `CASE_ASSIGNED` | `CASES` | `ACQUISITION_OPPORTUNITY` | case owner assigned/changed (to the assignee) |
| `APPROVAL_REQUEST` | `APPROVALS` | `ACQUISITION_OPPORTUNITY` | case enters `COMPLIANCE_REVIEW` (to Managers in the region) |
| `STALE_DATA` | `DATA_HEALTH` | `REGION` | provider `STALE`/`FAILED`/`PARTIAL` for a region the user covers |
| `DEADLINE` | `DEADLINES` | `PROCUREMENT_DEMAND` | active demand target date inside the configured window (to users covering the demand region) |

There is no `title`/`body` column. The UI renders a fixed label from `type`
plus the linked entity; no generated text (C-01). `category` is a derived
response field, not stored state.

### 5.2 Dedup key

`specs/03` §7 fixes `sha256(user_id | type | entity_type | entity_id |
change_version)`. The digest is 64 lowercase hex characters, stored in
`notifications.dedup_key` (`varchar(128)`), with the DB's existing
`UNIQUE (mode, user_id, dedup_key)` as the idempotency guard.

| `type` | `change_version` |
|---|---|
| `ALERT_NEW` | `"CREATED"` (one creation notification per alert entity; a material change produces a new entity or an `ALERT_UPDATED`) |
| `ALERT_UPDATED` | `warning_versions.version_no` for an official warning; for an internal alert whose in-place status changes, the new `WarningStatus` value (`CANCELLED`/`EXPIRED`) |
| `CASE_ASSIGNED` | `acquisition_opportunities.version` at assignment (assignment must increment `version`) |
| `STALE_DATA` | UTC date `YYYY-MM-DD` (one per user/region/day; provider is not part of the key, so two stale providers the same day collapse by design) |
| `APPROVAL_REQUEST` | `acquisition_opportunities.version` at the transition |
| `DEADLINE` | `procurement_demands.target_date` as ISO `YYYY-MM-DD` |

Internal rule alerts are immutable per business key: a revision that changes
`interval_start_utc` or `severity` creates a new alert id and cancels the old
row (ADR-0010 §5), so `ALERT_NEW` is the normal creation path and
`ALERT_UPDATED` covers official-warning revisions and terminal status changes.

Generation is an idempotent upsert/ignore owned by the T1-13/T1-15/T1-16 hooks.
This ADR and the contract only define the vocabulary, the recipe and the read
surface; they do not generate notifications.

### 5.3 Read surface and ownership

- `GET /notifications` is global (D-36): no `region_id`, filtered by
  `user = caller` and `mode` (default `LIVE`). New query parameters:
  `unread_only` (default `false`) and `page`/`page_size` (1-based, 25 default,
  max 100, matching the demand list). Order `created_at DESC, id DESC`.
- `POST /notifications/{notification_id}/read` marks one row read. It is
  idempotent. A row belonging to another user, a row in another mode, or an
  unknown id is **`404`, never `403`** — a user must not be able to probe
  another user's notification ids.
- `POST /notifications/read-all` sets `read_at = now()` on the caller's unread
  rows in the requested mode and returns `updated` plus `unread_total = 0`.
- Reading and marking read are low-consequence and are **not audited** (BR-09
  targets consequential actions and decisions). No email, SMS, push or webhook
  exists (C-14).
- Category configuration: the stable category constants above are implemented.
  **Per-user muting is rejected for this round** and recorded as not
  implemented. It needs a new `notification_preferences` table (or a new
  `users` column), a write endpoint and a spec change to `specs/03` §2.4
  `User`; `specs/04` §4 explicitly defers the full preference centre, and
  NFR-09/C-18 prefer no extra table for a non-promised feature. The UI groups
  by `category` today; muting can be added later without changing the
  notification schema.

## 6. RBAC and audit

| Endpoint | Admin | Specialist | Manager |
|---|---|---|---|
| `GET`/`PUT /admin/priority-weights` | A | — | — |
| `GET …/cases/{case_id}/shortlist` | A | S | S |
| `GET /notifications`, `POST …/read`, `POST …/read-all` | own | own | own |

`A` = allowed, `S` = region-scoped on the case region (enforced in the query,
not only the route guard), `—` = denied, `own` = filtered to the caller's
`user_id` and mode. An existing case outside the caller's region scope is
`403`; an unknown case, a case in the other namespace, or another user's
notification is `404` (D-54).

Audit names (existing `<entity>.<past_tense>` style):

| Event | `actor_type` | When |
|---|---|---|
| `priority_weights.created` | `USER` | a new weight version is accepted; `before` = previous active weights, `after` = version, weights, `effective_from`, note |

No audit row is written for shortlist reads, notification reads, or automatic
priority scoring. Scoring is derived and recorded in the case row; the case
creation/update audit row must include `priority_score`, `confidence` and
`priority_components.weights_version` so scoring is not silent.

## 7. Migration `0005` — `priority_weight_versions`

One Alembic revision, `down_revision = "0004_case_metrics"` (T1-13 owns
migration `0004_case_metrics_severity_override.py`, revision id
`0004_case_metrics`; the orchestrator sequences the head). One new small table,
no change to existing tables, no new service.

| # | Column | Type | Null | Constraint |
|---|---|---|---|---|
| 1 | `id` | `sa.Uuid()` PK | no | `pk_priority_weight_versions` |
| 2 | `mode` | `sa.String(32)` (non-native `LIVE`/`REPLAY`, `name="mode"`) | no | `ck_priority_weight_versions_mode` |
| 3 | `version` | `sa.SmallInteger()` | no | `ck_priority_weight_versions_version_positive`: `version >= 1` |
| 4 | `severity_weight` | `sa.Numeric(4, 3)` | no | `ck_priority_weight_versions_weights_range` (below) |
| 5 | `urgency_weight` | `sa.Numeric(4, 3)` | no | same CHECK |
| 6 | `demand_priority_weight` | `sa.Numeric(4, 3)` | no | same CHECK |
| 7 | `freshness_weight` | `sa.Numeric(4, 3)` | no | same CHECK |
| 8 | `effective_from` | `sa.DateTime(timezone=True)` | no | — |
| 9 | `created_by` | `sa.Uuid()` FK `users.id` `ondelete='RESTRICT'` | yes | `fk_priority_weight_versions_created_by_users`; null for seeded rows |
| 10 | `created_at` | `sa.DateTime(timezone=True)` `server_default=now()` | no | — |
| 11 | `note` | `sa.Text()` | yes | admin justification |

Table constraints/indexes:

- `uq_priority_weight_versions_mode_version`: `UNIQUE (mode, version)`.
- `ck_priority_weight_versions_weights_range`:
  `severity_weight BETWEEN 0 AND 1 AND urgency_weight BETWEEN 0 AND 1 AND
  demand_priority_weight BETWEEN 0 AND 1 AND freshness_weight BETWEEN 0 AND 1`.
- `ck_priority_weight_versions_weights_sum`:
  `abs(severity_weight + urgency_weight + demand_priority_weight +
  freshness_weight - 1.0) <= 0.001`.
- `ix_priority_weight_versions_mode_effective_from` on
  `(mode, effective_from)` for the effective-row lookup.

Notes:

- No `updated_at` and no `effective_to`: append-only (ADR-0010 §2 shape).
- `mode` is `sa.String(32)` plus the explicit CHECK above (or the repo's
  `enum_type(Mode, "mode")`, which emits the same non-native VARCHAR + CHECK);
  never a PostgreSQL native enum.
- No seed inside the migration. The seed loader inserts version `1` for `LIVE`
  and `REPLAY` (`0.300/0.250/0.250/0.200`,
  `effective_from = 2026-01-01T00:00:00Z`, `created_by = null`), idempotent on
  `(mode, version)`, matching how rule thresholds are seeded.
- `downgrade()` raises `RuntimeError` first if any row exists, then drops the
  index, the CHECKs, the FK and the table. Append-only configuration must not
  be silently discarded by a downgrade (same guard style as `0004`).
- ORM: `PriorityWeightVersion` in `app/models/priority.py` (implementation
  lane), using the repo's `enum_type(Mode, "mode")` and `Numeric`-as-`float`
  convention.

## 8. Contract deltas published with this ADR

`docs/contracts/openapi.yaml` (additive; path count `34 → 38`):

- `Case.priority_components` becomes `PriorityComponents` (nullable when not
  yet scored); `Case.confidence` is published.
- New paths:
  - `GET /admin/priority-weights`, `PUT /admin/priority-weights`
  - `GET /regions/{region_id}/cases/{case_id}/shortlist`
  - `POST /notifications/{notification_id}/read`
  - `POST /notifications/read-all`
- `GET /notifications` gains `unread_only`, `page`, `page_size` and a typed
  `NotificationList` response.
- New schemas: `PriorityWeights`, `PriorityWeightsVersion`,
  `PriorityWeightsState`, `PriorityWeightsUpdate`, `PriorityComponent`,
  `PriorityComponentInput`, `PriorityComponents`, `MissingPriorityInput`,
  `ShortlistResponse`, `ShortlistEntry`, `ShortlistExclusion`,
  `ShortlistExclusionReason`, `CooperationSummary`, `Notification`,
  `NotificationType`, `NotificationCategory`, `NotificationList`,
  `NotificationReadAll`.
- New parameter `NotificationId`.

No existing path is removed or renamed; no D-34…D-37 shape changes. The
`priority_components` change is a tightening of a previously untyped object
with no declared properties, so no published field disappears.

## 9. Spec deltas the orchestrator must apply (do not edit specs from here)

**a. `specs/06` §2 RBAC matrix** — add three rows:

```text
| View contractor shortlist for a case | A | S | S |
| Configure priority weights (`GET`/`PUT /admin/priority-weights`) | A | — | — |
| Read/mark own in-app notifications | A (own) | A (own) | A (own) |
```

and add to the rules list:

```text
- Notifications are global user chrome (D-36), not a region view: every caller
  reads and updates only rows where `user_id` is their own. Another user's
  notification id, an unknown id, or a row in the other mode returns `404`,
  never `403`. No email/SMS/push transport exists (C-14).
- Priority weights are admin-only, mode-scoped and append-only. `PUT` on
  `REPLAY` returns `409`; a new version applies from `effective_from` and does
  not rewrite existing case scores or their stored components.
- The shortlist is read-only and region-scoped. `ADMIN` may read any region;
  `SPECIALIST`/`MANAGER` outside the case region receive `403` for a case that
  exists; an unknown case, or a case that exists only in the other namespace,
  receives `404` (D-54). No outreach is performed.
```

**b. `specs/10` — new acceptance scenarios** (numbers after AC-21; renumber if
the orchestrator prefers):

```text
### AC-22 — Priority configuration, components and confidence

**Given** a case with a linked alert and demand,
**When** priority is computed twice with the same inputs, and again after an
admin publishes a new weight version,
**Then** the first two results are identical; every component carries its
input, presence flag, weight and a stable missing reason code; a missing or
unrecognised input lowers `confidence` and is labelled `UNKNOWN`/`PARTIAL`,
never silently scored as zero; `priority_score` is unchanged by setting or
clearing `human_severity_override`; the score records `weights_version` and the
four weights used; `PUT /admin/priority-weights` is audited and `REPLAY`
returns `409`.

Links: P1-11, P1-15, BR-09, C-02, C-09, ADR-0013, ADR-0014.

### AC-23 — Shortlist explanation and notification ownership

**Given** a case in a region with approved and non-approved contractors,
**When** the shortlist is requested twice and a notification is marked read,
**Then** both shortlist responses have the same total order; every eligible row
exposes all §9 ranking keys and reasons; every excluded row has a stable
`reason_code` and a human reason; an empty eligible list is `200`, not an
error; no communication or case mutation is produced; a caller cannot read or
mark another user's notification (`404`), notifications are deduplicated per
user/type/entity/change version, and no email/SMS is sent.

Links: P1-12, P1-14, BR-03, C-06, C-14, D-36, ADR-0014.
```

**c. `specs/12` — new confirmed decisions and assumptions:**

```text
| D-44 | Priority weights are stored in the append-only, mode-scoped
`priority_weight_versions` table (migration `0005`), selected by highest
`version` with `effective_from <= as_of`; `REPLAY` is seed-owned and immutable
through the API; a change is audited (`priority_weights.created`) and never
rewrites existing scores. Environment-only weights are rejected. | Architect,
2026-12-06 (contract freeze; owner review at G2) |
| D-45 | The contractor shortlist is a read-only nested endpoint with hard
gates (approval, verified `SALVAGE`, restricted-material qualification, no
conflict flag) and a fixed total order over the §9 ranking keys; an empty
eligible list is `200`; no outreach is performed. | Architect, 2026-12-06
(contract freeze; owner review at G2) |
| D-46 | Notifications are global, own-rows-only and deduplicated on
`sha256(user_id \| type \| entity_type \| entity_id \| change_version)`; the
contract adds mark-one-read and mark-all-read. Per-user category muting is not
implemented in the MVP (no new table); `category` is a server-side derived
grouping. | Architect, 2026-12-06 (D-36 follow-up; owner review at G2) |
```

```text
| A-12 | `Contractor` has no `active` column; `specs/03` §9 "approved and
active" is represented by `approval_status = APPROVED` (suspension is
`SUSPENDED`). | A separate inactive flag would keep an approved contractor out
of the shortlist; seed and API must set `SUSPENDED` instead. |
| A-13 | `Region` has no language field; shortlist language match uses a
documented per-region-code working-language constant. | The key becomes
data-driven only after a `Region.languages` model change; ranking, not
eligibility, is affected. |
| A-14 | Restricted material for the shortlist gate means the linked demand's
species has a non-null `cites_appendix`. | If the owner prefers a
regulatory-restriction lookup, the gate is stricter/looser without changing
the response shape. |
```

**d. `specs/12` §7 ADR index** — add:
`| 0014-priority-weights-and-shortlist.md | Priority weight versions, component normalisation, shortlist tie-breaks, notification read state and dedup. |`

**e. `specs/03` §8/§9 (optional clarification, same meaning)** — add:
"weights are stored as append-only mode-scoped versions; a component with a
missing or unrecognised input adds nothing to the weighted total (the
denominator stays the full weight sum) and lowers `confidence`" and "ranking
tie-breaks are capability count, coverage, language, cooperation, workload,
name, id".

**f. `docs/specs/07` / `docs/specs/09`** — no change. No provider limit or
Gemini behaviour is touched by this record.

**g. `specs/03` §2.3 (optional, for completeness)** — add a
`PriorityWeightVersion` configuration entity: `id`, `mode`, `version` (unique
per mode, monotonic), `severity_weight`, `urgency_weight`,
`demand_priority_weight`, `freshness_weight` (each `0…1`, sum within
`1.0 ± 0.001`), `effective_from`, `created_by?`, `created_at`, `note?`;
append-only, selected by the highest `version` with `effective_from <= as_of`.
It is admin configuration, not an operational record, so it carries no
soft-delete and no `effective_to`.

## 10. Consequences

Positive: the priority score is reproducible and fully explainable; an admin
can tune weights without a redeploy while old scores keep the weights they
recorded; the shortlist has one total order and separates legal/qualification
gates from ranking; notifications gain a read surface without a new service,
new transport or a `region_id`; every new field maps to an existing model column
or is explicitly derived.

Negative: one more small table and one more migration (`0005`); the open queue
can briefly mix weight versions until an explicit rescore exists; the language
key is a documented constant because `Region` has no language column; per-user
notification muting is not delivered; `contractor.cooperation_history` is read
as an untyped document for the conflict flag (absence is not proof).

Mitigations: `weights_version` on every stored component and effective dating
make the mixed-version window visible; the shortlist payload echoes
`ranked_by` and per-key reasons; the category constants leave room for a later
preference table; the conflict flag is labelled as "recorded"/"not recorded",
never as a safety clearance.

## 11. Alternatives considered

- **Weights in environment variables:** no version identity, no effective date,
  no audit, no per-mode value, restart required. Rejected (§3).
- **Weights as a JSONB column on `regions`:** no per-version row, no sum CHECK,
  no effective selection. Rejected.
- **Store only the scalar score:** AC-05 and P1-11 require stored, displayed
  components; without them the score is unexplainable. Rejected.
- **Treat a missing input as `0` silently:** turns "unknown" into "lowest" and
  violates §8/C-09. Rejected; the chosen form keeps the full denominator but
  makes every absence explicit through `input_present` and `missing_inputs[]`.
- **Re-normalise over the surviving weights:** lets a case with one strong input
  out-rank a complete case and misstates the spec's weighted sum. Rejected.
- **Guess a mid-point for unrecognised severity labels:** would invent provider
  semantics and contradict C-16. Rejected in favour of an explicit absence with
  a confidence drop.
- **Map national colour codes globally:** colour order differs by provider;
  unverified. Deferred to a provider-specific ADR.
- **Retroactively rescore every open case on `PUT`:** makes the queue instantly
  consistent but rewrites historical explanations and adds a bulk mutation to a
  configuration endpoint. Rejected in favour of effective dating (ADR-0010
  precedent).
- **Include every contractor in `excluded[]`:** leaks cross-region names and
  confuses "not a candidate" with "failed a gate". Rejected.
- **`409` when no contractor is eligible:** makes a normal business outcome an
  error and hides the exclusion reasons. Rejected.
- **Per-user notification muting now:** needs a table/column, a write endpoint
  and a `User` spec change for a feature the spec defers. Rejected for the MVP;
  category constants keep the door open.
- **Audit every notification read:** noisy, low-consequence, and not what BR-09
  targets. Rejected.

## 12. Verification

- AC-05/AC-22: the same case scored twice yields identical components, weights
  and score; a missing severity label yields `confidence < 1`, the weight is
  excluded, and `missing_inputs[].reason_code` is stable.
- ADR-0013 §3 regression: setting and clearing `human_severity_override`
  leaves the serialised `priority_components` and `priority_score`
  byte-identical.
- Weights: `PUT` with a sum outside `1.0 ± 0.001` → `422`; `REPLAY` → `409`;
  a valid `PUT` writes one `priority_weights.created` row and does not change
  existing case scores; non-admin → `403`.
- Shortlist: two runs produce the same identifier order; a PENDING contractor
  is `NOT_APPROVED`; an unverified `SALVAGE` row is
  `REQUIRED_CAPABILITY_UNVERIFIED`; a CITES species without
  `RESTRICTED_MATERIAL` is excluded; a region with only excluded contractors
  returns `200` with `eligible: []`; `eligible_count + excluded_count =
  candidate_count`; no `communications` row is created.
- Notifications: duplicate generation for the same change version inserts one
  row; another user's id → `404`; `read-all` is idempotent; `unread_only`
  filters correctly; page/total are consistent.
- Migration: `0005` upgrade/downgrade round-trip; the sum CHECK rejects
  `0.30/0.25/0.25/0.10`; the unique `(mode, version)` rejects a duplicate.

## 13. Risks and unknowns

- **R-01 — mixed weight versions in the open queue** until an explicit rescore
  exists. Mitigated by `weights_version` on every stored component and by
  effective dating; accepted for the demo, revisit after G2.
- **R-02 — language heuristic.** The region working-language constant is an
  assumption (A-13), not provider data. If the owner adds `Region.languages`,
  the constant is replaced without changing the response shape.
- **R-03 — "active" gap.** §9 says "approved and active" but the model has no
  `active` column (A-12). Suspension is the operational signal; a future
  `active` column would add a gate without changing the reason-code enum.
- **R-04 — conflict flag is free-form.** `cooperation_history.conflict_flag` is
  not a typed column; a malformed document is treated as "no flag recorded",
  never as a conflict-free proof (C-09).
- **R-05 — notification `CASE_ASSIGNED` dedup** depends on T1-15 incrementing
  `acquisition_opportunities.version` on assignment. If it does not, the dedup
  key collapses a reassignment; the hook must bump the version.
- **R-06 — legacy `priority_components` JSONB.** The column is `NOT NULL` with
  a `{}` default and a DB test writes a partial object
  (`tests/backend/db/test_schema_db.py`). The read serialiser must build the
  typed response explicitly (map `{}`/unknown shapes to `null`) rather than
  dumping the raw JSONB, or response validation fails. T1-14 owns that mapping.
- **Unverified library/provider facts:** none. This record introduces no
  dependency and makes no provider-limit claim, so `context7` verification was
  not applicable.
