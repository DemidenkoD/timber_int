# ADR-0006 — Multi-Agent Development Workflow

**Status:** proposed · **Date:** 2026-12-06

## Context

Development is performed by multiple AI agents working concurrently on a small codebase. Without coordination, agents duplicate work, edit the same files, create conflicting migrations and produce unreviewable changes.

## Decision

Use a **spec-driven, multi-agent workflow**:

- `orchestrator` owns scope, gates, task assignment and shared files.
- Specialised subagents: `architect`, `backend`, `frontend`, `integration`, `qa`, `reviewer`.
- One task per worktree/branch; tasks are claimed in `docs/plans/phase-N-tasks.md`.
- Explicit file ownership per task; `[P]` marks only disjoint, dependency-free tasks.
- Maximum 6 coding subagents concurrently (raised from 3 on 2026-12-06, D-32); QA/reviewer excluded.
- Shared files (plans, traceability, migration head) are orchestrator-owned.
- Merge only after tests pass, traceability is updated and the reviewer has no blocking finding.
- Gates G1–G3 require owner approval.

## Consequences

Positive:

- Parallelism without merge chaos.
- Clear accountability and review.
- Specs and tasks stay aligned.

Negative:

- Coordination overhead.
- Agents may idle waiting for dependencies.
- Requires discipline to keep task status current.

Mitigations: small tasks, dependency-ordered waves, explicit ownership, automated checks, stop-on-conflict rule.

## Alternatives

- Single agent: simpler but slower; rejected for the requested multi-agent setup.
- Unstructured parallel agents: fast but conflict-prone; rejected.
- Fully autonomous orchestration: rejected; human gates are required.
