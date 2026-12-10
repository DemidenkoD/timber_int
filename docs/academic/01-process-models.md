# 01 — Process Models: AS-IS and TO-BE (Phase 1)

**Status:** draft for T1-21 review · **Date:** 2026-12-07 · **Scope:** Phase 1 only
**Organisation:** fictional luxury-timber acquisition department (demo scenario, not a real company)

> **Framing.** This is a student deliverable for ASAI-EVAL05. It describes a fictional
> organisation built for the course demo. People, contractors, demands, documents and
> communications are invented (C-07). Species and regulatory references are real only at
> broad, public resolution and are marked “verify”. Nothing here is legal, commercial or
> procurement advice.

## 1. Purpose and scope

This document answers three questions for the academic report:

1. How does the fictional acquisition department work **today** (AS-IS), and where does it lose time, provenance and control?
2. How does the **shipped Phase 1 platform** change that process (TO-BE), and which steps remain human?
3. Where exactly does a human stay in the loop, and who is accountable under the implemented role model?

The models are BPMN-style, not executable BPMN 2.0 XML. They use Mermaid flowcharts, a
lane-based swimlane diagram, a state-transition mapping and a RACI table. Phase 2 advisory
panels (briefing, drafting) are **not** evaluated here; Phase 2 starts only after Gate G2.

## 2. Method and evidence base

- The AS-IS sequence is reconstructed from Teczka A5 (`docs/teczka/zjazd-01-kontekst-i-sukces.md`)
  and `docs/specs/02-stakeholders-and-processes.md` §4. No observation, interview or
  time-and-motion study was performed for this pack (**PA-01**).
- The TO-BE sequence follows the shipped case lifecycle in `docs/specs/03` §5–§6, the
  Phase 1 requirements P1-10/P1-13, the checklist split in D-49, region scope in D-53 and
  the overlay quick-open rule in D-56.
- Where this document and a spec disagree, the spec wins. Known gaps are listed in
  [`README.md`](README.md) §6 rather than smoothed over.

## 3. AS-IS process (manual, before the platform)

### 3.1 Actors, systems and information flows

| Element | Description |
|---|---|
| **Primary actor** | Acquisition specialist, Supply Chain — 8–10 people in the Teczka description (A6, status `Z`, **PA-02**) |
| **Decision maker** | Procurement Director — 1 person (A4/A6); approves site delegation and carries compliance accountability |
| **External actors** | Local authority and local contractor (fictional in the demo); finance controller and data analyst consume results later |
| **Systems** | Public weather sites and news, national warning pages, species-occurrence maps and documents, regulation portals, email and phone, spreadsheets, an ERP that records purchases outside the case file |
| **Inputs** | Forecasts and observed events; warning reports; species presence knowledge; regulation text; the demand plan; informal contractor knowledge |
| **Outputs** | A shortlist of leads in someone’s head or inbox; phone/email records; a delegation decision; a purchase recorded in ERP; a spreadsheet or email archive |

### 3.2 AS-IS flowchart

```mermaid
flowchart TD
  A["Specialist scans public weather sites, news and warning pages for five regions"] --> B{"Event looks severe and inside a sourcing region?"}
  B -->|"no — dropped, not recorded"| A
  B -->|"yes"| C["Check species-occurrence maps and regulation references manually"]
  C --> D{"Species plausibly present and commercially relevant?"}
  D -->|"no — dropped, not recorded"| A
  D -->|"yes"| E["Contact local authority or contractor by phone or email"]
  E --> F["Contractor replies with an informal availability claim"]
  F --> G{"Claim worth a site visit?"}
  G -->|"no"| H["Close informally; no structured case record"]
  G -->|"yes"| I["Procurement Director delegates a specialist on site"]
  I --> J["Collect ownership, permit, origin and species documents informally"]
  J --> K{"Documents complete enough?"}
  K -->|"no — chase by email, often still incomplete"| J
  K -->|"yes"| L["Manager decides; purchase handled in ERP outside the case record"]
  L --> M["Spreadsheet or email archive"]
  H --> M
```

