# Documentation

All design, planning and contract documents live here. Code and tests stay at the repository root.

## Order of precedence

[`teczka/`](teczka/) holds the ASAI-EVAL05 AI System Assurance Cards and is the **primary business and course-evaluation source of truth**. [`specs/00-constitution.md`](specs/00-constitution.md) governs non-negotiable engineering and demo invariants (`C-01`–`C-18`). Within technical documents: constitution → functional spec → architecture → plan. Record any conflict or reconciled constraint in [`specs/12-assumptions-and-open-decisions.md`](specs/12-assumptions-and-open-decisions.md) and fix the lower-precedence document.

## Layout

| Path | Contents |
|---|---|
| [`teczka/`](teczka/) | Primary business/course source of truth: ASAI-EVAL05 AI System Assurance Card transcripts (Zjazd 1–2) |
| [`specs/`](specs/) | Requirements: constitution, business context, domain model, Phase 1/2 functional specs, NFRs, integrations, UI, AI routing, acceptance criteria, decisions |
| [`plans/`](plans/) | Phase 1/2 plans, task boards and the multi-agent concurrency plan |
| [`architecture/`](architecture/) | arc42-lite architecture, C4 diagrams, domain/state diagrams and MADR decision records |
| [`contracts/`](contracts/) | OpenAPI definition and JSON Schemas |
| [`reviews/`](reviews/) | Gate review checklists (G1 approved 2026-12-06) |
| [`briefs/`](briefs/) | Original business and technical brief |

## Start here

1. [`specs/00-constitution.md`](specs/00-constitution.md) — non-negotiable invariants.
2. [`specs/03-domain-model-and-business-rules.md`](specs/03-domain-model-and-business-rules.md) — entities, states and rules.
3. [`specs/04-phase-1-functional-spec.md`](specs/04-phase-1-functional-spec.md) — Phase 1 scope.
4. [`architecture/architecture.md`](architecture/architecture.md) — modules and deployment.
5. [`plans/phase-1-tasks.md`](plans/phase-1-tasks.md) — the only place work is claimed.
6. [`specs/10-acceptance-and-traceability.md`](specs/10-acceptance-and-traceability.md) — what "done" means.

## Rules

- Do not edit approved specs to match implementation. Record deviations as ADRs or owner decisions in `specs/12`.
- Contracts are versioned and consistent with the specs.
- Every task references a requirement and an acceptance criterion.
