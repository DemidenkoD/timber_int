---
name: Multi-Agent Concurrency
description: Coordinate concurrent coding agents with board claims, file ownership, parallel-safe tasks, shared-tree discipline and merge gates.
---

# Multi-Agent Concurrency

Use this skill when launching, joining or sequencing parallel work.

## Roles and limits

| Agent | Mode | Owns |
|---|---|---|
| `orchestrator` | primary | Scope, gates, task board, shared files, `.opencode/`, commits |
| `architect` | subagent | `docs/architecture/`, `docs/contracts/` |
| `backend` | subagent | `src/backend/`, `migrations/`, `tests/backend/` |
| `frontend` | subagent | `src/frontend/`, `tests/e2e/` |
| `integration` | subagent | `src/backend/app/integrations/`, `src/backend/app/map_tiles/`, `tests/integration/`, `src/fixtures/` |
| `qa` | subagent | `tests/`, `src/fixtures/`, `docs/` |
| `reviewer` | subagent | read-only |

Maximum **6 coding subagents** concurrently (D-32). QA and reviewer do not count.

## Claiming and the session registry

- The task board `docs/plans/phase-N-tasks.md` is the **only** claim channel.
  The orchestrator marks a task `IN PROGRESS` with agent name and date before
  launch.
- `.opencode/reservations.json` is a local registry of **inactive/completed**
  sessions, not a live claim pointer. It records session id, agent, task,
  status, last-seen time and owned paths so a new session does not wait on a
  dead one.
- A subagent must not start if the board row is not claimed for it.
- If the row is claimed by another agent, stop and report.
- Do not edit `docs/plans/` as a subagent; report status to the orchestrator.

## Shared-tree discipline

This repository uses **one shared working tree on `main`**, not one worktree per
task. That means:

1. Never revert, stash, checkout or restore another task's uncommitted work.
2. Edit only your task's owned paths. A file with another task's uncommitted
   changes is off-limits even if your fix looks trivial.
3. Watch file mtimes and `git status --porcelain <path>` for collisions before
   editing a shared seam.
4. Subagents never commit. The orchestrator batches completed work into
   topic-sized commits (one big topic or a few related topics; roughly a couple
   per day), never one commit per task or file.
5. A commit is a stable checkpoint. Never stage a file an in-progress task is
   still writing.

## `[P]` rules

A task is parallel-safe only if:

1. It has no dependency on another in-progress task.
2. It touches disjoint files from every other in-progress task.
3. It does not change a shared contract or migration head.
4. Its tests can run independently.

If any condition fails, it is **not** `[P]`.

## Shared files (orchestrator-owned)

- `AGENTS.md`, `.opencode/` (agents, skills, codemaps, instructions)
- `docs/plans/phase-1-tasks.md`, `docs/plans/phase-2-tasks.md`
- `docs/specs/10-acceptance-and-traceability.md`
- `docs/specs/12-assumptions-and-open-decisions.md`
- Alembic migration head / merge revisions
- Root `opencode.jsonc`, `README.md`, `docker-compose.yml`, `app.sh`, CI

Subagents propose edits; the orchestrator applies them. If code and contract
disagree, freeze the contract first and re-brief the code task.

## Execution budget

Every agent follows `.opencode/instructions/execution-budget.md`:

- codemap + task brief first, then graft, then one targeted `grep`/`read`;
- `edit` tool only, never heredoc/sed file rewrites;
- targeted tests during development, full suite at most once at the end;
- batch checks with `scripts/verify-backend.sh` / `scripts/verify-frontend.sh`;
- no repeated commands, polling or long-lived servers.

## Conflict protocol

1. Stop editing.
2. Report the file, task IDs and desired change.
3. The orchestrator re-sequences or assigns ownership.
4. Rebase/merge only after the owner has committed.
5. Never overwrite another agent's uncommitted work.

## Integration gate

A task is mergeable only when:

- Its AC test passes and the task's focused suite is green.
- Authorization and live/replay isolation tests pass where relevant.
- Traceability is updated (the orchestrator applies the row).
- The reviewer has no blocking finding.
- No secret, no paid API, no cross-phase import, no new infrastructure without
  an ADR.

## Reporting

Report: task ID, status, files changed, exact commands/results, traceability
need, blockers, next action. Keep it factual and short. Do not report a full
suite red only because another task's fixtures have not landed; name the paths.
