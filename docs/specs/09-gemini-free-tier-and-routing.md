# 09 — Gemini Free Tier and Model Routing

**Status:** approved at G1 (2026-12-06) · **Version:** 0.1 · **Date:** 2026-12-06

## 1. Hard constraints

- Provider: **Google Gemini Developer API** (Google AI Studio), official `google-genai` Python SDK.
- **Free tier only.** Billing disabled/unlinked. No paid fallback, no automatic upgrade, no other commercial AI provider.
- No credential rotation or extra projects to bypass quota. Multiple keys in one project do not increase quota.
- Keys are server-side environment only; never sent to the browser or committed.
- Free-tier input/output may be used to improve Google products. Only public, synthetic or fictional content is sent.
- Model IDs and limits are **configuration**, not code. No model is promised to remain free.

## 2. Verified model landscape (Dec 2026)

| Tier | Model | API ID | Free tier | Observed / configured limits | Notes |
|---|---|---|---|---|---|
| **EASY** | Gemma 4 31B | `gemma-4-31b-it` | Yes (free-only) | ~30 RPM, ~16K TPM, ~14.4K RPD (observed, not official) | 256K context but TPM binds; structured output undocumented; thinking on by default. |
| **EASY** | Gemma 4 26B A4B | `gemma-4-26b-a4b-it` | Yes (free-only) | Same class as 31B | Official name includes “A4B”; no plain `26b-it` ID. |
| **MID** | Gemini 3.5 Flash-Lite | `gemini-3.5-flash-lite` | Yes | ~15 RPM (owner-observed) | Preferred MID primary. |
| **MID** | Gemini 3.1 Flash-Lite | `gemini-3.1-flash-lite` | Yes | ~15 RPM | Shutdown scheduled 2027-05-07; fallback. |
| **MID** | Gemini 2.5 Flash-Lite | `gemini-2.5-flash-lite` | Yes, if account has access | ~15 RPM | Legacy; access limited to prior 2.5 users. |
| **HIGH** | Gemini 4 Hydrogen | `gemini-4-hydrogen` | Yes | ~5 RPM | High-end tasks only. |
| **HIGH** | Gemini 3.8 Flash | `gemini-3.8-flash` | Yes | ~5 RPM | 1M input / 64K output. |
| **HIGH** | Gemini 3.6 Flash | `gemini-3.6-flash` | Yes | ~5 RPM | Replacement for 3.5 Flash. |
| **HIGH** | Gemini 3 Flash (preview) | `gemini-3-flash-preview` | Yes (preview) | ~5 RPM | Preview; fallback only. |
| **AVOID** | Gemini 3.5 Flash | `gemini-3.5-flash` | Deprecated | — | Auto-routes to 3.6 Flash; do not configure. |

**Important:** Google no longer publishes per-model RPM/RPD/TPM for text models; values are project-specific and shown in AI Studio. The numbers above are owner-observed/operational assumptions, not contractual. Confirm in `aistudio.google.com/rate-limit` before enabling.

## 3. Tiering policy

| Tier | Use for | Prompt budget | Output cap | Why |
|---|---|---|---|---|
| **EASY** | Prose-only helpers: titles, one-record summaries, short rewording. Never JSON-schema tasks (D-28). | ≤ 8K input tokens, short system prompt | ≤ 1K | High RPM but 16K TPM; large prompts waste the binding quota. |
| **MID** | Regional briefing, standard drafts, summarisation, explanation of deterministic output | ≤ 24K input | ≤ 2K | 15 RPM; good quality/cost balance. |
| **HIGH** | Complex/long-context briefing, sensitive drafting, final fallback when MID is exhausted or output is invalid | ≤ 60K input | ≤ 4K | 5 RPM; reserve for high-value requests. |

Never use EASY for compliance conclusions, legal interpretation, final outreach or any schema-bound JSON task. Classification, extraction and normalization route to MID so invalid EASY output cannot reach the UI (D-28).

## 4. Task routing

| Task | Primary tier | Order within tier | Fallback |
|---|---|---|---|
| P2-01 regional briefing | HIGH | Hydrogen → 3.8 Flash → 3.6 Flash | MID then EASY only if policy allows and output is validated |
| P2-01 short region summary (optional) | MID | 3.5 Flash-Lite → 3.1 Flash-Lite → 2.5 Flash-Lite | EASY |
| P2-03 email/SMS/phone draft | MID | 3.5 Flash-Lite → 3.1 Flash-Lite → 2.5 Flash-Lite | HIGH for long/complex drafts |
| Easy prose-only helpers | EASY | Gemma 4 31B → Gemma 4 26B A4B | MID |
| Any JSON-schema task | MID | 3.5 Flash-Lite → 3.1 Flash-Lite → 2.5 Flash-Lite | HIGH |

Selection is **first healthy eligible model in the configured tier order**. Quality ranking beyond tiering is not required.

## 5. Request policy

