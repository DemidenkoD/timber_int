# Phase 1 v0.2 — Alert-First Tracking Plan

**Status:** owner-directed 2026-12-07 · **Scope:** Phase 1 only, no AI.
**Source brief:** `docs/briefs/0.2-refocus-brief.md`.
**Gate:** G2 is not accepted and `phase-1-baseline` is not tagged; v0.2 lands
before the baseline, then AC-02/09/17/18/20 are re-run and AC-24…AC-28 are
demonstrated.

## 1. Product frame

The system is an **acquisition tracker**: weather is the trigger source and
evidence, not a destination. The hierarchy is:

```
Global (portfolio)        Region (workspace)
├─ Overview               ├─ Workspace (map: alerts + open cases)
├─ Regions                ├─ Orders
├─ Cases                  ├─ Cases
├─ Orders                 └─ Contractors
├─ Contractors
└─ Users (admin)
```

Every claim keeps source, freshness and mode. A view may classify an alert as
advisory, but may never hide it silently: hidden counts and a "show all" control
are part of the design.

## 2. Decisions

| ID | Decision |
|---|---|
| D-60 | Read-only global reporting family `/overview/*`, scope-intersected, `scope_complete`; operational mutations stay region-scoped. |
| D-61 | Rule-level `hazard_class`/`impact_tier`; per-alert tier derived at read; default lens IMPACTFUL + ACTIVE/UPDATED with hidden counts. |
| D-62 | Orders are an endless `ProcurementDemand` ledger: scope, period, `period_start`, nullable region for GLOBAL, derived progress, no cross-scope summing. |
| D-63 | Multi-species cases via `case_species_lines`; over-order warning; line edit with version; Σ lines = case total on close; export unchanged. |
| D-64 | Derived outcome (`ONGOING`/`SUCCESS`/`FAILED`) and nullable `awarded_contractor_id`, audited, performance derived from closed cases. |
| D-65 | Default read-only users; one grant `CASE_OPEN`; admin creates/manages users; password hashed, never echoed/logged; every change audited. |
| D-66 | Weather is evidence: default map layers alerts + cases, opt-in data layers, acquisition-window selector. |
| D-67 | Demo-curated species habitat/susceptibility profiles and a checked seed-coverage invariant for every region. |
| D-68 | Ledger progress is m³-only: a non-m³ row reports `UNKNOWN` with null derived figures and is excluded from every m³ total (closes OD-18; orchestrator decision, owner may veto). |

Full text: `docs/specs/12-assumptions-and-open-decisions.md` and ADR-0019.

## 3. Waves

| Wave | Tasks | Exit criterion |
|---|---|---|
| 0 | Commit the in-flight UI polish; fix the board; owner decisions recorded | clean tree, board readable |
| 1 (spec) | T1-28 ADR-0019 + contract; T1-29a specs 03/04; T1-29b specs 06/08; T1-29c specs 10/12 | contract frozen, reviewer pass, no `src/` change |
| 2 (backend) | T1-30 migration `0007`; T1-31 orders; T1-32 cases; T1-33 overview; T1-34 impact/workspace; T1-35 users; T1-36 seed | all backend tests green, `alembic check` clean |
| 3 (frontend) | T1-37 global shell/overview; T1-38 global pages; T1-39 workspace map/create case; T1-40 region pages/detail | build + unit tests green |
| 4 (QA) | T1-41 AC-24…28 tests; T1-42 E2E, evidence, traceability | full suite + E2E + re-measured budget |

Concurrency: at most 6 coding subagents (D-32); QA/reviewer excluded. T1-30 is a
hard dependency for T1-31…T1-36; T1-33 waits for T1-31 and T1-32; T1-34 waits
for T1-36; T1-37 waits for T1-33; T1-38 follows T1-37; T1-39 waits for T1-32 and
T1-34; T1-40 follows T1-38 and T1-39. T1-37 ∥ T1-39 is the only frontend pair
declared `[P]`.

## 4. Seed coverage invariant (D-67)

`./app.sh seed` prints a per-region report and a test asserts it:

- ≥ 6 species present in the region;
- ≥ 2 `ACTIVE` orders (one per region minimum, m³);
- ≥ 1 enabled `IMPACTFUL` LIVE rule;
- ≥ 1 `APPROVED` + `SALVAGE` + restricted-material-qualified contractor;
- ≥ 1 open `REPLAY` case (S1/S2), labelled synthetic.

Current gaps this closes: IND-WGH and CHN-YUN have no rule coverage; only
LAT-GULF and SEA-ISL have restricted-material-qualified contractors; SAM-AMZ has
one `ACTIVE` and one `PAUSED` order; no region has a seeded ongoing REPLAY case.

## 5. Non-goals

- No AI, embeddings, generated text or Phase 2 work.
- No new service, queue, cache or dependency; SQL + indexes only.
- No new region; no Europe/US operational scope.
- No per-species compliance evidence (OD-17), no self-service password change.
- No weakening of LIVE/REPLAY isolation, the compliance gate or audit.

## 6. Risks

| Risk | Mitigation |
|---|---|
| Global aggregates leak cross-region data | one scope helper, negative tests per role, `scope_complete`, empty scope = empty result |
| "Only real alerts" becomes a false all-clear | hidden-count line, show-all toggle, `UNKNOWN` tier rendered, reviewer test |
| Line volumes double-count in the export | case total remains authority, close Σ check, export regression test |
| Read-only default breaks the demo | seeded accounts backfilled with `CASE_OPEN`, E2E role-shell test |
| Scope creep after a finished Phase 1 | fixed task list, OD-17/18 deferred, no new infra |
