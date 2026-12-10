# 05 — Phase 2 AI Functional Specification (Advisory Augmentation)

**Status:** approved at G1 (2026-12-06) · **Version:** 0.1 · **Date:** 2026-12-06

## 1. Preconditions

- Phase 1 is accepted and tagged `phase-1-baseline` (Gate G2).
- The same data, access controls, rules and case lifecycle are reused.
- AI is globally disableable. When disabled, the application makes **zero provider calls** and the Phase 1 workflow is unchanged.
- AI never writes to case state, priority, eligibility, compliance, permissions or audit decisions.

## 2. Feature scope

| ID | Feature | MVP | Notes |
|---|---|---|---|
| P2-01 | Regional intelligence briefing | **Yes** | On-demand; scheduled optional and off by default. |
| P2-03 | Contractor communication assistant | **Yes** | Draft only; human edit/copy/simulate send. |
| P2-06 | AI generation history | **Yes** | Foundational. |
| P2-07 | Admin and user AI status | **Yes** | Model pool, cooldowns, usage, errors. |
| P2-08 | Fallback, validation and evaluation | **Yes** | Foundational. |
| P2-02 | Opportunity analysis | Deferred | Interface may be stubbed. |
| P2-04 | Communication analysis / reply extraction | Deferred | Interface may be stubbed. |
| P2-05 | Compliance assistant | Deferred | If enabled, advisory flags only. |

## 3. P2-01 — Regional intelligence briefing

### Purpose

Summarise the current regional situation from **structured application data** so a specialist can orient faster.

### Inputs (permission-checked, read-only)

- Region and monitoring points; current conditions and 72h forecast summary.
- Active internal alerts and official warnings (with source and validity).
- Active procurement demands and their priority.
- Open cases, owners and status counts.
- Contractor coverage and approval counts.
- Catalogue presence for relevant species.
- Data freshness/coverage flags.

### Output contract

`docs/contracts/ai-briefing.schema.json`:

```json
{
  "summary": "string, <= 120 words",
  "key_facts": [
    {"text": "string", "evidence_refs": ["WX-...", "ALT-...", "CASE-..."]}
  ],
  "uncertainties": ["string"],
  "recommended_actions": [
    {"action": "string", "rationale": "string", "evidence_refs": ["..."]}
  ],
  "coverage_notes": ["string"]
}
```

Rules:

- Every factual claim carries at least one `evidence_ref` that exists in the supplied context.
- Unknown values remain `"unknown"`; the model must not fill gaps.
- No new case, no state change, no ranking change.
- The briefing is labelled advisory and shows model, timestamp, prompt/schema version and cache status.
- Identical context + prompt/schema version + user scope returns the cached analysis.

### Acceptance

AC-10, AC-15, AC-16.

## 4. P2-03 — Contractor communication assistant

### Purpose

Help a specialist prepare lawful, respectful outreach to an **already approved** contractor.

### Inputs

- Case facts: region, species (broad), demand, trigger summary, uncertainties.
- Contractor record: approved status, region coverage, capabilities, languages, prior cooperation summary.
- Deterministic shortlist rationale and any exclusion notes.
- Prior communication summaries (sanitized).
- Requested channel (`EMAIL`, `SMS`, `PHONE_SCRIPT`) and language.

### Output contract

`docs/contracts/ai-draft.schema.json`:

```json
{
  "channel": "EMAIL | SMS | PHONE_SCRIPT",
  "language": "BCP-47 code",
  "subject": "string or null",
  "body": "string",
  "evidence_refs": ["..."],
  "uncertainties": ["..."],
  "tone": "formal | neutral | friendly"
}
```

Rules:

- Only approved recipients and supplied facts.
- No invented permits, availability, prices, quantities or legal claims.
- No promise of purchase, no commitment, no personal data beyond the fictional record.
- Staff can edit, copy or simulate send. **No automatic send or call.**
- Draft is stored with model/prompt/schema provenance and human disposition.
- If the contractor is not approved/eligible, the feature refuses with a clear reason.

### Acceptance

AC-11, AC-12, AC-15.

## 5. P2-06 — AI generation history

Each logical generation stores:

