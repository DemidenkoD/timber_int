# ADR-0017 — Phase 1 POC Simplifications and Region-Scope Amendment

**Status:** accepted — §1–§4 are owner decisions of 2026-12-06 (POC scope); §5 is
an architect amendment to ADR-0015 §2.1, owner review at G2 · **Date:** 2026-12-06

**Basis:** `specs/03` §6/§10/§11, `specs/04` P1-13/P1-15/P1-17, `specs/06` §2,
`specs/12` D-24/D-39/D-43/D-48/D-54, ADR-0004, ADR-0009, ADR-0010 §3, ADR-0013 §8,
ADR-0014 §7, ADR-0015 §2.1. Read-only inputs: `src/backend/app/workflow/`
(`matrix.py`, `evidence.py`), `src/backend/app/replay/service.py`,
`src/backend/app/export/service.py`, `src/backend/app/audit/service.py`,
`src/backend/app/auth/` (`service.py`, `dependencies.py`, `tokens.py`, `routes.py`).

**Scope:** five POC-scope decisions that were taken in implementation and had no
written record. This ADR changes no state machine, adds no table, no endpoint,
no service and no dependency (NFR-09/C-18). §1–§4 reconcile code with
`specs/03`/`specs/04`/`specs/06`; §5 reconciles the auth implementation with
ADR-0015.

**Related:** BR-06, BR-09, BR-10, C-04, C-05, C-09, C-17, C-18, D-24, D-39,
D-43, D-48, D-54, P1-13, P1-15, P1-17, AC-07, AC-09, AC-17, AC-21.

**Numbering note:** `specs/12` already uses D-48 (T1-24 evidence/version bump).
This record therefore proposes **D-49…D-53** (§7) and no new assumption.

## 1. Compliance checklist v1 — three blocking items, four advisory

**Context.** `specs/03` §10 lists seven mandatory-for-approval items, four of
them qualified "where applicable" (`HARVEST_PERMIT`, `TRADE_PERMISSION`,
`SITE_ACCESS`, `CONTRACTOR_QUALIFICATION`). Read literally, every submission must
make all seven `VALID`, so a case that genuinely has no export permission can
never reach `APPROVED` — a POC dead end. Before this decision the gate
(`workflow/matrix.py:require_all_items_valid`) treated *every submitted* row as
blocking and the submitted review always stayed `decision = PENDING`, so a core
item that was never submitted was not named anywhere and a non-applicable
advisory item could not be dismissed as a warning.

**Decision (owner 2026-12-06, POC).**

- **One checklist version:** `v1`. `ComplianceReview.checklist_version = "v1"`
  for every review in this POC.
- **Core items — block approval:** `OWNERSHIP`, `ORIGIN_TRACEABILITY`,
  `SPECIES_IDENTIFICATION`.