The two early decisions are the ones that matter most. A discarded event leaves no trace,
so the department cannot later prove that it looked, nor measure how many leads it missed.
The same is true of a dropped contractor claim.

### 3.3 Pain points

| Pain | How it shows in the AS-IS flow | Consequence | Evidence status |
|---|---|---|---|
| Inconsistent monitoring | Each specialist watches different sites on their own schedule | Coverage depends on who is at work and what they happened to read | Teczka A5/B2, `Z` |
| No de-duplication | The same storm is re-investigated by several people | Repeated research, conflicting notes | Teczka A5/B2, `Z` |
| Provenance is lost | The source URL, fetch time and forecast version are not stored | A later reviewer cannot reconstruct why a lead existed | `BR-01`, `C-08` rationale; AS-IS observation absent |
| Repeated research | Species maps and regulation texts are re-read for each event | Slow triage; knowledge stays individual | Teczka A5, `Z` |
| Weak audit | Decisions live in email and spreadsheets | Hard to reconstruct approval or evidence | Teczka B2, specs/02 §4 |
| Compliance evidence incomplete | Documents are collected informally and chased by email | Approval may rest on missing or expired papers | Teczka B2; `BR-06` rationale |
| No comparable measurement | Timings and outcomes are not recorded consistently | M1–M5 have no baseline (all `Z`) | Teczka C3 |
| False-positive cost | A lead that fails verification consumes specialist time | Teczka cites ~6 h per false positive, status `Z` | Teczka B2.1, **PA-02** |

The Teczka volume figure of **8–10 worthwhile leads per month** is a business assumption, not
a measurement produced by this project (**PA-02**). It is used only to frame the workload.

## 4. TO-BE Phase 1 process (deterministic platform)

### 4.1 Design rules that shape the process

1. **Deterministic first.** Ingestion, threshold evaluation, correlation, priority and
   shortlist are rule-based; Phase 1 makes zero LLM calls (C-01).
2. **Fact types never merge.** An internal threshold alert, an official warning, an observed
   event, a contractor claim and a verified compliance decision are different objects with
   different labels (BR-01).
3. **Unknown is explicit.** `UNKNOWN`, `STALE`, `PARTIAL` and `NO DATA` are visible; absence
   of data is never rendered as an all-clear (C-09, BR-08).
4. **Humans stay accountable.** Contact, evidence judgement, approval and closure are human
   actions; the platform records and constrains them but does not perform them.
5. **No autonomous outreach.** There is no email, SMS, call or purchase path (C-14).

### 4.2 End-to-end flowchart

