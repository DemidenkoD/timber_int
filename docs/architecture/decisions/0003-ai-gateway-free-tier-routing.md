# ADR-0003 — One AI Gateway with Free-Tier Tiered Routing

**Status:** proposed · **Date:** 2026-12-06

## Context

Phase 2 needs multiple Gemini models with different quotas: Gemma 4 for high-RPM/short tasks, Flash-Lite for middle tasks, Flash/Hydrogen for high-end tasks. Google does not publish per-model limits; they are project-specific. The demo must never incur cost, must degrade gracefully, and must keep Phase 1 usable.

## Decision

Implement a **single server-side AI gateway**:

- Ordered, tiered model allowlist (EASY / MID / HIGH) in configuration.
- One in-flight request per worker; max 3 model attempts; 45 s deadline.
- Cooldowns on 429/5xx; disable on 404; stop on 401/403.
- No paid fallback, no key/project rotation, no other provider.
- Per-task JSON Schema validation and evidence-ID referential checks.
- Cache by task + context hash + access scope + prompt/schema version.
- Log every attempt in `AIRequestAttempt`; advisory artifacts in `AIAnalysis`.
- Global and per-user budgets; scheduled briefings off by default.

## Consequences

Positive:

- One place to enforce free-tier policy and privacy.
- Predictable failure behaviour and auditability.
- Model changes are configuration, not code.
- Phase 2 is removable.

Negative:

- Gateway adds abstraction and tests.
- Local counters are advisory and can drift from provider truth.
- Tiering may reduce quality for some tasks.

Mitigations: provider responses authoritative; conservative budgets; validation and fallback; recorded outputs for demo resilience.

## Alternatives

- Direct SDK calls in each feature: rejected (duplicated policy, no central quota control).
- LangChain/multi-agent framework: rejected (unnecessary, opaque, harder to audit).
- Paid provider fallback: explicitly forbidden.
