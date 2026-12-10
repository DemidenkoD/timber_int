# 02 — Stakeholder Analysis Pack

**Status:** draft for T1-21 review · **Date:** 2026-12-07 · **Scope:** Phase 1 only
**Organisation:** fictional luxury-timber acquisition department (demo scenario)

> **Framing.** This is a student deliverable for ASAI-EVAL05. The organisation, contractors
> and demands are invented for the demo. No real person, supplier or personal data is
> represented (C-07). Statements marked `Z` are assumptions carried from the Teczka cards,
> not measurements.

## 1. Purpose and method

The pack identifies who matters to the Phase 1 platform, what each stakeholder needs, what
they fear, and — just as importantly — what the system **does not** give them. It grounds the
academic stakeholder analysis in the roles and screens that actually shipped, rather than in
an aspirational org chart.

Method: a documentary stakeholder analysis. Sources are the Teczka A4/A6 role table, the
role model in `docs/specs/02` §1–§2, the RBAC matrix in `docs/specs/06` §2, the implemented
enum `ADMIN`/`MANAGER`/`SPECIALIST`, and the seeded demo accounts (D-47). No interviews or
surveys were run; power/interest placements are analyst judgement (**PA-03**).

## 2. Stakeholder map (power / interest)

“Power” means the ability to stop, redirect or invalidate the deployment or its claims.
“Interest” means how much the stakeholder cares about the daily process. Placements describe
the fictional demo organisation only.

| | **Low interest** | **High interest** |
|---|---|---|
| **High power** | Finance controller (owns M2 unit-cost claim); external ERP owner | **Acquisition manager / Procurement Director**; **project owner / lecturer**; **platform administrator** (can block operation) |
| **Low power** | Fictional contractors; external warning providers | **Acquisition specialists** (8–10 daily users); data analyst; development agents |

Engagement consequence:

- **Manage closely:** the manager and project owner approve gates and judge the demo; the
  administrator controls whether the stack runs and whether data is fresh.
- **Keep satisfied:** the finance controller can invalidate a cost claim even though they do
  not use the UI; the ERP owner controls the external volume data behind M1/M4.
- **Keep informed:** specialists bear the workload and the false-positive cost; their trust
  decides adoption. The data analyst needs clean export fields, not screens.
- **Monitor:** fictional contractors and providers are represented by seed records and
  adapters; they have no say in the design.

## 3. Stakeholder table

| Stakeholder | Primary need | Main concern | What the system gives them | What it explicitly does not give |
|---|---|---|---|---|
| **Acquisition specialist** (8–10, `Z`) | Fast, trustworthy leads; less manual watching; clear ownership of work | False positives costing time (Teczka cites ~6 h/case, `Z`); unclear data freshness; being blamed for a bad rule | Region-scoped dashboard, map, alerts, case queue, contractor shortlist, contact log, evidence upload, checklist, in-app notifications | Approval authority; threshold changes; legal advice; automatic outreach; a guarantee that a lead is real |
| **Acquisition manager / Procurement Director** (1) | Workload oversight; defensible approvals; compliance accountability; go-live decision | Approving on incomplete evidence; losing audit trace; owning a decision the system nudged | Review queue, case detail, priority components, checklist block reasons, approve/reject with reason, region-scoped audit, export | Power to change settings; power to bypass core evidence; power to approve their own case; AI that decides for them |
| **Administrator** | Stable operation; correct regions, thresholds, integrations and users | Stale feeds, quota exhaustion, mis-scoped users, unreconstructable incidents | Region/point admin, versioned thresholds, priority weights, integration health, audit (all regions), replay reset, user list | Procurement approval unless also Manager; severity override unless also Specialist/Manager; a way to edit audit history |
| **Auditor function** (not a Phase 1 role) | Reconstruct who decided what, when, on which evidence | Incomplete or editable records; confusing AI text with a human decision | Append-only audit, before/after rows, export with override history and derived `lead_time_hours` (via manager/admin) | A separate read-only `AUDITOR` login; a guarantee that the account reading audit cannot also mutate |
| **Project owner / lecturer** | Academic rigour, an honest evaluation, a working demo | Overclaiming, invented numbers, scope drift, a demo that only works with AI | Reproducible replay, explicit assumptions, Phase 1/Phase 2 separation, traceability to AC-21 | A causal proof that the platform raises purchase volume; real market data |
| **Finance controller** (Teczka C3, M2 owner) | A defensible `PLN/m³` unit-cost comparison | Labour and AI costs hidden; volume and cost measured on different bases | Exportable case data with optional `acquired_volume_m3` and `effort_hours` (via manager/admin); zero paid-API cost | ERP integration; invoice reconciliation; an automatic M2 calculation |
| **Data analyst** (M1/M4 support) | Clean, consistent case outcomes and volumes | Hand-keyed data; changing field meanings; missing baseline | CSV/JSON export with terminal statuses, closure metrics and override history (via manager/admin) | Historical baselines (none exist, all Teczka metrics are `Z`); real ERP rows |
| **Fictional contractors** | Clear, lawful, respectful outreach | Being contacted automatically; being misrepresented as “available” | A representation in the CRM and a manual contact log | A supplier portal; automatic messages; any claim that they confirmed supply |
| **External warning providers** | Correct attribution and rate-limit compliance | Being relabelled, over-polled, or treated as complete coverage | Named provenance, coverage labels, caching and bounded schedules | A claim that their feed covers every region; paid-tier usage |