```mermaid
flowchart TD
  subgraph SRC["External sources"]
    W["Open-Meteo forecast<br/>current + hourly 72 h"]
    OW["OWM map / current overlay<br/>10-minute refresh · tile cache"]
    OFF["Official warning adapters<br/>INMET · SMN · CMA/WMO · NDMA · MET Malaysia · GDACS overlay"]
  end

  W --> ING["Scheduled ingestion + normalisation<br/>source · source id · fetched-at · valid-from/to · run"]
  OW --> ING
  OFF --> ING
  ING --> RULES["Versioned per-region threshold rules"]
  RULES --> IA["Internal alert<br/>not an official warning"]
  ING --> OFFW["Official warning or overlay event<br/>kept visually and semantically separate"]

  OFFW --> OVG{"Overlay provider?"}
  OVG -->|"yes — GDACS context only"| MAN["No automatic case. A human may quick-open a manual investigation with a recorded reason"]
  OVG -->|"no — national warning"| COR
  IA --> COR{"Same region: ACTIVE demand matches the species,<br/>broad supply context present, no duplicate case key?"}
  COR -->|"no ACTIVE demand → no automatic case"| MAN
  COR -->|"yes — all correlation guards hold"| CASE["Preliminary case · DETECTED"]

  CASE --> PRIO["Deterministic priority + confidence<br/>severity · urgency · demand · freshness"]
  PRIO --> SHORT["Read-only shortlist<br/>APPROVED + region + capability + qualification"]
  SHORT --> ASSIGN["Assign a specialist with region access"]
  ASSIGN --> CONTACT["Manual contact logged<br/>no automatic outreach"]
  CONTACT --> AVAIL{"Contractor-reported availability claim recorded?"}
  AVAIL -->|"no lawful supply"| UNAVAIL["UNAVAILABLE"]
  AVAIL -->|"claim recorded as unverified"| EVID["Evidence upload + compliance checklist v1"]

  EVID --> CORE{"All 3 core items present and VALID?"}
  CORE -->|"no → block approval"| RETURN["RETURNED_FOR_EVIDENCE<br/>missing core codes named; advisory warnings listed separately"]
  RETURN --> EVID
  CORE -->|"yes — latest v1 review group all PASSED"| REVIEW["Manager compliance review"]

  REVIEW --> SEG{"Manager is not the case owner?"}
  SEG -->|"no → cannot approve; another manager must decide"| REVIEW
  SEG -->|"yes"| DEC{"Approve?"}
  DEC -->|"reject"| REJ["REJECTED"]
  DEC -->|"approve"| APPR["APPROVED"]
  APPR --> CLOSE["CLOSED: outcome + optional acquired_volume_m3 / effort_hours"]
  UNAVAIL --> CLOSE
  REJ --> CLOSE
  CLOSE --> EXPORT["Append-only audit + CSV/JSON evaluation export"]
```

### 4.3 BPMN-style swimlane

The lanes below match the implemented role model. The diagram is a flowchart with lanes; it
is not BPMN 2.0 interchange XML.

```mermaid
flowchart LR
  subgraph EXT["External providers"]
    E1["Forecast, official warnings and overlay events"]
  end

  subgraph PLT["Platform — deterministic"]
    P1["Ingest, normalise, label coverage and freshness"]
    P2{"Event type?"}
    P2X["Context only: no automatic trigger, no priority input"]
    P2N["Official warning ingested and labelled<br/>kept separate from internal alerts"]
    P3["Evaluate versioned thresholds → internal alert"]
    P4{"Relevant alert or national warning in region?"}
    P5{"ACTIVE demand matches species<br/>and no duplicate case key?"}
    P6["Create or update case · DETECTED"]
    P7["Score priority · build explainable shortlist"]
    P8["Checklist decision computed at submission"]
    P4X["No case this tick"]
    P5X["No case; manual investigation requires a reason"]
  end

  subgraph SPC["Specialist — region-scoped"]
    S1["Triage alert or warning"]
    S2["Assign self and review case"]
    S3["Log manual contact and record unverified claim"]
    S4["Upload evidence"]
    S5["Submit compliance review"]
  end

  subgraph MGR["Manager — region-scoped, not the owner"]
    M1["Review checklist and evidence"]
    M2{"Core items all VALID<br/>and latest v1 group PASSED?"}
    M3["Approve or reject with reason"]
    M4["Close with outcome and evaluation inputs"]
  end

  subgraph AUD["Auditor function — read-only expectation"]
    A1["Read audit trail and export"]
  end

  E1 --> P1 --> P2
  P2 -->|"overlay (GDACS) → context only"| P2X
  P2 -->|"official national warning"| P2N
  P2 -->|"forecast / observed"| P3
  P2N --> P4
  P3 --> P4
  P4 -->|"no alert this tick"| P4X
  P4 -->|"yes"| P5
  P5 -->|"no ACTIVE demand → no automatic case"| P5X
  P5 -->|"yes"| P6 --> P7 --> S1 --> S2 --> S3 --> S4 --> S5 --> P8 --> M1
  M1 --> M2
  M2 -->|"no → block approval"| M1
  M2 -->|"yes"| M3
  M3 -->|"approved or rejected"| M4
  M4 --> A1
  P8 -.->|"advisory items non-VALID: warn only"| M3
  P2X -.->|"human quick-open only (D-56)"| P5X
```

