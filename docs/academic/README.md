# Academic Pack — Process Models and Stakeholder Analysis

**Status:** complete for T1-21/T1-22 · **Date:** 2026-12-07 · **Scope:** Phase 1
**Board:** `T1-21` and `T1-22` are DONE in `docs/plans/phase-1-tasks.md`; the
files below are committed with them.

This directory holds the academic process-model and stakeholder-analysis deliverables for
ASAI-EVAL05. It describes the **fictional** luxury-timber acquisition department and the
**shipped Phase 1** platform. Phase 2 is advisory and gated at G2, so it is not evaluated
here.

## 1. Index

| File | Contents | Primary use |
|---|---|---|
| [`01-process-models.md`](01-process-models.md) | AS-IS process, TO-BE Phase 1 process, BPMN-style swimlane, state-machine mapping, compliance gate, overlay quick-open HITL, RACI | AC-21 “process models” clause; D-25 |
| [`02-stakeholder-analysis.md`](02-stakeholder-analysis.md) | Power/interest map, stakeholder table, four personas, explicit non-capabilities, fictional-data constraint, evaluation implications | AC-21 “stakeholder analysis” clause; D-25 |
| [`03-financial-analysis.md`](03-financial-analysis.md) | Financial and cost analysis with `[M]`/`[P]`/`[A]` labels and its own `A-nn` assumption register | T1-22; AC-21 “financial/cost analysis” clause |
| `README.md` (this file) | Index, traceability, assumption register, scope boundaries, known gaps | Navigation and honesty checks |

### Section outline

**01 — Process Models**

1. Purpose and scope
2. Method and evidence base
3. AS-IS process — actors/systems, flowchart, pain points
4. TO-BE Phase 1 — design rules, end-to-end flowchart, BPMN-style swimlane, state-machine mapping, compliance gate, close/export
5. Human-in-the-loop — overlay quick-open (D-56)
6. RACI for the implemented roles and region scope (D-53)
7. What actually changes — and what does not
8. Assumptions and limitations

**02 — Stakeholder Analysis**

1. Purpose and method
2. Stakeholder map (power/interest)
3. Stakeholder table — needs, concerns, what the system gives and does not give
4. Personas — specialist, manager, administrator, auditor function
5. What the system explicitly does not do
6. Fictional data, no real personal data, and why it matters
7. Implications for evaluation
8. Assumptions and gaps

## 2. Traceability to AC-21, D-25 and D-38

AC-21 asks for four things. This table shows what this pack covers and what it deliberately
leaves to another deliverable.

| AC-21 / decision clause | Where it is addressed | Status |
|---|---|---|
| Aligns with the ASAI-EVAL05 Assurance Cards in `docs/teczka/` | 01 §2 and §8; 02 §1 and §6; source list below | Covered |
| Contains **process models** (BPMN or equivalent flow) that match the implemented system | 01 §3.2 (AS-IS), §4.2 (TO-BE), §4.3 (swimlane), §4.4 (state machine), §5 (HITL) | Covered |
| Contains a **stakeholder analysis pack** | 02 §2 (map), §3 (table), §4 (personas), §5 (non-capabilities) | Covered |
| Contains a **financial/cost analysis** with labelled assumptions | [`03-financial-analysis.md`](03-financial-analysis.md) (T1-22) | Covered by the companion pack |
| Exports Teczka C3 fields (`lead_time_hours`, conversion, optional `acquired_volume_m3`, `effort_hours`) with assumptions and simulated figures labelled | 01 §4.6 and 02 §7 describe where the fields are produced; the export itself is P1-17 / T1-17, and the cost figures are T1-22 | Referenced, not duplicated |
| **D-25** — process models, stakeholder pack and financial analysis | 01 and 02; T1-22 for finance, [`03-financial-analysis.md`](03-financial-analysis.md) | Covered across the two drafts |
| **D-38** — Teczka is the primary business/course source of truth; 5 live regions; Honduras/Ziricote/tonewood aligned in `LAT-GULF`; Oregon out of live scope | 01 §2 and §8; 02 §1 and §6 | Covered as framing, not as a seed redesign |
| **D-40** — evaluation fields and external ERP/`PLN/m³` boundary | 01 §4.6; 02 §3 and §7 | Covered as a process boundary |

Related decisions used in the models: **D-39** (audited severity override), **D-49** (3 core /
4 advisory checklist), **D-53** (region scope by code), **D-56** (overlay context and manual
quick-open), **D-59** (fail-closed tied-latest review group).

## 3. Source hierarchy used

Read in this order; the higher item wins on conflict:

1. `docs/specs/00-constitution.md` — invariants C-01–C-18.
2. `docs/teczka/` — ASAI-EVAL05 business and evaluation source of truth (Zjazd 1–2).
3. `docs/specs/03-domain-model-and-business-rules.md` — state machine, guards, checklist.
4. `docs/specs/04-phase-1-functional-spec.md` — P1-10, P1-13 and the Phase 1 boundary.
5. `docs/specs/02-stakeholders-and-processes.md` — roles, AS-IS/TO-BE sketches, RACI.
6. `docs/specs/06-non-functional-and-security.md` — RBAC matrix.
7. `docs/specs/11-demo-scenarios-and-evaluation.md` — seed data and evaluation design.
8. `docs/specs/12-assumptions-and-open-decisions.md` — D-25, D-38, D-39, D-40, D-49, D-53, D-56.
9. `docs/architecture/decisions/ADR-0018-gdacs-point-warnings.md` §6 and §9 — quick-open detail.
10. `docs/plans/phase-1-tasks.md` — T1-21/T1-22 ownership.

