---
name: Gemini Gateway
description: Implement or review the Phase 2 Gemini free-tier gateway — model tiers, quotas, routing, fallback, structured output, caching and logging.
---

# Gemini Gateway

Use this skill for T2-01..T2-06 and any AI change. Phase 2 only; never import into Phase 1.

## Hard rules

- Gemini Developer API free tier only; billing disabled.
- No paid fallback, no key rotation, no extra projects to bypass quota.
- One in-flight request per worker; max 3 model attempts; 45 s deadline.
- AI never changes case state, priority, eligibility, compliance or permissions.
- Validate every output against JSON Schema and evidence IDs.
- Never send real personal data, proprietary documents, secrets or exact sensitive locations.

## Tiers

| Tier | Models (config order) | Use |
|---|---|---|
| EASY | `gemma-4-31b-it`, `gemma-4-26b-a4b-it` | Short classification/extraction/formatting; ≤8K input; ~16K TPM binds. |
| MID | `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-2.5-flash-lite` (if access) | Briefings, drafts, summaries; ~15 RPM. |
| HIGH | `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3-flash-preview` | Complex/long context, final fallback; ~5 RPM. |

Do **not** configure `gemini-3.5-flash` (deprecated, routes to 3.6). Observed limits are project-specific; confirm in AI Studio. Never hardcode a promise that a model is free.

## Routing

1. Select the first healthy eligible model in the tier order.
2. On 429: respect `Retry-After`/reset metadata; cool down; try next in tier; then next tier if policy allows.
3. On 5xx/timeout: exponential backoff with jitter (1/2/4 s), bounded; then fallback.
4. On 404: disable model pending review.
5. On 401/403: stop; surface config error; no silent switch.
6. On 400/schema invalid: one repair attempt, then fallback.
7. On safety refusal: do not reroute; surface it.
8. Project-wide exhaustion: stop; show unavailable; Phase 1 continues.

## Structured output

- `response_mime_type="application/json"` + `response_json_schema` (GenerateContent), or `response_format` (Interactions).
- Pydantic → JSON Schema; store `schema_version`.
- Gemma 4 structured output is undocumented: validate and fall back to MID on repeated invalid output.
- Gemma 4: `thinking_level="minimal"` for EASY tasks.
- Reject unknown evidence refs, new IDs, invalid types and over-length text.

## Caching

- Key: `feature + context_hash + access_scope + prompt_version + schema_version + mode`.
- Coalesce identical in-flight requests.
- Cache only successful, validated outputs.
- TTL: briefing 30 min; draft 10 min or until context changes.
- Label cache hits and generation date.

## Logging

- `AIAnalysis`: feature, context hash, prompt/schema version, model, status, output, evidence refs, tokens, latency, disposition, mode.
- `AIRequestAttempt`: every attempt, model, error code, retry-after, timestamps.
- Never log the key, full prompts with personal data, or raw documents.

## Testing

- AI off → zero provider calls.
- 429 → cooldown + fallback + both attempts logged.
- All exhausted → no paid/rotation; unavailable state; Phase 1 works.
- Invalid JSON/unknown evidence ID → rejected/flagged.
- Safety refusal → not rerouted.
- Cache hit does not call the provider.

## Do not

- Use LangChain/multi-agent orchestration.
- Add RAG/vector DB or fine-tuning.
- Give the model tools, SQL, shell or internet access.
- Auto-send drafts or change state from AI output.