### 4.4 State machine mapping

The platform implements the lifecycle in `docs/specs/03` §5–§6. Illegal transitions return
`409 Conflict`, and every transition writes an audit row with before/after state, actor and
request ID.

| From → to | Allowed role | Guard that must hold |
|---|---|---|
| `DETECTED` → `UNDER_REVIEW` | Specialist, Manager | `owner_id` set; owner has region access |
| `DETECTED` → `DISMISSED` | Specialist, Manager | `closure_reason` |
| `DETECTED` → `EXPIRED` | System | Configured TTL elapsed; no owner action (default 14 days is a proposed default, PD-05) |
| `UNDER_REVIEW` → `CONTRACTOR_CONTACTED` | Specialist, Manager | ≥1 logged communication; contractor eligible or exclusion reason recorded |
| `UNDER_REVIEW` → `UNAVAILABLE` | Specialist, Manager | `closure_reason` |
| `UNDER_REVIEW` → `DISMISSED` | Manager | `closure_reason` |
| `CONTRACTOR_CONTACTED` → `AVAILABILITY_REPORTED` | Specialist, Manager | Availability claim, quantity/unit if known, source communication, `claimed` flag |
| `CONTRACTOR_CONTACTED` → `UNAVAILABLE` | Specialist, Manager | `closure_reason` |
| `AVAILABILITY_REPORTED` → `COMPLIANCE_REVIEW` | Specialist, Manager | Checklist submitted; a document or explicit `UNKNOWN` for each mandatory item |
| `AVAILABILITY_REPORTED` → `RETURNED_FOR_EVIDENCE` | Manager | Missing-item list |
| `COMPLIANCE_REVIEW` → `APPROVED` | Manager | All 3 core items `VALID`; latest v1 review group all `PASSED`; manager ≠ owner; decision note |
| `COMPLIANCE_REVIEW` → `REJECTED` | Manager | `closure_reason`; decision note |
| `COMPLIANCE_REVIEW` → `RETURNED_FOR_EVIDENCE` | Manager | Missing-item list |
| `RETURNED_FOR_EVIDENCE` → `COMPLIANCE_REVIEW` | Specialist, Manager | Returned items addressed or resubmitted |
| `APPROVED` → `CLOSED` | Manager | `closure_reason`; outcome recorded |
| `UNAVAILABLE` → `CLOSED` | Manager | `closure_reason` |
| `REJECTED` → `CLOSED` | Manager | `closure_reason` |

Two further rules sit beside the matrix:

- A Specialist or Manager with region access may set, update or clear a **human severity
  override** on an open case, with a non-empty reason. The provider’s raw severity stays
  immutable and the override never feeds `priority_score` (D-39, ADR-0013).
- Warning status (`ACTIVE`, `UPDATED`, `CANCELLED`, `EXPIRED`) is independent of case
  status. A cancelled warning updates context but never deletes the case or its history
  (BR-07).

### 4.5 The compliance gate in detail

Checklist `v1` (D-49) separates **3 core** from **4 advisory** items:

| Class | Items | Effect on approval |
|---|---|---|
| **Core** | `OWNERSHIP`, `ORIGIN_TRACEABILITY`, `SPECIES_IDENTIFICATION` | Any missing, expired, conflicting or `UNKNOWN` core item blocks approval |
| **Advisory** | `HARVEST_PERMIT`, `TRADE_PERMISSION`, `SITE_ACCESS`, `CONTRACTOR_QUALIFICATION` | A non-`VALID` value warns and is shown separately; it does not block |