| Parameter | Default | Notes |
|---|---|---|
| `max_concurrent_requests` | 1 per worker/gateway | Prevents quota spikes. |
| `max_model_attempts` | 3 | Distinct models, not infinite retries. |
| `request_deadline_seconds` | 45 | Hard cap across attempts. |
| `connect_timeout_seconds` | 5 | Per attempt. |
| `read_timeout_seconds` | 30 | Per attempt. |
| `max_input_tokens` | tier-specific | Conservative; truncate/minimize context, never silently. |
| `max_output_tokens` | tier-specific | Schema-aware. |
| `scheduled_generation_enabled` | false | No scheduled generation; briefings are on demand and persisted (D-29). |
| `allow_paid_fallback` | false | Must remain false. |
| `free_tier_only` | true | Must remain true. |

## 6. Error handling matrix

| Condition | Action | Cooldown / retry |
|---|---|---|
| `429` quota/rate | Read `Retry-After` or reset metadata; mark model cooling; try next eligible model in tier; then next tier if policy allows. | Respect header; else 60 s minimum. |
| `503` / transient `5xx` | Exponential backoff with jitter (1 s, 2 s, 4 s), bounded attempts; then fallback. | Circuit breaker after repeated failures. |
| Timeout | Cancel, record, fallback if deadline remains. | No blind immediate retry. |
| `404` model retired/unsupported | Disable model pending review; try next. | No retry of same model. |
| `401`/`403` credential/access | Stop; surface configuration error. Unless clearly model-specific, do not silently switch. | No retry loop. |
| `400` invalid request/schema | Fix the request; do not endlessly retry. | One repair attempt maximum for schema mismatch. |
| Safety refusal | Do not reroute; surface refusal. | None. |
| Invalid JSON/schema | One repair attempt on same model, then fallback. | Counts as an attempt. |
| Project-wide quota exhausted | Stop all AI; show unavailable; Phase 1 continues. | No key/project rotation. |

## 7. Structured output

- Use `response_mime_type="application/json"` + `response_json_schema` (GenerateContent) or the equivalent Interactions API `response_format`.
- Pydantic models generate schemas; store the schema version.
- Gemma 4 structured output is **not officially documented**; validate every response and fall back to MID on repeated invalid output.
- For Gemma 4, set `thinking_level="minimal"` for EASY tasks to avoid thought-token overhead.
- Never trust model output: parse, validate types, required fields, length caps and `evidence_refs`.

## 8. Caching and idempotency

- Cache key: `feature + context_hash + access_scope + prompt_version + schema_version + mode`.
- Coalesce identical in-flight requests.
- Cache only successful, validated outputs.
- TTL: briefing 30 min for live context; drafts 10 min or until case context changes; replay outputs are scenario-static.
- Cache hits are recorded and labelled.

## 9. Quota accounting

- Local counters are **advisory**; provider responses are authoritative.
- Count every attempt, including retries and invalid generations.
- Daily reset is midnight **Pacific time** (`America/Los_Angeles`).
- Limits are per project, not per key.
- Admin dashboard shows per-model and per-day usage, cooldowns and last error.
- Scheduled briefings have a separate daily budget and are off by default.

## 10. Configuration (illustrative)

```yaml
ai:
  enabled: false
  provider: gemini_developer_api
  free_tier_only: true
  max_model_attempts: 3
  max_concurrent_requests: 1
  request_deadline_seconds: 45
  scheduled_briefings_enabled: false
  allow_paid_fallback: false

  tiers:
    easy:
      models:
        - id: gemma-4-31b-it
          rpm: 30
          tpm: 16000
          rpd: 14400
          structured_output: validate
        - id: gemma-4-26b-a4b-it
          rpm: 30
          tpm: 16000
          rpd: 14400
          structured_output: validate
    mid:
      models:
        - id: gemini-3.5-flash-lite
          rpm: 15
        - id: gemini-3.1-flash-lite
          rpm: 15
        - id: gemini-2.5-flash-lite
          rpm: 15
          enabled: false   # enable only if the project has access
    high:
      models:
        - id: gemini-4-hydrogen
          rpm: 5
        - id: gemini-3.8-flash
          rpm: 5
        - id: gemini-3.6-flash
          rpm: 5
        - id: gemini-3-flash-preview
          rpm: 5
          enabled: false
```

The actual IDs and limits must be confirmed in AI Studio and updated without code changes.

## 11. Free-tier confirmation checklist

- [ ] Dedicated Google Cloud project for the demo.
- [ ] Billing disabled/unlinked.
- [ ] Gemini API enabled.
- [ ] Model IDs visible in AI Studio and resolvable via `models.get`.
- [ ] Rate limits recorded from `aistudio.google.com/rate-limit`.
- [ ] A smoke test per enabled model with a synthetic prompt and schema.
- [ ] Confirmation that no paid tier is reachable.
- [ ] Owner sign-off recorded in the deployment checklist.

## 12. Privacy and data handling

- Send only synthetic/fictional contractor data and broad public facts.
- Do not send real personal data, proprietary documents, exact sensitive locations or secrets.
- Redact/minimize before sending; keep evidence references as IDs, not full documents.
- Record model, prompt/schema version, token usage and latency; never log the key.
- Free-tier data may be reviewed by the provider; this is a documented demo limitation.

## 13. Open decisions

- Final enabled model list and order after AI Studio verification.
- Whether 2.5 Flash-Lite access exists for this project.
- Whether Gemma 4 structured output is reliable enough for EASY tasks; otherwise EASY is limited to plain-text/JSON repair or dropped.
- Exact daily application budgets.
- Whether scheduled briefings are demonstrated at all.
