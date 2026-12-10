# Concurrency Plan — Multi-Agent Delivery

**Status:** approved at G1 (2026-12-06) · **Version:** 0.1 · **Date:** 2026-12-06

## 1. Objective

Deliver Phase 1 (then Phase 2) with multiple AI agents working in parallel without merge conflicts, duplicated work or scope drift.

## 2. Agent roster

| Agent | Mode | Owns | Cannot edit |
|---|---|---|---|
| `orchestrator` | primary | Scope, gates, task board, shared files, integration | Product code by default |
| `architect` | subagent | `docs/architecture/`, `docs/contracts/` | Backend/frontend/specs |
| `backend` | subagent | `src/backend/`, `src/backend/migrations/`, `tests/backend/` | Frontend, specs, plans |
| `frontend` | subagent | `src/frontend/`, `tests/e2e/` | Backend, specs, plans |
| `integration` | subagent | `src/backend/app/integrations/`, `src/backend/app/map_tiles/`, `tests/integration/`, `src/fixtures/` | Domain/workflow, frontend, specs |
| `qa` | subagent | `tests/`, `src/fixtures/`, `docs/` | Product code, specs, plans |
| `reviewer` | subagent | — (read-only) | Everything |

## 3. Limits

- Maximum **6 coding subagents** concurrently (D-32; owner-raised from 3 on 2026-12-06).
- One task per agent at a time.
- One worktree/branch per task.
- QA and reviewer do not count toward the coding limit.
- The orchestrator does not code while coordinating, except tiny integration fixes.

## 4. Worktree layout

```text
../timber-T1-06/    # T1-06 Open-Meteo adapter
../timber-T1-10/    # T1-10 catalogue
../timber-T1-11/    # T1-11 contractor CRM
```

Commands:

```bash
git worktree add ../timber-T1-06 -b T1-06-open-meteo
cd ../timber-T1-06
# work, test, commit
git worktree remove ../timber-T1-06
```

Never commit `.env`; never reuse a worktree for another task.

## 5. Waves

The dependency-ordered waves are in `docs/plans/phase-1-tasks.md` and `docs/plans/phase-2-tasks.md`. Summary:

| Wave | Phase 1 | Phase 2 |
|---|---|---|
| W0 | T1-01, T1-01b/c/d/e, T1-06a, T1-08a | T2-01 |
| W1 | T1-02 | T2-02 → T2-05 |
| W2 | T1-03 `[P]` + T1-04 `[P]` | T2-03 `[P]` + T2-04 `[P]` |
| W3 | T1-02a + T1-05 + T1-06 | T2-06 |
| W4 | T1-07 + T1-08 + T1-10 `[P]` | T2-07 |
| W5 | T1-09 + T1-11 `[P]` + T1-12 `[P]` | — |
| W6 | T1-13 + T1-14 + T1-15 `[P]` | — |
| W7 | T1-16 `[P]` + T1-17 + T1-18 | — |
| W8 | T1-19 → T1-20 → T1-21 `[P]` + T1-22 `[P]` | — |

Up to 6 coding tasks may run per wave (D-32); queue by task ID when a wave
exceeds that, unless a dependency requires otherwise. Never run two tasks that
share a path or an Alembic head.

## 6. File ownership matrix

| Path | Owner |
|---|---|
| `AGENTS.md`, `README.md`, `opencode.jsonc` | orchestrator |
| `docs/plans/**` | orchestrator |
| `docs/specs/10`, `docs/specs/12` | orchestrator |
| `docs/specs/00–09`, `docs/specs/11` | orchestrator (architect proposes `07`/`09`) |
| `docs/architecture/**`, `docs/contracts/**` | architect |
| `src/backend/**`, `src/backend/migrations/**`, `tests/backend/**` | backend |
| `src/frontend/**`, `tests/e2e/**` | frontend |
| `src/backend/app/integrations/**`, `src/backend/app/map_tiles/**`, `tests/integration/**`, `src/fixtures/**` | integration |
| `tests/**`, `docs/**` | qa (except `tests/backend`, `tests/e2e`, `tests/integration`) |
| Alembic head / merge revisions | orchestrator + backend |

## 7. Task lifecycle

```text
TODO -> IN PROGRESS -> REVIEW -> DONE
                  \-> BLOCKED -> TODO (re-sequenced)
```

- Orchestrator marks `IN PROGRESS` with agent + date before launch.
- Subagent confirms it is claimed; stops if not.
- Tests + traceability + reviewer approval required for `DONE`.
- Blocked tasks report the exact file/dependency; orchestrator re-sequences.

## 8. Merge/integration gate

A task is mergeable only when:

1. AC test passes.
2. Relevant full suite passes.
3. Authorization and live/replay tests pass.
4. No secret, no paid API, no cross-phase import.
5. Traceability row updated.
6. Reviewer has no blocking finding.
7. Migration head is owned/merged by orchestrator.

## 9. Conflict protocol

1. Stop editing.
2. Report file, task IDs and intended change.
3. Orchestrator assigns ownership or re-sequences.
4. Rebase/merge after the owner commits.
5. Never overwrite another agent's uncommitted work.

## 10. Escalation

Escalate to the project owner when:

- An open decision blocks progress.
- A provider limit/term contradicts the spec.
- A task requires scope expansion.
- Phase 1 acceptance would be weakened.
- A secret or personal data issue appears.

## 11. Metrics

- WIP per coding agent (target 1).
- Blocked tasks and age.
- Rework rate after review.
- Test flakiness.
- Cross-mode or authorization defects (target 0).