Each item carries a state (`VALID`, `MISSING`, `EXPIRED`, `CONFLICTING`, `UNKNOWN`), a
document reference and a reviewer note. The system computes the review decision at
submission: `PASSED` only when every core item is present and `VALID`. Approval requires the
latest `v1` review to be `PASSED`; if several reviews share the latest timestamp, **all** of
them must pass (fail-closed, D-59). The block reason names the non-`VALID` core codes and
lists advisory warnings separately. This is the concrete meaning of “compliance is a hard
gate” (C-05, BR-06).

### 4.6 Close, audit and evaluation export

On `CLOSED`, the manager records a closure reason and may record `acquired_volume_m3` and
`effort_hours` once; corrections are an audited adjustment, not an edit. The platform derives
`lead_time_hours` from `closed_at` minus the earliest `TRIGGER` alert’s `fetched_at`, and
exports case history in CSV/JSON. Terminal statuses also provide the conversion buckets used
by Teczka M4. Live ERP volume and the `PLN/m³` unit-cost metric remain external (D-40), so
this process model shows where the data is produced, not that the financial result has been
measured.

## 5. Human-in-the-loop: overlay quick-open (D-56)

GDACS is a **global disaster overlay**, not a national meteorological warning. It is context
only: it is excluded from automatic correlation triggers and from priority inputs, so an
earthquake or tsunami can never open a timber case by itself. A human may nevertheless act on
it explicitly. The flow reuses the existing manual-case endpoint; there is no second creation
path.

```mermaid
flowchart TD
  O["GDACS overlay event appears on the map or alert list<br/>point or area, labelled global disaster overlay"] --> Q{"Provider is an overlay?"}
  Q -->|"no — national warning"| N["Normal deterministic path:<br/>may act as TRIGGER"]
  Q -->|"yes — context only"| C["Excluded from automatic correlation and priority<br/>the system opens no case"]
  C --> H{"Human decides the event is relevant?"}
  H -->|"no"| Z["No action; the event remains context"]
  H -->|"yes — explicit 'Open case' action"| R{"Event already assigned to a region?"}
  R -->|"yes"| RG["Case region fixed to the assignment<br/>the human cannot relabel the event"]
  R -->|"no"| RS["Human chooses one permitted region<br/>no default, no inference from the active tab"]
  RG --> RE["Human writes a mandatory reason<br/>at least 10 non-blank characters"]
  RS --> RE
  RE --> AU{"Server checks role, LIVE mode and region scope"}
  AU -->|"no"| DENY["403 or 422; no case created"]
  AU -->|"yes"| MK["Manual case created<br/>alert linked as OFFICIAL_CONTEXT"]
  MK --> AUD["Audit: actor, region, reason, alert_relationships<br/>no priority, eligibility, compliance or owner is set"]
  AUD --> QD["Case enters DETECTED queue<br/>lead_time_hours stays null"]
```

| Step | Human action | System guard | Audit evidence |
|---|---|---|---|
| 1 | Notices an overlay event | Rendered as context, never as a regional all-clear | Event provenance stored on the warning |
| 2 | Clicks “Open case” | Available in LIVE only; role and region scope enforced server-side | — |
| 3 | Chooses a region if unassigned | Assigned event is read-only; unassigned event must be attached to a permitted region | Region choice in the case summary |
| 4 | Writes a reason | Server rejects blank or shorter than 10 characters | Reason stored verbatim |
| 5 | Submits | Relationship is derived server-side as `OFFICIAL_CONTEXT`, never client-supplied | `case.created` includes `alert_relationships` |

The action deliberately sets **no** priority, eligibility, compliance decision or owner. A
quick-open case scores the same as a manual case without the link, and its `lead_time_hours`
is `NULL` because there is no national trigger. This keeps “context” from quietly becoming
“evidence” or “priority”.

## 6. RACI for the implemented roles

Phase 1 implements three roles: `ADMIN`, `MANAGER` and `SPECIALIST`. “Auditor” is a
**function**, not a fourth role: the audit view and export are reached through manager or
admin credentials. See the gap note in [`README.md`](README.md) §6.