## 4. Personas

### Persona A — “Regional specialist”

**Context.** One of 8–10 Supply Chain specialists (`Z`). In the local demo set, each
specialist account is scoped to a single region (D-47); the default operator can hold broader
roles.

**Goal.** Start the day knowing which alerts and cases deserve attention, investigate one
opportunity without re-reading the same sources, and hand the manager a complete file.

**What they see.** The region tab bar, dashboard counts and freshness, the 72-hour map, the
alerts list, the case queue, contractor shortlist and case detail. They can assign a case to
themselves if they have region access, log a call or email, upload evidence, submit the
checklist and record a severity override with a reason.

**What frustrates them.** A threshold alert is not a confirmed opportunity; a contractor’s
reply is an unverified claim; an `UNKNOWN` warning coverage is not an all-clear. The system
makes them confront those distinctions instead of hiding them.

**Success signal.** Fewer hours spent watching sources, and a case file the manager can
approve without chasing missing core evidence.

### Persona B — “Acquisition manager”

**Context.** The single Procurement Director in the Teczka org chart (A4/A6); the only role
allowed to approve, reject and close. Region-scoped, and never the owner of the case they
approve.

**Goal.** Keep throughput and compliance while retaining a defensible record of every
decision.

**What they see.** Cases awaiting approval, priority components and confidence, the
checklist’s computed decision, missing core codes, separate advisory warnings, evidence
metadata, and the audit trail for their regions. They can approve, reject, return for
evidence, close with outcome, record volume/effort, and export case history.

**What frustrates them.** A `PASSED` review with advisory gaps still needs judgement; a
cancelled warning does not erase the case; a quick-open overlay case has no priority boost.
The system forces the human decision rather than laundering it.

**Success signal.** No approval is possible on missing core evidence, and every approval can
be reconstructed later.

### Persona C — “Platform administrator”

**Context.** Operates the stack: regions and points, threshold versions, priority weights,
schedules, integration health, users and audit. In the demo, the global admin may hold
`["*"]` and, in the dev default, also `manager` (D-24/D-47).

**Goal.** Keep ingestion fresh, scopes correct and incidents explainable without changing
code.

**What they see.** Admin pages for regions, thresholds, integrations, users and audit, plus
replay reset. They see all regions only when the scope is `*`; otherwise they are scoped like
anyone else.

**What frustrates them.** An admin alone cannot approve procurement or record a severity
override; audit is append-only; replay reset is destructive but confined to the REPLAY
namespace. The role is powerful over configuration, deliberately weak over decisions.

**Success signal.** A failed feed shows `STALE`/`FAILED` with provenance, and no one can
mistake it for “no hazard”.

### Persona D — “Auditor” (function, not a Phase 1 role)

**Context.** The academic and compliance need to reconstruct decisions. Phase 1 has **no**
`AUDITOR` role in the enum or RBAC matrix; the function is performed through manager
(region-scoped audit) or admin (all-region audit) credentials.

**Goal.** Answer “who approved this, when, on which evidence, and what changed?” without
altering the record.

**What they see.** Append-only audit rows with actor, action, entity, before/after, request
id and mode; export with severity-override history and derived `lead_time_hours`.

**What frustrates them.** The same account that reads audit can also mutate cases unless it
is deliberately restricted; there is no separate read-only login, and specialist audit access
is limited to cases they own (D-52).

**Success signal.** A reviewer can reconstruct a case end to end from audit and export alone.
The missing read-only role is a limitation, not a feature (**PA-04**).

## 5. What the system explicitly does not do

These boundaries belong in the stakeholder analysis because they are what stops the platform
from becoming something it is not:

- **No legal advice.** CITES/conservation and regulatory fields are informational, dated,
  sourced and marked “verify”. Applicability can be `UNKNOWN`; the platform does not decide
  legality.
- **No automatic compliance.** The checklist computes `PASSED`/`PENDING`, but a human manager
  makes the approval decision. Core evidence blocks; advisory evidence warns. AI cannot
  override, waive or approve (C-02, C-05).