- **Advisory items — warnings, not blockers:** `HARVEST_PERMIT`,
  `TRADE_PERMISSION`, `SITE_ACCESS`, `CONTRACTOR_QUALIFICATION` (the "where
  applicable" rows of `specs/03` §10).
- **`decision` is computed at submission:** `PASSED` iff every core code is
  present in `items` **and** has status `VALID`; otherwise `PENDING` (evidence
  review still open). `PASSED` is the only pass value; `BLOCKED` and `REJECTED`
  stay unused in Phase 1 — `REJECTED` is a reviewer outcome on the transition,
  never a computed value.
- **Approval requires `PASSED`:** the `COMPLIANCE_REVIEW → APPROVED` guard reads
  the latest `v1` review and fails with `409` when it is not `PASSED`. The `409`
  message **names every missing/non-`VALID` core code** and lists the advisory
  warnings separately. A refused attempt writes nothing (no
  `case.transitioned` row); the audit-safe outstanding-code list
  (`missing_items`, codes and statuses only) is recorded when a manager sends the
  case back with `RETURNED_FOR_EVIDENCE`.
- **Missing ≠ UNKNOWN:** an omitted core code is a failure of the submission,
  not an implicit `UNKNOWN` pass (C-05/C-09). Advisory rows may be omitted or
  `UNKNOWN` and still yield `PASSED`; the warning is displayed and audited.

**Delivery status.** In flight: `src/backend/app/workflow/checklist.py` is the
delivery target (being implemented by the workflow agent at the time of writing,
uncommitted), and this section is its acceptance contract — the codes, the split
and the derived decision live in that one module once it lands. The first draft
of this ADR named `BLOCKED` for the non-passed state; the value agreed for the
implementation is `PENDING` and this section is reconciled to it — changing it
back is one line in `_non_passed_decision`, with no schema or contract impact.

**Why this is BR-06/C-05-compliant.** C-05 blocks approval on *mandatory*
evidence; it does not say every conceivable document is mandatory for every
case. BR-06 itself says "…as relevant". v1 fixes only the POC reading of
"relevant": ownership, origin and species are always mandatory; the four
permit-class items are evidence a reviewer must see and acknowledge but cannot
block on in the demo. **G2 obligation:** the owner confirms this split and the UI
shows the advisory warnings before approval; a finding here is a spec change,
not a code tweak.

**Extending to real applicability without rewriting stored rows.** Stored
reviews keep the shape they already have: `checklist_version` plus
`items[]` of `{item, status, evidence_document_id?, note?}`, where `item` holds
one of the seven stable codes. Applicability is a **service-layer resolution**,
keyed by code, evaluated at submission:

1. keep the seven stable codes as the stored vocabulary;
2. make which codes are blocking a property of the checklist **version**
   (`v1` = the split above; a future `v2` may promote `TRADE_PERMISSION` to
   blocking when the species has a non-null `cites_appendix`, mirroring the
   ADR-0014 §4.2 restricted-material rule);
3. never back-fill or re-write old rows: a `v1` review keeps its stored
   `checklist_version` and is evaluated under `v1` rules forever.

No migration is needed in any step: the codes and statuses are the same, only
the version's rule table changes.

## 2. REPLAY POC exceptions — two named, REPLAY-only purge paths (plus the separate seed-reset exemption)

**Context.** BR-09 and `specs/03` §11 make audit and versioned configuration
append-only; `specs/03` §11 nevertheless ends with "Replay reset deletes only
`mode = REPLAY` rows for the scenario namespace". Implemented literally, a reset
would leave REPLAY audit rows and REPLAY evidence files behind, so a rerun would
show the previous run's decisions and orphan documents — AC-17 fails and the
namespace is no longer reproducible. The committed code already treats the
replay reset as **two** exceptions; the docs described one before this record.

**Decision (owner 2026-12-06, POC).**

- **Exception A — REPLAY scenario purge, including REPLAY audit rows.**
  `reset_replay` deletes every REPLAY scenario row in FK-safe order, `audit_logs`
  included, and removes the REPLAY document tree
  (`STORAGE_PATH/documents/REPLAY/**`). `LIVE` audit and `LIVE` evidence remain
  append-only: no `LIVE` row can match any purge statement, and BR-09 keeps its
  full force outside REPLAY.
- **Why:** REPLAY is a synthetic, reproducible namespace seeded from fixtures;
  it performs no consequential action (no outreach, no approval of a real case,
  no external communication, BR-10). Keeping a synthetic decision trail that the
  next reset immediately invalidates would make the demo lie about its own
  state. A reviewer reading REPLAY audit is reading fixture provenance, not a
  compliance record.
- **Guards (all four required):**
  1. every statement carries exactly one explicit `mode == REPLAY` predicate;
  2. the deletes exist in **one named builder**
     (`replay/service.py:replay_scenario_delete_statements()`), asserted by an
     AST guard test that no other `delete()` of those models exists;
  3. the reset appends exactly one `replay.reset` audit row (actor, counts,
     scenario clock) so the destructive act is itself recorded;
  4. file removal touches only the `documents/REPLAY` subtree; a missing
     directory is a no-op and a filesystem error is logged, never rolled back
     into the database transaction.
- **Exception B — REPLAY versioned seed purge.** The reset also deletes REPLAY
  rows of `rule_thresholds` and `priority_weight_versions` through a second
  named builder (`replay_versioned_purge_statements()`), because a re-seed needs
  the version chain cleared first and the API can never rewrite it
  (ADR-0010 §3, ADR-0014 §7). Docs must stop calling the versioned purge "the
  single" append-only exception: there are **two** REPLAY-only ones.

**Separate and not an exception added here: the pre-existing seed-reset
exemption.** `reset_seed` already deletes the **seed-owned** rows of
`rule_thresholds` and `priority_weight_versions` it created, in the mode being
re-seeded (ADR-0010 §3, ADR-0014 §7), before re-inserting them. That path is
older than this ADR, applies to deterministic seed rows only (`created_by =
NULL`), and is **unchanged** here (D-50). The complete, literal append-only
statement therefore has three parts, not one:

| Path | What it may delete |
|---|---|
| API | nothing (append-only; a change is a new version, a disable is a new version). |
| Seed reset | only the seed-owned versioned rows it created, in the mode being re-seeded (pre-existing exemption). |
| Replay reset | every REPLAY row (scenario incl. audit) + the REPLAY versioned seed rows + `documents/REPLAY/**` (the two REPLAY-only exceptions above). |

**Consequences.** AC-17 and AC-21 become reproducible by construction; the
append-only rule is now stated as "append-only, with two REPLAY-only reset
exceptions **and** the pre-existing seed-reset exemption for seed-owned versioned
rows"; `LIVE` guarantees are unchanged and are proved by byte-identical `LIVE`
snapshots across a replay reset (guard test). A REPLAY export taken before a
reset is not a historical record — consistent with §3 (the export is a derived
snapshot).

## 3. Export carries per-case severity-override history

**Context.** `specs/04` P1-17 requires the case-history export to include
`human_severity_override` **history** (D-39/D-40). ADR-0013 §7 publishes only the
current override columns on `CaseMetricRow`; the history itself lives in the
`case.severity_override_set` / `case.severity_override_cleared` audit rows and is
otherwise visible only through audit inspection.

**Decision (owner 2026-12-06, POC).** Every exported case row gains
`severity_override_history`: an **ascending** array derived from that case's
override audit rows.

| Field | Source | Note |
|---|---|---|
| `level` | `after["human_severity_override"]` (SET) / `before["human_severity_override"]` (CLEARED) | normalized `LOW`/`MEDIUM`/`HIGH`/`EXTREME`. On `CLEARED` it is the level that was removed, taken from the `before` snapshot — not null. |
| `raw` | same snapshot as `level`: `human_severity_override_raw` from `after` (SET) or `before` (CLEARED) | provider label snapshot; may be `null` when the provider gave none. |
| `reason` | SET: `after["severity_override_reason"]`; CLEARED: `after["reason"]` | the action's **own** reason (the override reason on SET, the clear reason on CLEARED); `null` if none was recorded. A `CLEARED` entry never reads a reason from `before`. |
| `actor_id` | `AuditLog.actor_id` | the user who set or cleared it; `null` for a system row. |
| `at` | `AuditLog.created_at` | UTC instant of the event, **not** `severity_override_at`; `null` if the row carries none. |
| `action` | audit `action` | `SET` for `case.severity_override_set`, `CLEARED` for `..._cleared`. |

- Ordering: `at` ascending, tie-broken by audit row id ascending, so two
  identical exports are byte-identical (AC-17).
- A case with no override events exports `[]`, never an omitted field. In CSV the
  array is one cell holding a compact JSON array, so the column count stays
  stable and no value is lost.
- **The audit log remains the authoritative history.** The export is a derived
  evaluation artefact: it is recomputed per request, is not stored, and is
  bounded by audit retention (PD-07). `Case.human_severity_override` stays the
  current state; the array is not a second source of truth.
- No new table, no migration: the derivation reads `AuditLog` by
  `entity_type = 'case'` (the shipped case audit rows use `"case"`, not
  `"acquisition_opportunity"`), `entity_id = case_id`, `mode`, and the two
  action names.
- REPLAY exports read REPLAY audit rows only (mode scope, C-04); after a reset
  the array is empty for the re-seeded cases, which the §2 exceptions already
  imply.

**Delivery status.** In flight: `export/service.py:_override_history`,
`SeverityOverrideHistoryEntry` and the CSV column are the delivery target
(uncommitted at the time of writing); additive, no migration.

## 4. `GET /admin/audit` follows the scoped matrix of `specs/06` §2

**Context.** `specs/06` §2 says "View audit trail | A | S (own cases) |
S (regions)". The route was first written admin-only, so a Manager or Specialist
could not see the trail of a case they are allowed to work — the matrix and the
implementation disagreed. The scoped row set is implemented in
`audit/service.py:_visibility_predicate` (uncommitted at the time of writing), but
the route docstring still says "admin-only" and the rule had no written record.

**Decision (owner 2026-12-06, POC).** `GET /admin/audit` keeps its path and its
**response shape unchanged**, but the row set is scoped by role:

| Caller | Rows returned |
|---|---|
| `ADMIN` | every row in the requested mode (no region restriction). |
| `MANAGER` | rows whose derived region is inside the caller's region scope. |
| `SPECIALIST` | rows for cases the caller owns. |
| any other caller | `403`. |

- Region derivation is the existing mode-aware expression
  (`audit/service.py:_region_expression()`); a row whose region cannot be
  derived is **excluded** for a scoped caller — fail closed, never "unscoped".
- The optional `region_id` filter is intersected with the caller's scope, as in
  the export (D-43): an out-of-scope or empty intersection returns an empty page
  rather than an error. This is a **query filter**, not a path id, so it does
  not change the D-54 path rule (an existing case outside scope → `403`, an
  unknown id or a case in the other namespace → `404`).
- Specialist scope is "cases they own" (`acquisition_opportunities.owner_id`),
  matching `specs/06`; rows for non-case entities stay invisible to a
  specialist.
- **Integration health and admin thresholds remain `ADMIN`-only** (`/admin/*` is
  otherwise admin-only; this is a two-role read widening for audit alone, not a
  general prefix change).
- Reads stay read-only: nothing is rewritten, and every request still filters on
  exactly one `mode` (C-04).

**Consequences.** D-37's "admin catalogue read is the sanctioned unscoped read"
stays true; audit is *scoped*, not unscoped, so it does not weaken it. ADR-0011
§5(a) and other "audit is admin-only" arguments are corrected in place to say
"admin-only before ADR-0017 §4; scoped after".

## 5. Region scope is operational and keyed by code (amends ADR-0015 §2.1)

**Context.** `users.region_ids` stores LIVE region UUIDs (ADR-0015 §2.1, seed
resolves code → LIVE id). LIVE and REPLAY regions are separate rows with
different UUIDs for the same `Region.code`. Guards compare ids, so a principal
stored with a LIVE id is denied on a REPLAY region id and the seeded REPLAY demo
is unreachable — the exact failure AC-17/AC-21 demos would hit.

**Decision (amendment to ADR-0015 §2.1, in place there).** Region scope is
**operational, keyed by `Region.code`**; storage keeps LIVE ids as the storage
form only.

- On **principal resolution** (`get_current_user`) and on **token minting**
  (login and refresh), the stored ids are resolved to their codes and expanded
  to the ids of **every region with those codes, in both `LIVE` and `REPLAY`**.
  The token's `region_ids` claim is a cache of that expansion; the request path
  re-derives it from the user row, so an older token cannot pin a user to
  LIVE-only scope.
- **Fail closed:** `"*"` is unrestricted and is never expanded; an empty scope
  stays empty and can never become "all regions"; an unknown or malformed id
  grants nothing (dropped, not widened); the expansion is never widened beyond
  the supplied codes — no code is added that the user did not hold.
- Guards keep comparing ids (no signature change), and the region a request
  targets must exist in the requested mode: a region id from the other namespace
  is `404` (D-54), while an existing region outside the caller's scope is `403`.
- Deterministic order (`code`, `mode`, `id`) so the token claim and `/auth/me`
  are stable across runs.
- Codes are never stored in `users.region_ids`; they are the authorization
  vocabulary, not the storage vocabulary.

**Consequences.** The seeded REPLAY scenario is reachable with the same six
accounts — this is what makes the REPLAY demo usable end to end; no schema
change, no second scope column, no mode column on `User`.
The cost is one region lookup per authenticated request (already needed for the
user row) and one join-free expansion at login. AC-09's region matrix must add
one REPLAY case per regional account (see §8).

## 6. Consequences and alternatives (all five decisions)

**Positive.** The compliance gate becomes expressible for a POC case while
keeping C-05 hard for the three items that always matter; REPLAY is genuinely
reproducible and the append-only exceptions are named, enumerated and tested,
with the older seed-reset exemption stated separately rather than silently
merged into them; P1-17's override history is satisfied without a second history
table; the audit surface matches `specs/06` §2 with no response change; the
seeded REPLAY demo is reachable without duplicating user rows per mode. No
table, endpoint, service, dependency or measurable footprint is added (NFR-09,
C-18).

**Negative.** v1's blocking/advisory split is a POC reading of "where
applicable" and needs G2 confirmation; a REPLAY audit trail is deliberately not
a durable record; the export's override history is bounded by audit retention;
managers and specialists now depend on region derivation in audit, which must
not silently widen (guard tests in §8); the scope expansion adds a lookup to
every request.

**Alternatives considered.**

- **Seven blocking checklist items (literal `specs/03` §10).** Unworkable for
  cases without export/site-access evidence; blocks the POC's own happy path.
  Rejected by the owner.
- **Drop the advisory items entirely from v1.** Simplest, but hides information
  from the reviewer and quietly weakens BR-06's "as relevant". Rejected: they
  are recorded and displayed as warnings.
- **Store applicability per review row (`blocking: bool`).** Makes the stored
  row carry a policy decision that later versioning would have to rewrite.
  Rejected; applicability belongs to the checklist version.
- **Keep REPLAY audit rows across a reset (single "versioned purge" exception
  only).** Historical-looking decisions survive a reset and contradict the
  reset's own audit counts. Rejected by the owner.
- **Delete the REPLAY documents rows but keep the files.** Orphaned evidence on
  disk with no metadata row; a privacy and disk-budget defect. Rejected.
- **Build `severity_override_history` at write time into a new table.** A second
  history table with its own retention for a rare event; ADR-0013 already
  rejected the analogue for metric adjustments (NFR-09). Rejected.
- **Make a new `/manager/audit` path instead of scoping `/admin/audit`.** Two
  read paths, two shapes, and a path that no longer matches `specs/06`. Rejected;
  scoping the row set keeps one response shape.
- **Store both LIVE and REPLAY ids in `users.region_ids`.** Duplicates every
  user row per mode and re-creates the drift the amendment removes. Rejected.
- **Add a `mode` column to `User`.** Changes the identity model for a scoping
  problem; user rows are deliberately mode-agnostic (ADR-0015 §1). Rejected.

## 7. Spec and contract deltas (for the orchestrator / contract owner — not applied here)

**a. `specs/12` — confirmed decisions (owner, 2026-12-06).** These rows are now
recorded in `specs/12` as **D-49…D-53**; the orchestrator added **D-54** (the
403/404 split) alongside them. The adopted D-50 text is authoritative and adds
the seed-reset sentence reproduced below.

```text
| D-49 | POC compliance checklist `v1`: core items OWNERSHIP, ORIGIN_TRACEABILITY,
SPECIES_IDENTIFICATION block approval; advisory items HARVEST_PERMIT,
TRADE_PERMISSION, SITE_ACCESS, CONTRACTOR_QUALIFICATION are recorded warnings.
`decision` is computed at submission (PASSED iff every core item is present and
VALID, otherwise PENDING — PASSED is the only pass value, BLOCKED/REJECTED stay
unused in Phase 1); approval requires the latest v1 review PASSED; the 409
names the missing/non-VALID core codes and lists advisory warnings separately.
Extending to real applicability is a checklist-version change, never a rewrite
of stored reviews. | Owner, 2026-12-06 (POC; G2 confirmation of the split) |
| D-50 | REPLAY reset has exactly two sanctioned REPLAY-only exceptions: (a) the
scenario purge including REPLAY audit rows and the `documents/REPLAY` file tree,
and (b) the `rule_thresholds` / `priority_weight_versions` REPLAY purge. Both are
single named builders with an explicit `mode = REPLAY` predicate, both audited by
one `replay.reset` row. LIVE audit and LIVE evidence stay append-only; nothing
outside the REPLAY namespace is touched. The pre-existing seed-reset exemption
for seed-owned `rule_thresholds`/`priority_weight_versions` rows in ADR-0010 §3
and ADR-0014 §7 is separate and unchanged. | Owner, 2026-12-06 (POC; adopted as
specs/12 D-50) |
| D-51 | The case export carries per-case `severity_override_history` derived
ascending from `case.severity_override_set`/`case.severity_override_cleared`
audit rows ({level, raw, reason, actor_id, at, action: SET|CLEARED}); the audit
log remains authoritative and the export is a derived snapshot (P1-17). | Owner,
2026-12-06 (POC) |
| D-52 | `GET /admin/audit` is scoped per specs/06 §2: ADMIN all rows, MANAGER by
derived region scope, SPECIALIST only rows for cases they own; response shape
unchanged; integration health and threshold admin surfaces stay ADMIN-only; the
`region_id` filter is intersected with the caller's scope (empty, never 403).
| Owner, 2026-12-06 (POC) |
| D-53 | Region scope is operational and keyed by `Region.code`: storage keeps
LIVE ids, authorization resolves them to codes and accepts every region with the
same code in both LIVE and REPLAY, applied at principal resolution and token
minting. Fail closed: `*` unrestricted, empty stays empty, unknown/malformed ids
grant nothing, no widening across codes (ADR-0015 §2.1, amended). | Architect,
2026-12-06 (owner review at G2) |
```

**b. `specs/12` §7 ADR index — add:**
`| ADR-0017-phase-1-poc-simplifications.md | POC checklist v1 (3 blocking + 4 advisory items), two REPLAY-only append-only exceptions, export override history, scoped audit read, region scope by code (D-49…D-53). |`

**c. `specs/03` §10 — annotate the seven items** with their v1 class (`core` /
`advisory`) and add: "`decision` is computed at submission: `PASSED` iff every
core item is present and `VALID`; advisory items are warnings. Approval requires
the latest `v1` review `PASSED` (D-49, ADR-0017 §1)."

**d. `specs/03` §11 — replace** "RuleThreshold and WarningVersion are
append-only; they are never updated or deleted outside a replay reset." with the
D-50 wording: two REPLAY-only reset exceptions (scenario/audit purge + versioned
seed purge) plus the separate, pre-existing seed-reset exemption for seed-owned
rows (ADR-0010 §3, ADR-0014 §7); the `mode = REPLAY` reset sentence stays.

**e. `specs/04` P1-17 — add** `severity_override_history` to the export field
list (derived from audit, ascending, ADR-0017 §3).

**f. `specs/06` §2 — no change needed** (the row already reads "S (own cases)" /
"S (regions)"); add one rule line: "`GET /admin/audit` is scoped as above;
integration health and threshold configuration remain ADMIN-only (D-52)."

**g. `docs/contracts/openapi.yaml` (contract owner):** `ComplianceItem.item`
becomes the seven-code enum (keeping the field name `item`) with a description of
the core/advisory classes; the compliance submit response publishes the computed
`decision` (`PASSED`/`PENDING`) and the advisory warnings list;
`ComplianceReviewCreate` requires the three core codes; `CaseMetricRow` gains
`severity_override_history` (array, ascending) on the export schema;
`/admin/audit` documents the three role scopes (admin all, manager by region,
specialist own cases) instead of implying an admin-only read;
`/admin/integrations` and `/admin/thresholds` stay admin-only. No path is added
or removed.

**h. `docs/specs/07` / `docs/specs/09`** — no change. No provider limit or
Gemini behaviour is touched by this record.

**i. `specs/12` D-54 (orchestrator-added)** — the 403/404 split: an existing
case outside the caller's role/scope is `403`; an unknown id or a case in the
other namespace is `404`. ADR-0015 §5 and this record's own wording follow it;
no further ADR text is outstanding.

## 8. Verification

- **Checklist v1:** a submission with the three core codes `VALID` and no
  advisory rows → `decision = PASSED`; approval succeeds. A submission missing
  `ORIGIN_TRACEABILITY` → `PENDING`, approval → `409` whose message names
  `ORIGIN_TRACEABILITY` and writes no transition row; an advisory `UNKNOWN` never
  blocks and always yields a warning entry. A stored `v1` review is unchanged
  after a future `v2` rule table lands (row-immutability test).
- **REPLAY exceptions:** after a reset, `LIVE` audit and `LIVE` documents are
  byte-identical; no `REPLAY` audit row from the previous run survives;
  `documents/REPLAY` is re-created empty; `documents/LIVE` untouched; the
  scenario purge and the versioned purge each run through their single named
  builder (AST guard); exactly one `replay.reset` row is appended. A **seed**
  reset still removes only the deterministic seed-owned versioned rows it
  created, in the mode being reset (pre-existing exemption, unchanged).
- **Export history:** set → clear → set yields three ascending entries
  (`SET, CLEARED, SET`) with the right `level`/`raw`/`reason`/`actor_id`; the
  `CLEARED` entry carries the level/raw that were removed (from the audit
  `before` snapshot) and the **clear** reason (from the `after` snapshot), while
  each `SET` entry carries its override reason; two exports of unchanged data are
  byte-identical; a case without overrides emits `[]`; only `entity_type =
  "case"` audit rows are read; no `AuditLog` row is modified.
- **Scoped audit:** admin sees rows across regions; a manager sees only rows
  whose derived region is in scope (out-of-scope `region_id` → empty page, not
  `403`); a specialist sees only their own cases' rows, `403` for any other
  role; response schema unchanged; `/admin/integrations` remains `403` for
  manager and specialist.
- **Region scope:** a `demo-*` account stored with one LIVE region id can read
  the same region's REPLAY data; an existing foreign region is `403` in both
  modes, while a region id from the other namespace is `404` (D-54); a malformed
  stored id yields no access (not all access); `["*"]` behaves as unrestricted;
  two `/auth/me` calls return the same ordered ids.

## 9. Risks and unknowns

- **R-01 (G2 sign-off).** The 3+4 split is a POC reading of `specs/03` §10;
  without G2 confirmation a reviewer could read `HARVEST_PERMIT` as mandatory
  for a timber case. Mitigation: advisory warnings are visible and audited, and
  a `v2` promotion is a version-table change, not a data migration.
- **R-02 (audit scope semantics).** "Owns the case" is `owner_id` at read time;
  a reassignment moves old rows into/out of a specialist's view. Accepted for
  the POC (audit is append-only, only the read is scoped); note it in AC-09.
- **R-03 (REPLAY audit expectations).** Anyone treating a REPLAY audit row as a
  decision record is wrong; the UI must keep the REPLAY badge and the reset
  action's confirmation text explicit.
- **R-04 (export retention).** `severity_override_history` is bounded by audit
  retention (PD-07), like the metric-adjustment history in ADR-0013 §4.1.
  Accepted; no second table.
- **R-05 (scope expansion cost).** One extra region query per request; the region
  table is ten rows (`uq_regions_mode_code`), so the lookup is trivial and stays
  within the ADR-0008 budget. Peak RSS is re-measured at G2 with the existing
  checklist.
- **Unverified:** this record makes no library or provider claim, so `context7`
  was not applicable. The `ComplianceReview.items` shape is taken from the
  shipped code and contract (`{item, status, evidence_document_id?, note?}`);
  if the contract owner renames `item` to `code`, only the serialiser changes.