| Activity | Admin | Manager | Specialist | Auditor function |
|---|---|---|---|---|
| Configure regions, points, thresholds, priority weights | **R/A** | I | C | I |
| Operate ingestion schedule and integration health | **R/A** | I | I | I |
| Triage internal alert or official warning | I | I | **R** | — |
| Maintain species, contractor and demand records | **A** | R | R | I |
| Open a manual case, including overlay quick-open | R | **A** | R | I |
| Assign a case to a specialist with region access | A | **R** | R | I |
| Investigate, log contact, upload evidence | I | A | **R** | C |
| Record, update or clear the severity override (D-39) | — unless also Specialist/Manager | **A** | **R** | I |
| Submit a compliance review | — | A | **R** | C |
| Approve, reject or close procurement | — unless also Manager | **R/A** | C | I |
| Read the audit trail | **R** (all regions) | **R** (own regions) | C (own cases) | **R** via manager/admin |
| Export case history and evaluation fields | **A** | **R** | — | C |
| Reset a replay scenario | **R/A** | — | — | — |
| Enable AI or edit the model pool (Phase 2 only) | **R/A** | I | I | I |

R = responsible, A = accountable, C = consulted, I = informed. “Auditor function” is not a
separate login; it is the read-only expectation applied to the manager/admin accounts that
hold audit access.

**Region-scope rule (D-53).** `users.region_ids` stores LIVE ids, but authorization expands
them to region codes and accepts every region carrying those codes in both LIVE and REPLAY.
`*` is unrestricted and only the global admin may hold it; an empty scope stays empty; unknown
or malformed ids grant nothing. Every `R`/`A` above for a manager or specialist is therefore
**region-scoped**, and the server enforces the same scope as the UI. A manager cannot approve
a case they own, and an admin alone cannot approve procurement or record a severity override.

The RACI in `docs/specs/02` §7 also carries an “AI” column. It is omitted here on purpose:
Phase 1 is AI-free (C-01) and Phase 2’s advisory steps are gated at G2.

## 7. What actually changes — and what does not

**Automated deterministically (Teczka A5 steps 1–2):** scheduled ingestion, threshold
evaluation, correlation with active demand, priority scoring, shortlist construction,
checklist decision computation, notifications and audit capture.

**Remains human (Teczka A5 steps 3–4):** contacting authorities and contractors, judging
whether a claim is credible, collecting and assessing evidence, deciding compliance, approving
or rejecting, delegating a site visit, and purchasing. The platform can block an approval; it
cannot approve, contact or buy.

**New organisational artefacts:** a single case record per opportunity, explicit `UNKNOWN`
states, a visible source and freshness chain, an append-only audit, and a replayable demo.
These are process changes before they are AI changes, which is why the academic evaluation
separates digitisation from the Phase 2 advisory layer.

The expected benefit — less monitoring effort, earlier identification — is a **hypothesis**
from Teczka A2/B1, not a result of this pack. No measured time saving is claimed here.

## 8. Assumptions and limitations

| ID | Assumption / limitation |
|---|---|
| **PA-01** | The AS-IS sequence is a documentary reconstruction from Teczka A5 and specs/02; it was not observed or timed. |
| **PA-02** | The 8–10 specialists, 1 director, 8–10 leads/month and ~6 h per false positive are Teczka statements with status `Z`, not measurements. |
| **PA-03** | The demo organisation’s demand mix, contractor behaviour and regional workload are fictional seed data (5 regions, 30 points, 30 species, 15 contractors, 11 demands). |
| **PA-04** | Physical steps — authority contact, site delegation, transport, purchase, ERP entry — are outside the platform and remain human/external. |
| **PA-05** | The 14-day `DETECTED` TTL is a proposed default (PD-05), not a locked operational policy. |
| **PA-06** | Warning coverage is uneven: some countries have no reliable free CAP feed and render `UNKNOWN`; replay fixtures are labelled `SYNTHETIC`. |
| **PA-07** | Phase 2 advisory steps are not evaluated; they may insert optional briefings or drafts but never a mandatory step. |