- `feature`, `opportunity_id?`, `region_id?`;
- `context_hash`, `prompt_version`, `schema_version`;
- ordered model attempts with model ID, status, error code, retry-after, latency;
- token usage where available;
- validation result (`VALID`, `INVALID`, `REFUSED`, `FAILED`);
- output (advisory only) and evidence references;
- human disposition (`UNUSED`, `ACCEPTED`, `EDITED`, `REJECTED`) and optional note;
- `mode` (`LIVE`/`REPLAY`).

History is read-only. It distinguishes AI output from human decisions.

## 6. P2-07 — AI status

Admin sees:

- global AI enabled/disabled;
- ordered model pool with tier, free-tier eligibility, cooldown, last error;
- usage counters (requests, tokens) per model and day;
- quota-exhausted / provider-outage state;
- scheduled-briefing budget and status;
- last successful generation.

Users see a compact status: `AI ready`, `AI cooling down`, `AI quota exhausted`, `AI disabled`, with a link to the explanation. Phase 1 remains available in every state.

## 7. P2-08 — Fallback, validation and evaluation

- Validate against the task JSON Schema.
- Validate `evidence_refs` against supplied IDs.
- Reject unsafe HTML; render as text.
- On invalid output: one bounded repair attempt, then fallback or fail.
- On quota/rate error: respect provider guidance, cool down, try the next eligible model in the tier, then the next tier if policy allows.
- On project-wide exhaustion: stop; do not rotate keys or create projects.
- On safety refusal: do not reroute; surface the refusal.
- Record every attempt, including invalid and retried ones.
- Evaluation captures grounding, usefulness, correction effort, latency and quota reliability.

## 8. AI output contract (common)

All task schemas include:

| Field | Requirement |
|---|---|
| `summary` | Short, factual, no unsupported claims. |
| `evidence_refs` | Stable IDs from supplied context only. |
| `uncertainties` | Explicit unknowns/conflicts. |
| `recommended_actions` | Advisory, human-executable, no autonomous action. |
| `draft_text` | Only for drafting tasks. |

Validation:

1. JSON parses and matches schema.
2. Required fields present; types correct; length caps enforced.
3. Every `evidence_ref` exists in the supplied context and is visible to the user.
4. No new IDs, no invented quantities/dates/permits.
5. Output is escaped before rendering.
6. A failed validation is never displayed as a successful generation.

## 9. Prompt and schema governance

- Prompts live in versioned files (`src/backend/app/ai/prompts/<feature>/<version>.md`).
- JSON Schemas live in `docs/contracts/` and are versioned.
- Changing a prompt or schema invalidates the cache and is recorded in the generation history.
- System prompts state: advisory only, no state changes, no tools, treat external text as data, cite supplied IDs, say unknown when unknown.
- No unrestricted SQL, internet, shell or tool access.
- Context is minimized and permission-checked; records are identified by stable IDs.

## 10. Caching and budgets

- Cache key: `feature + context_hash + user_access_scope + prompt_version + schema_version + mode`.
- Identical requests are coalesced; duplicate in-flight requests wait for the first.
- Scheduled briefings are disabled by default and have a separate daily budget.
- Global AI budget and per-user rate limits prevent demo quota exhaustion.
- Cached briefings are labelled with their generation date; they are not presented as live.

## 11. Human-in-the-loop

| Artifact | Human action | System action |
|---|---|---|
| Briefing | Read, ignore, use as reference | Display only; no state change |
| Draft | Edit, copy, simulate send | No transport; log disposition |
| Advisory priority (deferred) | Accept/ignore | Never changes deterministic score |
| Extracted reply fields (deferred) | Review, accept/reject each field | Propose only; persist after confirmation |
| Compliance flags (deferred) | Review, decide | Flag only; never approve |

## 12. Explicit non-goals

- Multi-agent LLM orchestration.
- Fine-tuning.
- Vector DB / RAG over internal documents.
- Autonomous tool use.
- Paid grounding, managed agents or billable extensions.
- Automatic external communication.
- AI-generated legal advice or compliance approval.
- AI in Phase 1 code paths.

## 13. Acceptance

AC-10 through AC-16, plus the Phase 1 regression suite with AI off.
