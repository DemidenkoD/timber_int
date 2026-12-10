# Phase 2 Tasks

**Status:** approved at G1 (2026-12-06) · **Version:** 0.1 · **Date:** 2026-12-06

## Conventions

Same as `phase-1-tasks.md`: claim before editing, `[P]` for disjoint parallel work, orchestrator owns shared files.

## Task board

| ID | Task | Agent | Deps | P | Owned paths | Req | AC | Status |
|---|---|---|---|---|---|---|---|---|
| T2-01 | AI gateway: config, tiered allowlist, model state, cooldowns, attempts | integration | G2 | — | `src/backend/app/ai/gateway/`, `src/backend/app/ai/config.py` | P2-07, P2-08 | AC-13, AC-14 | TODO |
| T2-02 | Prompt/schema registry, JSON validation, evidence-ref checks, cache | architect/backend | T2-01 | — | `src/backend/app/ai/prompts/`, `src/backend/app/ai/validation/`, `docs/contracts/` | P2-08 | AC-10, AC-15 | TODO |
| T2-03 | P2-01 regional briefing (service + panel) | src/backend/frontend | T2-02 | [P] | `src/backend/app/ai/features/briefing/`, `src/frontend/src/ai/briefing/` | P2-01 | AC-10, AC-15 | TODO |
| T2-04 | P2-03 contractor drafts (service + panel) | src/backend/frontend | T2-02 | [P] | `src/backend/app/ai/features/draft/`, `src/frontend/src/ai/draft/` | P2-03 | AC-11, AC-12 | TODO |
| T2-05 | AI history + admin status + usage/cooldown UI | src/backend/frontend | T2-01 | — | `src/backend/app/ai/history/`, `src/frontend/src/admin/ai/` | P2-06, P2-07 | AC-13, AC-14, AC-16 | TODO |
| T2-06 | Fallback/error matrix tests + quota mocks + no-paid assertions | qa | T2-01 | — | `tests/integration/ai/` | P2-08 | AC-13, AC-14, AC-15 | TODO |
| T2-07 | Evaluation, stubs for P2-02/04/05, demo, G3 | qa/orchestrator | all | — | `docs/evaluation/`, `tests/e2e/ai/` | P2-08 | AC-10..AC-16 | TODO |

## Dependency waves

```text
W0: T2-01
W1: T2-02 -> T2-05
W2: T2-03 [P] | T2-04 [P]
W3: T2-06
W4: T2-07
```

## Task detail template

```markdown
### T2-XX — Title
- Agent:
- Started:
- Branch/worktree:
- Files touched:
- Tests:
- Traceability updated: yes/no
- Blockers:
```

## Notes

- T2-01 must load model IDs from config, not code. Never hardcode a promise that a model is free.
- T2-02 schemas are versioned; changing one invalidates the cache.
- T2-03/T2-04 must use read-only, permission-checked context and never mutate case state.
- T2-05 must distinguish `LIVE` and `REPLAY` AI artifacts.
- T2-06 must prove zero provider calls when AI is off and no paid fallback under 429.
- Phase 2 must also respect NFR-09 (2 vCPU / 4 GB): Gemini is remote, no model weights or GPU run locally, and AI caches are bounded and counted in the memory budget (AC-18).
- T2-07 cannot start until T2-03/T2-04 are accepted.