- **No outreach.** There is no email, SMS, call or supplier portal. Communications are logged
  manually. Phase 2 drafts, when enabled, are advisory text a human edits and copies.
- **No purchase.** No purchase order, payment, shipping or live ERP write. The case closes
  with an outcome; finance remains external.
- **No availability confirmation.** A contractor claim is unverified; regional species
  presence is not commercial availability (BR-02, BR-05).
- **No all-clear from missing data.** `UNKNOWN`, `STALE`, `PARTIAL` and `NO DATA` are
  explicit; gaps in warning coverage are labelled per region (C-09, BR-08).
- **No automatic case from an overlay event.** GDACS is context; only an explicit human
  quick-open creates a case (D-56).
- **No AI decision in Phase 1.** Phase 1 is AI-free; Phase 2 is advisory and gated at G2.

## 6. Fictional data, no real personal data, and why it matters

The demo handles **no real personal data**. Contractors, contact names, replies, demands and
documents are invented; species and regulatory references are real only at broad public
resolution. The governing invariants are:

| Invariant | What it requires here |
|---|---|
| **C-07** synthetic personal data only | Contractors, contacts, demands, documents and communications are fictional; any future AI receives minimised, sanitised text |
| **C-16** no invented operational data | Weather, warnings, availability and compliance status are never fabricated; replay is labelled `SYNTHETIC`; gaps stay `UNKNOWN` |
| **C-15** data minimisation | Broad species distribution only; no exact sensitive specimen coordinates |
| **C-10** secrets never leave the server | Demo passwords are environment-only; no key or hash is committed or rendered |

> **Identifier note.** The T1-21 brief cites “C-10/C-11” for the fictional-data constraint.
> In `docs/specs/00-constitution.md`, C-10 is *secrets never leave the server* and C-11 is
> *the deterministic core survives AI failure*. The fictional-data and no-real-PII rules are
> **C-07** and **C-16** (with C-15 for minimisation). This pack uses the constitution’s
> numbering and records the mismatch as a brief/spec gap in [`README.md`](README.md) §6.

Why this matters for the evaluation:

1. **Ethics and privacy.** No real supplier is named, contacted or judged. The demo cannot
   harm a real business relationship.
2. **Validity.** Fictional demand and contractor behaviour make the scenario reproducible,
   but they also limit external validity: results show that the process works, not that the
   market behaves that way.
3. **Honesty about metrics.** Teczka M1–M5 all have status `Z` (no baseline). The platform
   exports fields that *could* feed those metrics; it does not produce a measured volume or
   cost benefit. The academic report must keep measured values, simulated values and
   assumptions visibly separate.
4. **Safety.** Real species and regulatory references are broad and dated on purpose. The
   system must not become a tool for locating or targeting sensitive specimens.

## 7. Implications for the evaluation

| Question | Who owns the answer | What this pack provides | What it does not provide |
|---|---|---|---|
| Did volume grow (M1)? | Procurement Director, with ERP data | The case and closure fields that can be exported | A measured volume change |
| Did unit cost hold (M2)? | Finance controller | Zero paid-API cost and effort fields | `PLN/m³` reconciliation |
| Did effort fall (M3)? | Supply Chain manager | The process steps where time is spent; `effort_hours` field | A timed baseline |
| Did conversion hold (M4)? | Supply Chain manager | Terminal statuses usable as conversion buckets | Historical conversion data |
| Did lead time improve (M5)? | Supply Chain manager | The `TRIGGER`→case timestamp chain and `lead_time_hours` | A pre-project baseline |
| Is the process usable and trusted? | Project owner, specialists | Role needs, concerns, HITL points | Survey or interview evidence |

The evaluation design in `docs/specs/11` §5 uses a small sample and one operator, with the
learning effect disclosed. This pack supports that design by making the stakeholder
perspective explicit; it does not substitute for the measurements themselves.

## 8. Assumptions and gaps

| ID | Assumption / gap |
|---|---|
| **PA-02** | Headcount, lead volume and false-positive cost are Teczka statements (`Z`), not measurements. |
| **PA-03** | Power/interest placements are analyst judgement for a fictional organisation, not survey results. |
| **PA-04** | “Auditor” is a function served by manager/admin; Phase 1 has no read-only `AUDITOR` role. |
| **PA-06** | Official warning coverage is uneven; `UNKNOWN` is a real state, not a temporary bug. |
| **PA-07** | Phase 2 personas and AI-specific concerns are out of scope until G2. |
| **PA-08** | The demo operator may hold multiple roles (`admin,manager` by default), so segregation of duties is enforced per case, not per account. |
