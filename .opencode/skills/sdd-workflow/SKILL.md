---
name: SDD Workflow
description: Spec-driven development workflow for this repository — read the named spec, claim via the board, stay in owned paths, keep traceability and respect gates.
---

# SDD Workflow

Use this skill for any implementation, review or planning task in this
repository.

## Read order (only what the task needs)

1. `AGENTS.md` and `.opencode/instructions/execution-budget.md`.
2. `.opencode/codemaps/repo.md` plus the area map (`backend.md`,
   `frontend.md` or `domain.md`).
3. The task row in `docs/plans/phase-N-tasks.md` — requirement ID, AC, owned
   paths, dependencies.
4. Only the spec section the task names. The full read order for a new area is:
   `docs/specs/00-constitution.md` -> `03-domain-model-and-business-rules.md`
   -> `04`/`05` -> `07`/`09` if relevant -> `docs/architecture/architecture.md`
   and the named ADR -> `docs/specs/10` AC row.
5. The frozen contract section in `docs/contracts/openapi.yaml` for any API
   change.

If documents disagree: constitution > functional spec > architecture > plan.
Record the conflict in `docs/specs/12` and fix the lower-precedence document.

## Task loop

1. Pick a `TODO` task with satisfied dependencies.
2. Confirm it has a requirement ID and an AC.
3. The orchestrator claims it on the board (`IN PROGRESS`, agent, date). A
   subagent must not start an unclaimed task.
4. Read the owned paths and their existing tests before editing.
5. Implement the smallest change that satisfies the AC.
6. Add/update tests: happy path, negative path, authorization where relevant.
7. Run only the affected tests with `scripts/verify-backend.sh` or
   `scripts/verify-frontend.sh`.
8. Report to the orchestrator; the reviewer checks the diff.
9. The orchestrator updates traceability and batches the commit.

There is no per-task worktree and no subagent commit in this repository. The
shared tree and topic-sized commits are the operating model.

## Requirement IDs

- `C-*` constitution invariant.
- `BR-*` business rule.
- `P1-*` Phase 1 functional requirement.
- `P2-*` Phase 2 functional requirement.
- `NFR-*` non-functional requirement.
- `AC-*` acceptance criterion.
- `T1-*` / `T2-*` task.

Do not invent a new ID without adding it to the relevant spec and traceability
matrix.

## Spec change control

- Specs change by approved change, not retroactively to hide a gap.
- A behaviour deviation needs an ADR or an owner decision in `docs/specs/12`.
- Changing a requirement requires updating its AC, traceability row and tasks
  in the same change.
- Never silently weaken Phase 1 to make Phase 2 look better.
- Subagents propose edits to shared files; the orchestrator applies them.

## Definition of done

- AC satisfied and tested by an automated test at the right layer.
- No secret, no paid API, no cross-phase dependency.
- Live/replay scoping correct.
- Authorization tested directly against the API where relevant.
- Traceability row proposed.
- Reviewer has no blocking finding.
- Docs/contracts updated if behaviour or contracts changed.

## Anti-patterns

- Coding before G1 or Phase 2 before G2.
- A task without a requirement.
- A requirement without a test.
- Editing shared files owned by the orchestrator.
- “Fixing” a test by weakening it.
- Treating a proposed default as a confirmed decision.
- Adding AI to Phase 1.
- Running the full suite repeatedly to discover scope that belongs to another
  task.
