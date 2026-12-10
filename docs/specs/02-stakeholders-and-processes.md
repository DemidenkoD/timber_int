# 02 — Stakeholders, Roles and Processes

**Status:** approved at G1 (2026-12-06) · **Version:** 0.1 · **Date:** 2026-12-06

> **v0.2 amendment (2026-12-07):** US-07 speaks of orders (the ledger), and the global read-only reporting surface adds a portfolio-review journey per role. Stakeholders, roles and the process model are unchanged.

## 1. Stakeholders

| Stakeholder | Interest | Influence | Engagement |
|---|---|---|---|
| Acquisition specialist (*Pracownicy Supply Chain*, 8–10 users, Teczka A6) | Fast, trustworthy leads (~8–10/month); less manual monitoring; bears false-positive verification cost (~6h/case, Teczka B2.1) | High (daily user) | Requirements, usability tests, demo operator |
| Acquisition manager (*Dyrektor ds. zaopatrzenia*, 1 decision maker, Teczka A4/A6) | Workload oversight, deployment/go-live decision, dispatching specialists on-site (A5 step 4), approvals, compliance accountability | High (decision maker) | Approval workflow, reports, acceptance |
| Administrator | Region/catalogue/threshold/integration settings; health and quotas | Medium | Admin screens, seed data, AI config |
| Compliance reviewer (manager acting) | Evidence completeness, legal constraints, audit | High (gate) | Checklist design, negative tests |
| External metric owners (*Kontroler finansowy*, *Analityk danych*, Teczka C3) | M1 volume (+20%) and M2 unit cost (`PLN/m³`) measurement from external ERP/financial records (`D-40`) | Low (reporting) | External evaluation & academic report |
| Contractors (fictional) | Clear, lawful, respectful outreach | Low (external) | Represented by seed records and replies |
| Project owner / lecturer | Academic rigour, working demo, honest evaluation | High | Gates G1–G3, presentation |
| Development agents | Clear scope, stable IDs, disjoint work | Medium | Specs, tasks, concurrency protocol |

## 2. Roles and permissions (summary)

The full RBAC matrix is in `06-non-functional-and-security.md`.

| Role | Responsibilities | Cannot |
|---|---|---|
| **Administrator** | Users, regions, catalogue, thresholds, integrations, AI settings, health, audit | Approve sourcing cases (unless also assigned manager authority); change audit history |
| **Acquisition specialist** | Monitor alerts, manage contractors/demands, investigate cases, log contact, upload evidence, request approval | Approve/reject procurement; change thresholds; enable AI |
| **Acquisition manager** | Review cases, approve/reject, oversee workload, compliance review in demo, reports | Change system settings; bypass mandatory evidence; edit audit |

No supplier portal. No extra organisational roles without a documented business reason.

## 3. User stories

### Phase 1

| ID | As a… | I want… | So that… | Requirements |
|---|---|---|---|---|
| US-01 | specialist | a dashboard of active alerts, cases, freshness and regional KPIs | I can triage the day quickly | P1-01, P1-14 |
| US-02 | specialist | a workspace map that opens on impactful alerts and open cases, with weather layers opt-in and an acquisition window | I see where to act, not just where it is raining | P1-03, D-66 |
| US-03 | specialist | automatic forecast ingestion and rule-based alerts classified by hazard and impact | I do not check multiple weather sites manually, and I can separate actionable alerts from context | P1-04, P1-06, D-61 |
| US-04 | specialist | official warnings clearly separated from internal alerts | I do not mistake a threshold breach for an official warning | P1-05, BR-01 |
| US-05 | specialist | a timber catalogue with broad distribution, a habitat/susceptibility profile and regulatory references | I can judge whether a species is relevant, likely affected and restricted | P1-07, D-67 |
| US-06 | specialist | a contractor directory with coverage, approvals, qualifications and derived performance | I can find a lawful, capable partner | P1-08, P1-12 |
| US-07 | specialist | an endless order ledger with target, received, potential and remaining volume per period | I can judge whether an event is commercially relevant and how much is still open | P1-09, D-62 |
| US-08 | specialist | automatic case creation from event + region + demand | I do not miss a relevant lead | P1-10 |
| US-09 | specialist | an explainable priority and shortlist | I can defend the ranking and see exclusions | P1-11, P1-12 |
| US-10 | specialist | a case workspace with notes, contact log, evidence and checklist | I can investigate and record provenance | P1-13 |
| US-11 | manager | a review queue with approval/rejection and reasons | I can enforce compliance and accountability | P1-13, BR-06 |
| US-12 | specialist | in-app notifications for changes and deadlines | I do not miss assigned work | P1-14 |
| US-13 | admin | settings for regions, thresholds, schedules and integrations | I can operate the system without code changes | P1-15 |
| US-14 | demo operator | a deterministic replay scenario with reset | I can present the same story reliably | P1-16 |
| US-15 | auditor/manager | an audit trail and export of case history | I can reconstruct decisions | P1-17, BR-09 |
| US-16 | manager | a read-only global portfolio view of order progress and case outcomes, scoped to my regions | I can compare regions and decide where to push | P1-01, D-60 |
| US-17 | admin | to create accounts, assign regions and grant the case-open permission | the right people can act without giving everyone full rights | P1-15, P1-17, D-65 |
| US-18 | specialist | multi-species cases with per-line volumes and an awarded contractor | one salvage event can cover several wood types I actually need | P1-10, P1-13, D-63 |

