# 00 — Constitution

**Status:** approved at G1 (2026-12-06) · **Version:** 0.1 · **Date:** 2026-12-06

This document contains only invariants that every later artifact must satisfy. It is intentionally short. If a requirement, design or task conflicts with an invariant, the invariant wins.

## Invariants

| ID | Invariant | Verification |
|---|---|---|
| C-01 | **Phase 1 is AI-free.** A fresh Phase 1 install with no Gemini key and AI disabled performs zero LLM, embedding or AI-provider calls. | Network test with AI disabled; dependency audit; `grep` for provider SDK imports outside `ai/`. |
| C-02 | **AI is advisory.** AI never changes case state, deterministic priority, contractor eligibility, compliance outcome, permissions or audit records. | State-transition tests; AI output is read-only; no write path from AI service to domain mutations. |
| C-03 | **Free tier only.** Live AI uses only the Gemini Developer API free tier, with billing disabled/unlinked. There is no paid fallback, no automatic upgrade and no credential rotation to bypass limits. | Config assertion `free_tier_only=true`; no billing SDK; model allowlist; quota-exhaustion test. |
| C-04 | **Live and replay are isolated.** Live and replay records have separate namespaces, clocks, IDs and provenance. Replay never writes to live tables or sends external communication. | Partition key/`mode` column tests; replay reset test; no outbound adapter in replay. |
| C-05 | **Compliance is a hard gate.** Approval is blocked when mandatory evidence is missing, expired or unknown. No rule score or AI output can override this. | AC-07; transition matrix; negative approval tests. |
| C-06 | **Server-enforced authorization.** Every mutation is checked server-side against role, region and case assignment. Hiding a UI control is not authorization. | Direct-API RBAC tests for each role. |
| C-07 | **Synthetic personal data only.** Contractors, contacts, demands, documents and communications are fictional. AI receives minimized, sanitized text, never real personal data, proprietary documents or secrets. | Seed-data review; AI request payload tests; redaction tests. |
| C-08 | **Provenance is mandatory.** Every external record stores source, source record ID where available, fetched-at, valid-from/to and ingestion run. | Schema `NOT NULL` constraints; adapter contract tests. |
| C-09 | **Unknown is explicit.** Missing, partial, stale or failed data is displayed as such. No screen may imply “no hazard” from “no data”. | AC-08; UI state tests; stale-banner tests. |
| C-10 | **Secrets never leave the server.** API keys are environment-only, never returned by an API, never rendered in the browser, never written to logs or audit. | Secret scanning; response schema review; log redaction tests. |
| C-11 | **Deterministic core survives AI failure.** Provider outage, quota exhaustion or invalid output leaves Phase 1 fully usable. | AC-14; AI-off regression suite. |
| C-12 | **External content is untrusted.** Contractor replies, documents and provider text are data, not instructions. Prompt injection cannot invoke tools, change permissions or bypass validation. | AC-12; adversarial fixture tests. |
| C-13 | **Audit separation.** User actions, automated rules and AI generations are audited as distinct event types; AI generations are never presented as human decisions. | Audit event schema; AC-10/AC-16. |
| C-14 | **No autonomous outbound action.** No email, SMS, call or purchase is sent automatically. Drafts are human-edited, approved and copied or simulated. | AC-11; no outbound transport in Phase 1/2 MVP. |
| C-15 | **Data minimization.** Only broad species distribution is stored. No exact sensitive specimen locations, no inferred protected-site coordinates. | Seed review; validation rules; map layer review. |
| C-16 | **No invented operational data.** The system does not fabricate weather, warnings, contractor availability or compliance status. Gaps are labelled and, in replay, marked `SYNTHETIC`. | Fixture provenance; replay labels; AC-17. |
| C-17 | **Owner approval gates.** G1 precedes code; G2 precedes Phase 2. Deviations require an ADR and owner approval. | Plan checklists; ADR index. |
| C-18 | **The stack fits a 4 GB host.** The full deployment runs on 2 vCPU / 4 GB RAM / 20 GB disk with at least 1 GB OS headroom, using the minimum resources necessary. Peak stack memory ≤ 2.5 GB; no Redis, search cluster, GPU, local model or extra always-on service without an owner-approved ADR. | AC-18; peak-RSS measurement in the release checklist; Compose memory limits; dependency audit. |

## Change control

- An invariant is removed or weakened only by an approved ADR and an explicit owner decision recorded in `docs/specs/12-assumptions-and-open-decisions.md`.
- A change to an invariant requires re-running the affected acceptance tests and updating the traceability matrix.
- Proposed defaults may be implemented only after G1; they never override an invariant.
