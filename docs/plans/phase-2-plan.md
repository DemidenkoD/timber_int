# Phase 2 Plan — AI Augmentation

**Status:** approved at G1 (2026-12-06) · **Version:** 0.1 · **Date:** 2026-12-06

## 1. Goal

Add optional, advisory Gemini assistance to the accepted Phase 1 baseline without weakening determinism, compliance or accountability. Demonstrate a credible AI-on vs AI-off comparison and graceful free-tier failure.

**Entry:** Gate G2 (Phase 1 tagged `phase-1-baseline`).
**Exit:** Gate G3 — owner accepts Phase 2 and reviews free-tier/no-paid-fallback evidence.

## 2. Scope

In:

- P2-01 regional briefing.
- P2-03 contractor communication drafts (email/SMS/phone script).
- P2-06 AI generation history.
- P2-07 AI status and quota overview.
- P2-08 fallback, validation and evaluation.
- Global AI enable/disable, cache, budgets, model tiering.

Deferred (interface/stub only):

- P2-02 opportunity analysis.
- P2-04 reply extraction.
- P2-05 compliance assistant.

Out: multi-agent orchestration, fine-tuning, vector DB/RAG, autonomous tools, paid models, automatic sends.

## 3. Milestones

| Milestone | Outcome | Exit criteria |
|---|---|---|
| M0 — Provider verification | AI Studio project, billing disabled, model IDs/limits confirmed | Checklist in `docs/specs/09` §11 complete |
| M1 — Gateway | Config, model state, cooldowns, attempts, cache, schemas | 429/5xx/404/401 tests; zero paid fallback |
| M2 — Briefing | P2-01 end-to-end | Grounded output, evidence IDs, no state change |
| M3 — Drafts | P2-03 end-to-end | Editable/copy/simulate, no outbound, approved-only |
| M4 — History/status | P2-06/07 | Attempts, tokens, cooldowns, UI states |
| M5 — Evaluation | Comparison run, failure demo, docs, G3 | Same scenario AS-IS/P1/P2; metrics captured |

## 4. Workstreams

| Workstream | Tasks | Owner |
|---|---|---|
| Gateway/platform | T2-01, T2-02, T2-05 | integration/backend |
| Features | T2-03, T2-04 | src/backend/frontend |
| Reliability | T2-06 | qa |
| Evaluation | T2-07 | qa/orchestrator |

## 5. Concurrency plan

| Wave | Tasks | Notes |
|---|---|---|
| W0 | T2-01 | Gateway blocks features. |
| W1 | T2-02 → T2-05 | Schemas/validation and history/status; T2-05 can start after T2-01. |
| W2 | T2-03 `[P]` + T2-04 `[P]` | Briefing and drafts are disjoint. |
| W3 | T2-06 | Error/fallback matrix. |
| W4 | T2-07 | Evaluation, stubs, G3. |

Max 6 coding subagents (D-32). Reviewer read-only.

## 6. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Free-tier quota too small | Tiering, cache, one in-flight, budgets, AI-off baseline, recorded outputs. |
| Model IDs/limits differ | Configuration; verify in AI Studio; disable unavailable models. |
| Gemma structured output unreliable | Validate; fallback to MID; limit EASY to plain JSON with repair. |
| AI output hallucinates evidence | Schema + referential checks; reject unknown IDs. |
| Prompt injection in replies | External text delimited as data; no tools; human confirmation. |
| Demo quota exhaustion | Pre-flight budget check; replay recorded outputs; no live calls during rehearsal unless needed. |

## 7. Quality gates

- Every AI request is logged with attempts, model, latency, tokens and validation.
- AI off ⇒ zero provider calls (tested).
- No paid fallback or key rotation (tested).
- No state change from AI (tested).
- Briefing/draft reference only supplied IDs (tested).
- G3 evidence: quota screenshots/logs, model list, no-billing confirmation, evaluation results.

## 8. Definition of done (G3)

- AI on/off comparison works on the same scenario.
- Briefing and drafts are usable and grounded.
- Primary 429 → fallback success demonstrated; all-exhausted state demonstrated.
- History and admin status show model, cooldown, usage and errors.
- Phase 1 regression suite passes with AI off and on.
- Evaluation report separates measured gains from assumptions.