### Phase 2

| ID | As a… | I want… | So that… | Requirements |
|---|---|---|---|---|
| US-16 | specialist | a grounded regional briefing | I can understand the situation faster | P2-01 |
| US-17 | specialist | an explanation of the deterministic priority and suggested next steps | I can act without blindly trusting a score | P2-02 (deferred) |
| US-18 | specialist | a draft email/SMS/phone script in the contractor’s language | I can prepare outreach faster | P2-03 |
| US-19 | specialist | structured extraction from a pasted reply | I can update records with less typing | P2-04 (deferred) |
| US-20 | compliance reviewer | flagged missing/conflicting evidence | I can focus my review | P2-05 (deferred) |
| US-21 | admin | AI status, model pool, cooldowns and usage | I can operate within free-tier limits | P2-07 |
| US-22 | auditor | AI generation history with model, prompt version and disposition | I can distinguish AI advice from human decisions | P2-06 |

## 4. AS-IS process

```mermaid
flowchart LR
  A[Weather sites / news] --> B[Staff notice storm]
  B --> C[Check species references manually]
  C --> D[Check regulations manually]
  D --> E[Contact contractor by phone/email]
  E --> F[Collect documents informally]
  F --> G[Manager decision]
  G --> H[Spreadsheet / email record]
```

Pain points (Teczka A5/B2): inconsistent monitoring, no deduplication, unclear provenance, repeated research, weak audit, no comparable measurement, compliance evidence often incomplete, and ~6 hours wasted per false-positive lead.

## 5. TO-BE A process (Phase 1)

Automates Teczka A5 steps 1–2 deterministically (zero AI) while keeping steps 3–4 (contacting local authorities/contractors and delegating procurement specialists on-site) strictly human-led. High/very high severity detections escalate to human review, and Supply Chain staff can record an audited severity/category override (`D-39`) without altering immutable provider provenance.

```mermaid
flowchart LR
  W[Open-Meteo / warnings] --> I[Ingestion + normalization]
  I --> R[Rule engine]
  R --> AL[Internal alert]
  D[Active demand] --> C[Correlation]
  AL --> C
  C --> CS[Preliminary case]
  CS --> Q[Work queue]
  Q --> S[Deterministic shortlist]
  S --> CT[Manual contact log]
  CT --> EV[Evidence + checklist]
  EV --> CR[Compliance review]
  CR -->|missing| Q
  CR -->|complete| AP[Manager approve/reject]
  AP --> CL[Close + audit + export]
```

## 6. TO-BE B process (Phase 2)

Phase 2 inserts optional advisory steps, never mandatory ones:

- After case creation: **regional briefing** (P2-01) and **priority explanation** (P2-02, deferred).
- Before manual contact: **communication draft** (P2-03).
- After a reply: **structured extraction** (P2-04, deferred).
- During compliance: **evidence gap flags** (P2-05, deferred).

Every AI artifact is labelled, cached, validated and linked to a human disposition. AI-off removes the panels without changing the workflow.

## 7. RACI (MVP)

| Activity | Specialist | Manager | Admin | AI |
|---|---|---|---|---|
| Configure regions/thresholds | C | I | **R/A** | — |
| Ingest weather | I | I | A | — |
| Triage alert | **R** | I | — | — |
| Create/assign case | **R** | A | — | — |
| Shortlist contractor | **R** | A | — | — |
| Contact contractor | **R** | I | — | C (draft only) |
| Upload evidence | **R** | A | — | — |
| Compliance review | C | **R/A** | — | C (flags only) |
| Approve/reject | I | **R/A** | — | — |
| Audit/export | C | **R** | C | — |
| AI enable/disable | I | I | **R/A** | — |

R = responsible, A = accountable, C = consulted, I = informed.

## 8. Organisational analysis notes (academic)

- The deterministic platform changes the process before AI is introduced; this isolates the organisational effect of digitisation from the effect of AI.
- Human accountability is a design constraint, not a disclaimer: approval, compliance and outreach remain human actions.
- The main adoption risks are trust in rules, data freshness, workload redistribution and over-reliance on advisory AI.
- The evaluation must separate **measured** time savings from **perceived** usefulness and from assumptions.
