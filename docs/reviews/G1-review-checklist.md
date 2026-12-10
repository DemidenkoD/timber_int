# G1 Review Checklist — Owner Approval

**Purpose:** confirm the specification foundation before any application code is written.

## 1. Read in this order

1. `README.md`
2. `docs/specs/00-constitution.md`
3. `docs/specs/01-business-context-and-alternatives.md`
4. `docs/specs/03-domain-model-and-business-rules.md`
5. `docs/specs/04-phase-1-functional-spec.md`
6. `docs/specs/05-phase-2-ai-functional-spec.md`
7. `docs/specs/06-non-functional-and-security.md`
8. `docs/specs/07-external-integrations.md`
9. `docs/specs/08-ui-and-workflows.md`
10. `docs/specs/09-gemini-free-tier-and-routing.md`
11. `docs/specs/10-acceptance-and-traceability.md`
12. `docs/specs/11-demo-scenarios-and-evaluation.md`
13. `docs/specs/12-assumptions-and-open-decisions.md`
14. `docs/architecture/architecture.md`
15. `docs/plans/phase-1-plan.md`, `docs/plans/phase-1-tasks.md`
16. `docs/plans/concurrency-plan.md`

## 2. Confirm the decisions

- [ ] D-01 AI-assisted SDD (not MDD).
- [ ] D-02 two phases; Phase 1 independent.
- [ ] D-03 trimmed MVP with full traceability.
- [ ] D-04 React/FastAPI/Postgres/PostGIS/MapLibre.
- [ ] D-05 five regions, no Europe/US.
- [ ] D-06 5 regions / 30 points / 30 species / 15 contractors / 10 demands.
- [ ] D-07 Open-Meteo primary; OWM map-only; 10-min map/current refresh.
- [ ] D-08 MapLibre + OpenFreeMap.
- [ ] D-09 seeded users + JWT + RBAC.
- [ ] D-10 Phase 2 = P2-01 + P2-03 + P2-06/07/08.
- [ ] D-11 Gemma 4 EASY / Flash-Lite MID / Flash+Hydrogen HIGH.
- [ ] D-12 multi-agent concurrency.
- [ ] D-13 warning strategy (ADR-0007): national CAP/RSS + GDACS + fixtures.
- [ ] D-14 hard resource ceiling: 2 vCPU / 4 GB RAM / 20 GB disk; minimum resource use; no Redis, search cluster, GPU, local model or extra always-on service without an ADR.
- [ ] D-15 local Docker Compose is the demo target; VPS/hosting deferred (OD-05).
- [ ] D-16 root `app.sh` lifecycle: start/stop/restart/status/logs; idempotent, volume-preserving.
- [ ] D-17 persistent region tabs; operational screens scoped to one active region.
- [ ] D-18..D-32 recorded in `docs/specs/12` (warnings, storage, docs layout, staging, defaults, demo richness, auth, academic pack, evaluation, Gemini IDs, Gemma prose-only, on-demand briefings, thresholds, warning history, concurrency 6).

## 3. Decide the open items

| ID | Question | Recommendation |
|---|---|---|
| OD-05 | Hosting | Local Docker Compose is the demo target (D-15); VPS/domain deferred. When hosted: 2 vCPU / 4 GB hard ceiling (D-14), HTTPS via Caddy. |

OD-01/02/03/04/07/08/09/10 were resolved after G1 by D-18, D-27, D-28, D-29, D-23, D-19, D-24 and D-26 respectively. Only OD-05 remains open.

## 4. Scope confirmation

- [ ] MVP tier in `docs/specs/04` §1 accepted.
- [ ] Deferred items accepted (no purchase orders, no automated comms, no OCR, no gridded radar, no multi-language UI).
- [ ] Phase 2 deferred features (P2-02/04/05) accepted.
- [ ] Live/replay and AI ON/OFF comparison accepted as demo requirements.
- [ ] NFR-09 / AC-18 resource budget accepted as a hard constraint, not an optimisation target.

## 5. Risk acceptance

- [ ] Warning coverage gaps (Peru, Bolivia, Guatemala, Vietnam) accepted and labelled.
- [ ] Open-Meteo non-commercial terms accepted for the demo.
- [ ] OWM free plan has no One Call alerts; map-only use accepted.
- [ ] Gemini free-tier limits may change; AI-off baseline accepted.
- [ ] Regulatory data is informational, not legal advice.
- [ ] R-11 4 GB host limit / dependency creep: mitigated by NFR-09, ADR-0008 and the AC-18 peak-RSS check.

## 6. Sign-off

| Gate | Decision | Owner | Date |
|---|---|---|---|
| G1 | Approve | Project owner | 2026-12-06 |

Approved by the project owner on 2026-12-06. Post-approval owner amendments D-15..D-32 are recorded in `docs/specs/12`; only OD-05 (VPS provider/domain) remains open.

If approved with changes, list them here and update the affected spec before implementation.

## 7. After G1

1. Orchestrator runs W0: T1-01, T1-01b, T1-01c, T1-01d, T1-01e, T1-06a, T1-08a, then T1-02.
2. Agents claim tasks per `docs/plans/concurrency-plan.md`.
3. No Phase 2 work before G2.
4. Spec changes go through `docs/specs/12` + ADR, not ad-hoc edits.