## 4. What is labelled as an assumption

Every number or judgement that is not a shipped capability is marked with a `PA-nn` ID and,
where it comes from Teczka, with that card’s status (`Z` = assumption, `CD` = partial
evidence, `D` = evidence). Teczka C3 currently marks **all five metrics `Z`**: there is no
baseline measurement yet.

| ID | Assumption / limitation | Where used |
|---|---|---|
| **PA-01** | The AS-IS process is a documentary reconstruction from Teczka A5 and specs/02; it was not observed or timed | 01 §2, §3 |
| **PA-02** | 8–10 specialists, 1 director, 8–10 leads/month and ~6 h per false positive are Teczka statements with status `Z` | 01 §3.1, §3.3; 02 §3, §4, §8 |
| **PA-03** | The demo demand mix, contractor behaviour and power/interest placements are fictional/analyst judgement, not measured | 01 §8; 02 §1, §2, §8 |
| **PA-04** | Physical steps (authority contact, site delegation, transport, purchase, ERP) stay outside the platform and human-led | 01 §7, §8; 02 §5 |
| **PA-05** | The 14-day `DETECTED` TTL is a proposed default (PD-05), not a locked policy | 01 §4.4 |
| **PA-06** | Warning coverage is uneven; some regions render `UNKNOWN`, and replay warnings are `SYNTHETIC` | 01 §8; 02 §3, §8 |
| **PA-07** | Phase 2 advisory steps and AI-specific concerns are out of scope until G2 | 01 §1, §8; 02 §5, §8 |
| **PA-08** | The demo operator may hold multiple roles (dev default `admin,manager`), so segregation of duties is enforced per case, not per account | 02 §4, §8 |

If a claim cannot be tied to a shipped requirement, a Teczka card or a `PA-nn` row, it does
not belong in this pack.

The companion financial pack (`03-financial-analysis.md`, T1-22) uses its own
`[M]`/`[P]`/`[A]` labels and `A-nn` register. This pack uses `PA-nn` so the two assumption
lists never collide.

## 5. Scope boundaries

- **Phase 1 only.** The models describe deterministic ingestion, rules, correlation, case
  workflow, compliance and export. Phase 2 briefings and drafts are mentioned only as
  optional, gated insertions.
- **No measured benefit.** The pack does not claim a volume increase, cost reduction or time
  saving. Teczka A2/B1 is a value hypothesis; C3 metrics have no baseline.
- **No legal or procurement advice.** Species and regulatory references are broad, dated and
  marked “verify”. Approval is a human decision on evidence.
- **No real personal data.** The organisation, contractors, contacts, demands, documents and
  communications are fictional (C-07). Species references are real at broad resolution only.
- **No financial model here.** It lives in [`03-financial-analysis.md`](03-financial-analysis.md) (T1-22) and is not duplicated.

## 6. Known spec gaps and brief mismatches

These are recorded rather than silently resolved:

1. **“Auditor” is not an implemented role.** The T1-21 brief asks for a RACI across “admin,
   manager, specialist, auditor”. The shipped enum and RBAC matrix contain only `ADMIN`,
   `MANAGER` and `SPECIALIST`. `US-15`/`US-22` say “auditor/manager” and “auditor”, but no
   `AUDITOR` role or read-only account exists. This pack models the auditor as a **function**
   served through manager (region-scoped) or admin (all-region) credentials and records the
   missing read-only separation as a limitation. A real auditor role would need a separate
   RBAC decision and tests.
2. **Brief cites the wrong constitution IDs for fictional data.** The brief says
   “C-10/C-11”; in `docs/specs/00-constitution.md`, C-10 is *secrets never leave the server*
   and C-11 is *the deterministic core survives AI failure*. The fictional-data and
   no-real-PII rules are **C-07** and **C-16**, with **C-15** for data minimisation. The pack
   uses the constitution’s numbering.
3. **The specs/02 TO-BE sketch compresses a loop.** Its flowchart shows “compliance review —
   missing → Q”, while the shipped state machine loops `COMPLIANCE_REVIEW` ⇄
   `RETURNED_FOR_EVIDENCE`. This pack follows the shipped state machine; the sketch is a
   simplification, not a contradiction.
4. **The specs/02 RACI contains an “AI” column.** Phase 1 is AI-free (C-01), so this pack
   omits that column and notes Phase 2 as gated.
5. **AC-21 is not satisfied by the T1-21 contribution alone.** It also requires the
   financial/cost analysis (T1-22, `03-financial-analysis.md`) and the exported C3 evaluation
   fields with labelled simulated figures. This pack provides the process and stakeholder
   evidence only.
6. **The board rows are still `TODO`.** `T1-21` and `T1-22` remain `TODO` in
   `docs/plans/phase-1-tasks.md`; this lane owns `docs/academic/` only and does not edit the
   board. The orchestrator should claim/update the row when reviewing this draft.
7. **No baseline data exists for M1–M5.** This is not a documentation gap to be papered over:
   Teczka C3 marks every metric `Z`, and the evaluation plan in specs/11 §5 is a small,
   single-operator exercise. Any figure presented as measured would be fabrication.

## 7. Maintenance

- Update this pack when a decision changes the process, the roles, the checklist or the
  export fields (D-39, D-49, D-53, D-56, D-59 are the current sensitive points).
- Keep the diagrams consistent with `docs/specs/03` §5–§6; if the shipped transition matrix
  changes, change 01 §4.4 in the same review.
- Do not add statistics without a source and a status (`Z`/`CD`/`D`).
