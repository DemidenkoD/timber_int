# Phase 1 Plan — Deterministic Platform

**Status:** approved at G1 (2026-12-06) · **Version:** 0.1 · **Date:** 2026-12-06

## 1. Goal

Deliver an independently useful Phase 1 platform that ingests real weather, produces explainable internal alerts, correlates them with active demand, supports a lawful sourcing case workflow with compliance gates and audit, and runs a deterministic replay scenario. Zero AI calls.

**Exit:** Gate G2 — owner accepts the demo baseline and tags `phase-1-baseline`.

## 2. Scope

In: `docs/specs/04-phase-1-functional-spec.md` MVP tier (P1-01..P1-17, thin where marked).

Out: AI, paid providers, supplier portal, automated communications, purchase orders, OCR, gridded radar, multi-language UI.

## 3. Milestones

| Milestone | Outcome | Exit criteria | Target |
|---|---|---|---|
| M0 — Foundation | Repo, Compose, DB, CI, auth skeleton, app shell | `docker compose up` works; migrations run; health endpoints; seeded login | Week 1 |
| M1 — Reference data | Regions, points, catalogue, contractors, demands | Seed loads; CRUD/filters; RBAC tests | Week 2 |
| M2 — Weather and rules | Open-Meteo ingestion, OWM overlay, warnings adapter, rule engine | 30 points ingested; alerts deduplicated; health/stale states | Week 3 |
| M3 — Cases | Correlation, priority, shortlist, workflow, evidence, compliance | End-to-end case with approval block; audit | Week 4 |
| M4 — Experience | Dashboard, map, notifications, admin, exports | Demo screens usable; p95 targets; accessibility basics | Week 5 |
| M5 — Replay and hardening | Replay scenario, E2E, performance, docs, G2 | Reset/rerun deterministic; full acceptance suite; owner demo | Week 6 |

Weeks are indicative; the owner may compress or extend.

## 4. Workstreams

| Workstream | Tasks | Owner |
|---|---|---|
| Platform | T1-01, T1-02, T1-04, T1-17 | src/backend/architect |
| Reference data | T1-03, T1-05, T1-10, T1-11, T1-12 | backend |
| Weather | T1-06, T1-07, T1-08, T1-09 | integration |
| Cases | T1-13, T1-14, T1-15, T1-16 | backend |
| Experience | T1-18 | frontend |
| Replay/QA | T1-19, T1-20 | qa |

## 5. Concurrency plan

Maximum **6 coding subagents** concurrently (D-32). Waves are dependency-ordered.

| Wave | Parallel tasks | Notes |
|---|---|---|
| W0 | T1-01, T1-01b, T1-01c, T1-01d, T1-01e, T1-06a, T1-08a | Parallel scaffold/fixtures; T1-02 follows. |
| W1 | T1-02 | Database schema, PostGIS, Alembic. |
| W2 | T1-03 `[P]` + T1-04 `[P]` | Disjoint: seed vs auth. |
| W3 | T1-02a, T1-05, T1-06 | Schema extension first in the wave; disjoint paths. |
| W4 | T1-07, T1-08, T1-10 `[P]` | Map overlay, warning persistence, catalogue. |
| W5 | T1-09, T1-11 `[P]`, T1-12 `[P]` | Rules, CRM, demand. |
| W6 | T1-13, T1-14, T1-15 `[P]` | Correlation → priority → workflow. |
| W7 | T1-16 `[P]`, T1-17, T1-18 | Notifications, audit/export, map/dashboard UI. |
| W8 | T1-19 → T1-20 → T1-21 `[P]` + T1-22 `[P]` | Replay, full acceptance/docs, academic pack. |

Up to 6 coding tasks may run per wave (D-32); queue in task-ID order when a wave exceeds that, unless a dependency requires otherwise.

## 6. Dependencies and critical path

`T1-01 → T1-02 → T1-03 → T1-06 → T1-09 → T1-13 → T1-14 → T1-15 → T1-19 → T1-20`

Auth (`T1-04`) can run in parallel with seed but must land before any protected UI task.

## 7. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Warning source unavailable | Provider-agnostic adapter; labelled replay fixtures; coverage banner. |
| Open-Meteo quota/terms | Batch, cache, 60-min refresh, non-commercial disclosure. |
| OWM tile quota | Server-side tile cache ≥3 h; fallback to basemap-only. |
| Schema churn | Migrations from day one; no shared migration head edits. |
| Multi-agent conflicts | Worktrees, ownership, waves, orchestrator-owned shared files. |
| Scope creep | Tasks must reference a requirement ID; G1 scope matrix. |
| Demo failure | Replay mode, local fallback, pre-flight checklist. |

## 8. Quality gates

- Every task has tests and a traceability row.
- `pytest`, `npm test`, `npm run test:e2e` pass.
- No AI import or call in Phase 1.
- No secret in repo/logs.
- Reviewer approval per task.
- G2 demo against `docs/specs/10` AC-01..AC-09, AC-17.

## 9. Definition of done (G2)

- Fresh install works with no AI key.
- 30 points ingest; map time selector works; stale/partial states visible.
- At least one official/official-grade warning path or clearly labelled fixture.
- Threshold alert → demand → case → shortlist → contact → evidence → approval block → approval works.
- Replay reset yields identical results.
- RBAC negative tests pass; live/replay isolation passes.
- Demo script rehearsed; docs and `.env.example` complete.

## 10. Out of scope for Phase 1

AI, paid services, real communications, purchase orders, payments, shipping, ERP, supplier portal, OCR, gridded overlay, multi-language UI. These are not “nice to have” for G2.
