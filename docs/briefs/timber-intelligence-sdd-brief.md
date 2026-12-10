# Timber Intelligence Platform — SDD project brief

**Version:** 0.1 | **Date:** 2026-12-06 | **Status:** agreed business direction; technical details proposed for specification

**Audience:** OpenCode / software development agents and the student project team.

## 0. Instructions for OpenCode

Use this brief as the source of business intent for Specification-Driven Development (SDD). The immediate deliverable is the SDD foundation, not application code. Inspect the repository and existing SDD conventions first; preserve existing files and use an established spec framework if present. Otherwise create the Markdown specification structure in section 12. Do not silently expand scope or treat suggested implementation details as confirmed business decisions. Record assumptions, alternatives, risks and open decisions. Assign stable requirement IDs, link requirements to acceptance scenarios, and separate Phase 1 from Phase 2. Produce an implementation plan and dependency-ordered tasks after the specifications. Wait for project-owner approval before implementing application features. Do not require design documentation for the academic submission: the technical specs are for engineering purposes; the academic focus is organizational analysis and decisions.

## 1. Business context and problem

The fictional company produces high-end interiors/furnishings for luxury yachts, mansions and other premium properties. Its centralized acquisition department sources specialist materials, including uncommon timber. Local contractors/agents investigate potential lawful supply in their territories. Staff periodically inspect weather warnings and forecasts because storms can result in potentially recoverable timber, subject to ownership, salvage permissions, conservation and trade laws. Manual monitoring is fragmented, inconsistent, time-consuming and difficult to scale. A weather event is only an investigation lead; it does not establish that any timber is available or legally eligible for purchase.

### Objectives

- Centralize regional intelligence, timber records, demand and contractor information.
- Reduce manual monitoring by automating routine, deterministic work.
- Give staff a 72-hour weather outlook, official warnings where supported, and a regional map.
- Identify, prioritize and track potential lawful sourcing cases, with human accountability.
- Compare the incremental value of AI against an already functional automated system, not just against the current manual process.
- Deliver a working live student demo using real weather data and safe, curated datasets; retain reproducible fictional scenarios for presentation day.

### Three comparison states

| State | Description |
|---|---|
| AS-IS | Existing manual process: staff independently check weather, species information and contractors. |
| TO-BE A / Phase 1 | Full deterministic digital platform; credible alternative to adopting AI. |
| TO-BE B / Phase 2 | Same platform and workflows, augmented by optional generative AI. |

Both TO-BE variants must remain available in the final demo. Phase 2 must not replace or artificially weaken Phase 1. The expected benefit of AI is a hypothesis, not a predetermined conclusion.

## 2. Scope and actors

One fictional company, English UI, global hierarchy with selected monitored regions (not exhaustive worldwide coverage). Target demo dataset: 12–24 operational regions, ~100 representative weather monitoring points, 20–30 timber species, 40–50 fictional contractors; these are sizing defaults rather than mandatory counts. Use real botanical references and regulatory source links where practicable, broad distribution only, and fictional contacts, demands, communications, documents and transaction records. All sensitive or restricted sourcing examples should be fictional or aggregated; no exact wild-tree locations or sensitive habitat targeting.

Roles:

| Role | Responsibilities |
|---|---|
| Administrator | Maintain users, regions, catalogue, thresholds, integrations and AI model settings; inspect health and quotas. |
| Acquisition specialist | Monitor alerts, manage contractors and demands, investigate cases, communicate manually, record evidence and decisions. |
| Acquisition manager | Review cases, approve/reject further procurement, oversee workload and reports; compliance review may be assigned to an authorized manager in the demo. |

Authorization is server-enforced. Assign cases and regional responsibilities; support global oversight. Avoid introducing extra organizational roles without a business reason. No supplier portal in MVP.

Scope ends at approval or rejection of further procurement and recording the outcome. No real purchase orders, payments, shipping, ERP integration or automated external communications. Simulated outbound communication only. Manual call notes are in scope; telephony/voice calling is not.

## 3. Shared business rules and workflow

- BR-01: Distinguish forecast-derived internal alert, official meteorological warning, observed environmental event, contractor-reported availability and verified legal eligibility. No state implies the next.
- BR-02: Regional presence of a species is not commercial availability. Unknown or stale data is explicitly marked. Do not expose exact sensitive specimen locations or infer them from occurrence records.
- BR-03: Only approved, active contractors with suitable regional coverage and relevant verified qualifications may enter the suggested shortlist; restricted material requires additional authorized review. Contractor matching must not override legal constraints.
- BR-04: Active procurement demand determines relevance; a weather event without matching demand may remain visible without automatically creating a case. Manual investigation is permitted with a recorded reason.
- BR-05: Severe weather may warrant a preliminary investigation case but never confirms salvage or permission to enter protected sites. Outreach concerns lawful, documented supply after safe conditions are established.
- BR-06: Mandatory human compliance review and evidence of ownership, applicable salvage/harvest permits, origin, species identification and trade/import/export permissions as relevant. Missing, expired or unknown evidence blocks approval; no AI override. Regulatory references are informational and jurisdiction/date dependent.
- BR-07: Deduplicate recurring warning updates and case generation. Preserve changes and original source provenance. Withdrawn or expired warnings update the linked case, but do not erase investigation history.
- BR-08: External data failure, partial coverage and stale data must be visible; no data is not equivalent to no hazard.
- BR-09: Audit user actions, automated rules and AI generations separately. No silent modification of approved evidence or decisions.
- BR-10: Live and replay records remain isolated, clearly marked and never produce real external communications.

Case lifecycle (proposed):

`DETECTED → UNDER_REVIEW → CONTRACTOR_CONTACTED → AVAILABILITY_REPORTED → COMPLIANCE_REVIEW → APPROVED → CLOSED`

Allow rejection, dismissal, expiry, unavailability and return for missing evidence where appropriate. Record closure reason, actor and timestamp. Availability reported is a claim until reviewed; approval is authorization to proceed, not proof a purchase has taken place. Define a transition matrix, mandatory fields and authorization in the SDD. Warning status and case status are independent.

## 4. Phase 1 — Digital platform without AI

Phase 1 must function without any LLM package, API key, account, model request, semantic embedding, AI-generated content or dependency on Phase 2. Maximize normal automation. Manual communication and manual judgment are supported, but no suggested email/SMS/phone scripts, AI analysis or natural-language generation in this phase. Fixed system notifications, status labels and rule explanations are allowed; they are not generated external correspondence.

| ID | Functional requirement |
|---|---|
| P1-01 | Dashboard: global and regional KPIs, active alerts, pending investigations, recent activity, feed freshness and filters. |
| P1-02 | Configurable hierarchical regions (e.g. Europe, Americas, Africa, Asia-Pacific → subregions → country/operational territory); many-to-many contractor/species coverage. |
| P1-03 | Interactive map: region polygons, weather monitoring points, alert areas where available, broad catalogue presence, contractor coverage, cases; switchable layers; time selector now / +24h / +48h / +72h; region drill-down. |
| P1-04 | Scheduled ingestion of weather forecasts with current conditions and 72-hour outlook; retain timestamps, units, source, monitoring point, forecast validity and ingestion status; manual refresh with rate controls. |
| P1-05 | Ingest official warnings for at least one supported geography when feasible (e.g. Europe or US); normalize severity/type/validity/source ID; update, cancel, expire and deduplicate alerts. Clearly show coverage limits. |
| P1-06 | Rule-based alerts from forecast wind/gust and precipitation/weather code thresholds, configurable per region; use documented illustrative thresholds, not claims of damage or official warnings. Merge related intervals and handle revised forecasts. |
| P1-07 | Timber catalogue: scientific/commercial names, description, intended use, broad distribution and evidence, conservation/trade reference, last reviewed date; separate catalogue presence, supply and legal eligibility. CRUD, filters and import of curated data. |
| P1-08 | Contractor CRM: fictional organization/contact records, languages, coverage, specializations, approval/qualification status, capabilities, cooperation history and contact methods. Search/filter; record contact attempts and replies manually. |
| P1-09 | Procurement demands: material/species, intended use, priority, quantity/unit if relevant, target date and status; CRUD and active-demand filtering. |
| P1-10 | Deterministic correlation: relevant event + monitored region + active demand + broad lawful supply context; create/update a preliminary investigation case only once per business key. Explain matching rules and display source records. |
| P1-11 | Rule-based case priority (configurable severity, urgency, business demand priority, data freshness); show components, missing data and rationale. Legal restrictions are hard gates for further procurement, not a score to be outweighed. |
| P1-12 | Deterministic approved-contractor shortlist using region, capability, qualifications and language; explain ranking and exclusion. No AI needed. No automatic outreach. |
| P1-13 | Case work queue: assignment, filtering, transition controls, notes, manual contact logging, evidence attachments/metadata, structured compliance checklist, manager approval/rejection and reason. |
| P1-14 | In-app notifications for new/changed alerts, assigned cases, stale data and deadlines; deduplicated and configurable. No external automated messages. |
| P1-15 | Admin: region/catalogue management, threshold settings, monitoring schedule, integration status, job run history and audit trail. |
| P1-16 | Live and deterministic replay modes: seeded scenario clock, predefined forecasts/warnings, contractors, demand, replies and evidence; reset and rerun independently of live feeds. |
| P1-17 | Authentication, role permissions, input validation, audit, data-source health and reporting/export of case history and evaluation measurements. |

Weather UI must not pretend that sampled point forecasts are a live radar image or a continuous weather field. MVP can render colored point symbols/region summaries and provider warning polygons. An optional gridded overlay requires a suitable source and attribution. Show current vs forecast vs observed with labels; UTC persistence and explicit time zone display.

Proposed refresh: every 3 hours for forecasts, official warnings more frequently (e.g. 15–30 minutes) subject to provider terms and quota. Batch coordinates if supported. Use idempotent jobs, bounded retries, timeouts, last-good cache, stale indicators and scheduler locking. Avoid per-browser external API calls. Keep the 72-hour forecast rolling from the selected reference time. No weather forecasting ML of our own.

## 5. Phase 2 — AI augmentation

Start only after Phase 1 is independently accepted and tagged. Reuse its data, access controls, rules and case lifecycle. The final application provides a clear AI enable/disable switch (admin global, plus comparison view as appropriate); AI-off mode must make zero provider calls. Use the same UI/workflow baseline. Regional specialization is scoped application context, not separate deployments or trained models.

| ID | Functional requirement |
|---|---|
| P2-01 | Regional intelligence analyst: summarize current warnings, relevant demand, open cases, contractor coverage and uncertainties using structured application data. On-demand and optional scheduled briefing; cache identical context. |
| P2-02 | Opportunity analysis: explain Phase 1 ranking in context, suggest next investigation actions and flag inconsistencies/missing facts. May propose an advisory priority, separately labelled; never change deterministic score or eligibility automatically. |
| P2-03 | Contractor assistant: explain the deterministic shortlist, suggest a communication approach and draft an email, SMS/message or phone conversation script in the preferred language. Use only approved recipients and supplied facts; staff edit/approve/copy or simulate send. No automatic sends or calls. |
| P2-04 | Communication analysis: summarize pasted/seeded fictional replies and extract proposed structured facts (availability claim, quantity, dates, requested documents, uncertainty); staff review before any record update. |
| P2-05 | Compliance assistant: flag missing or conflicting evidence from the configured checklist and supplied text; no legal opinion as final authority, permit issuance or compliance approval. |
| P2-06 | AI generation history: feature, scoped case/region, source references, model, prompt/schema version, timestamp, status, token usage where available, latency and human disposition. |
| P2-07 | Admin and user status: free-tier model pool, availability/cooldowns, usage counters, last error, AI disabled/exhausted states; deterministic functions remain available. |
| P2-08 | Model fallback and output validation per section 6; evaluation of grounding, usefulness, time saved, manual correction and quota reliability. |

Initial priorities: P2-01 and P2-03 first, then P2-02 and P2-04/05 as time allows. P2-06–08 are foundational for any live AI use. One model gateway and task-specific prompts/services are sufficient; no multi-agent orchestration, fine-tuning, vector DB or RAG required for initial structured use cases. Optional later retrieval for approved internal documents is not MVP scope. Do not give the LLM unrestricted SQL, internet or shell access. Context comes from permission-checked, read-only application services; minimize payload and identify records with stable IDs.

### AI output contract (illustrative)

Define per-task JSON schemas. Common fields: summary, evidence_refs (IDs), uncertainties, recommended_actions, draft_text (when relevant). All facts and evidence IDs must be checked against supplied context; unknown values remain unknown. Validate output type, required fields and referential integrity; escape untrusted output before rendering. Treat contractor replies and external content as untrusted data, not instructions. Prompt wording cannot replace server-enforced permissions, approval gates or data validation. AI quality is not a model selection priority, but valid structured output and clearly labelled advisory content are minimum engineering requirements.

## 6. Google Gemini Developer API — free tier only

Hard constraint: live AI features use Google AI Studio / Gemini Developer API free tier. No paid models, no paid fallback, no automatic upgrade, no other commercial AI provider. A dedicated free-tier Google project with billing disabled/unlinked is required for the demo. Never expose API keys to the browser or commit them. Use official Google Gen AI SDK where compatible and server-side environment configuration.

Google quotas depend on model and project; RPM, TPM, RPD and other constraints can apply. Multiple keys in the same project do not increase its quota. Daily request limits generally reset at midnight Pacific time. The actual usable model list and limits must be confirmed in Google AI Studio by the project owner. Do not create projects/keys to bypass provider limits. Free-tier input/output may be used for provider product improvement under applicable terms; use only public non-sensitive or synthetic information. Do not submit actual contractor personal data, proprietary documents or secrets.

### Model pool and routing

- Admin-configured ordered allowlist of text models explicitly eligible for zero-cost generation and the required structured output functionality in the project's current tier. Start with at least two eligible models if available. Model IDs and limits must be configurable without code changes; do not hardcode a promise that any model remains free.
- Suggested order: lightweight/fast free model first, another eligible free model second, remaining eligible models next. Quality ranking is not required. Current candidates must be checked against official pricing, supported capabilities and project availability before enabling.
- On each request, select the first eligible healthy model not in cooldown and not known to be over budget. Local estimates are advisory; provider responses are authoritative. Never assume every quota is independent across models.
- On model-specific 429 quota/rate error, respect Retry-After or available reset metadata, mark model unavailable temporarily and try another eligible model if policy permits. If project-wide quota is exhausted, stop; do not rotate credentials. On 503/transient 5xx/timeout, use bounded exponential backoff with jitter or fail over after bounded attempts. On 404/model retired or unsupported capability, disable that model pending review; on 401/403 credential/access error, stop and surface config issue unless explicitly model-specific. Invalid request/schema errors must be fixed, not endlessly retried. Do not route around safety refusals.
- Default proposed limits: one live request in flight per app worker/gateway, up to three distinct model attempts per logical request (configurable), bounded overall deadline (e.g. 30–60 seconds), conservative prompt/output token caps. Coordinate quotas and cooldowns across workers if applicable; circuit breaker for recurring provider outages.
- All calls including retries and invalid generations count in usage logs. Prevent duplicate requests with idempotency/request coalescing; cache completed analysis by task, context hash, user access scope and prompt/schema version. Scheduled briefings have a separate configurable application budget; do not consume all demo quota in background tasks.
- When no free model remains, display AI unavailable/quota exhausted and continue using Phase 1; optional cached briefing marked with its date; no fabricated live AI output. Replay mode may provide clearly labelled recorded/synthetic AI outputs for presentation and testing, never indistinguishable from live generation.

Suggested config (illustrative, not final SDK contract):

```yaml
ai:
  enabled: false
  provider: gemini_developer_api
  free_tier_only: true
  models: [] # Explicitly approved current model IDs, ordered by preference
  max_model_attempts: 3
  max_concurrent_requests: 1
  request_deadline_seconds: 45
  scheduled_briefings_enabled: false
  allow_paid_fallback: false
```

No paid grounding tools, managed agents or other billable extensions. Application can use ordinary external weather/species APIs independently of the LLM. Application-level budgets and no billing are safeguards; local counters alone cannot guarantee provider charges. If billing status cannot be verified automatically, require setup confirmation in admin/deployment checklist and default to AI disabled.

## 7. Data model outline

Use a relational domain model. The exact columns, keys, constraints, migrations, retention rules and state transition schema are SDD deliverables.

| Entity | Key responsibilities |
|---|---|
| Region / MonitoringPoint | Hierarchy, broad geometry, representative points, time zone, active flag. |
| TimberSpecies / SpeciesDistribution | Names and metadata, many-to-many broad region relationships with provenance. |
| RegulatoryRestriction | Jurisdiction, scope, source, date reviewed, applicability/unknown status. |
| Contractor / ContractorRegion / ContractorCapability | Coverage, qualification, active/approval status, fictional contact details. |
| ProcurementDemand | Material, priority, timing, quantities, active status. |
| WeatherForecast / WeatherAlert / IngestionRun | Provider ID, time validity, source, values, severity, type, ingestion and update status. |
| AcquisitionOpportunity / OpportunityAlert / OpportunityDemand | Case lifecycle, owner, linked events/demand, dedup key, deterministic priority and reasons. |
| Communication / Document / ComplianceReview | Manual contact and reply history, evidence, approval checklist, human decision. |
| Notification / User / Role / AuditLog | Work queue, identity, authorization and history. |
| AIAnalysis / AIRequestAttempt / AIModelState (Phase 2) | Advisory artifacts, provenance, usage, errors, cooldown and model routing state. |

Every external record needs source and timestamps; distinguish synthetic/replay records from live records. Store only broad species distribution, not raw exact sensitive occurrence locations. Keep original warning identifiers where providers offer them. Do not persist secrets in business or audit logs.

## 8. Integrations and data sourcing

| Source | Intended use | Scope |
|---|---|---|
| [Open-Meteo](https://open-meteo.com/en/docs) | Current and hourly forecasts, including wind, gusts and precipitation | Primary Phase 1 live feed; non-commercial demo under applicable terms; verify request accounting and limits. |
| [MeteoAlarm](https://www.meteoalarm.org/) / [EDR endpoint](https://api.meteoalarm.org/edr/v1?f=html) | Official European warnings | Preferred first official-warning adapter if accessible and permitted; otherwise consider NWS and clearly document coverage. |
| [US NWS](https://www.weather.gov/documentation/services-web-alerts) | US official warnings | Alternative/optional adapter. |
| [GDACS](https://www.gdacs.org/) | Global major disaster events | Optional later integration, not required for MVP. |
| [Kew POWO](https://powo.science.kew.org/) | Botanical names and broad native distribution | Curated seed records with references; no scraping assumption. |
| [GBIF](https://techdocs.gbif.org/en/openapi/) | Broad occurrence evidence | Optional curated aggregation; respect licensing and sensitivity. No exact protected-specimen coordinates in app. |
| [Species+ / CITES](https://speciesplus.net/) | Trade restriction references | Curated and reviewed data with source dates; API access/terms to verify; no implied automatic legal verification. |
| [MapLibre GL JS](https://maplibre.org/maplibre-gl-js/docs/) | Map rendering | Use a separate appropriately licensed basemap or locally hosted vector data; attribution and quota required. |
| [Google Gemini Developer API](https://ai.google.dev/gemini-api/docs) | Generative AI | Phase 2 only, free tier, approved models. |

Provider-specific details must be validated before implementation: license/attribution, authentication, rate limits, geography, terms, formats and available fields. No dependence on a paid weather or mapping provider for demo operation. If an official warning adapter cannot be integrated within access/time constraints, use clearly labelled replay fixtures as a documented limitation; never present internal threshold alerts as official warnings. Adapters should expose normalized types and support test fixtures. Use checked-in small synthetic datasets for deterministic tests; document licensing for any redistributed real data.

## 9. UI / UX direction

Proposed desktop-first navigation: Dashboard, Regions/Map, Alerts, Opportunities, Contractors, Timber catalogue, Procurement demands, Administration; Phase 2 adds AI briefings and contextual assistance panels rather than a separate replacement workflow. Provide responsive layout, readable map legend and list alternatives for map information.

- Dashboard: counts, severity/freshness, work queue, region summary and notifications.
- Map: layer toggles, time selector, hover/selection, region details drawer, forecast trend and source labels.
- Regional view: weather, alerts, relevant demand, catalogue, contractor directory, case history, optional AI briefing.
- Opportunity detail: evidence, rule explanation, shortlist, communication timeline, checklist, approval history; Phase 2 contextual action buttons for analysis, drafts and reply extraction.
- Administration: CRUD, import validation, thresholds, integration health, audit, user roles; model config and quota overview in Phase 2.
- Comparison mode: prominently label AI OFF / AI ON, plus LIVE / REPLAY separately. Do not mix recorded AI with live outputs; display actual model and source references where available.
- Show loading, empty, error, partial coverage and stale states; no silent failure or invented data. Confirm consequential actions and show success only after persistence. Provide keyboard navigation and meaningful map alternatives.

## 10. Proposed technical direction and non-functional requirements

Technology choices are defaults for OpenCode to confirm against the existing repository. Prefer a modular monolith; avoid unnecessary distributed infrastructure. Candidate stack: React + TypeScript + Vite; Tailwind/shadcn UI; MapLibre; Python FastAPI, SQLAlchemy and Alembic; PostgreSQL + PostGIS; separate single-instance scheduler/worker using APScheduler or an equivalent simple mechanism; Docker Compose and Caddy for deployment; Pytest and Playwright. One small VPS (roughly 2–4 vCPU, 4–8 GB RAM) is a starting assumption to validate, not a measured capacity guarantee. No local model hosting/GPU required. Existing repository stack takes precedence if suitable; document deviations via ADRs.

- NFR-01: Maintainability: independent domain, persistence, weather adapters, scheduler, UI and Phase 2 AI module boundaries. AI integration must be removable/disabled without regression. Version API contracts and migrations.
- NFR-02: Reliability: transactional state transitions, idempotent jobs, bounded external retries, stale-data fallback and explicit health; ingestion failure must not block core screens.
- NFR-03: Security: server-side RBAC, secure authentication/session handling, HTTPS in deployment, environment-only secrets, input/file upload validation, reasonable rate limiting, least privilege and dependency checks. No external actions from LLM output. Treat external content as untrusted. Use seeded fake users and safe passwords/configuration for demo; never expose admin publicly without authentication.
- NFR-04: Privacy/compliance: synthetic personal/contract data, only broad botanical locations, source attribution and documented retention. Do not claim real compliance certification. Restrict uploaded evidence access; AI receives minimized sanitized text, not arbitrary attachments.
- NFR-05: Performance: target typical core queries and region screens within 2 seconds on demo data (excluding external calls and cold starts), asynchronous jobs for expensive requests, AI status/loading with bounded deadlines. Measure instead of claiming guarantees.
- NFR-06: Observability: structured logs, integration freshness, job counts, error metrics, request IDs, audit and AI usage per logical generation/attempt. Do not log secrets or raw sensitive content.
- NFR-07: Reproducibility: documented local startup, environment template, migrations, seeds, mock external adapters, automated tests and independent resettable scenarios. Provide a Docker Compose deployment guide and backup/restore procedure.
- NFR-08: Cost: zero paid AI API calls; prefer free permitted data and mapping sources. VPS/hosting is separate; document any nonzero external cost and require approval before use.

## 11. Acceptance criteria, demonstration and business evaluation

OpenCode must expand these into Given/When/Then tests and link to requirement IDs. Use deterministic fixtures and a controllable clock for integration tests. Live provider smoke tests are optional/manual and must not run by default in CI or consume unpredictable quotas.

| ID | Scenario / expected outcome |
|---|---|
| AC-01 | P1: fresh install, no Gemini key/AI disabled; all core screens, scheduled jobs and case workflows operate with zero LLM calls. |
| AC-02 | P1: ingest current/72h weather; switch map forecast time and region, see correct timestamp and source; no data clearly indicated. |
| AC-03 | P1: threshold crossed; internal alert appears, linked to region, relevant active demand and preliminary case; repeated ingestion creates no duplicates; official warning visually distinct. |
| AC-04 | P1: revised/cancelled or expired warning; current status updates, prior history remains, existing case is not silently deleted. |
| AC-05 | P1: deterministic priority and approved contractor shortlist are reproducible; unapproved/ineligible contractor excluded and reasoning visible. |
| AC-06 | P1: no demand match means no automatic case; authorized manual investigation with recorded reason works. |
| AC-07 | P1: case proceeds through manual contact log and reported availability; missing mandatory evidence blocks approval; authorized human records reviewed evidence and decision; audit captures all changes. |
| AC-08 | P1: weather provider outage; last-good forecast displayed as stale, health warns user, CRM and cases still work; no false all-clear. |
| AC-09 | P1: unauthorized role cannot change restricted settings or approve cases, including via direct API calls; live/replay data stays isolated. |
| AC-10 | P2: AI on; regional briefing references supplied data and acknowledges unknowns; no changes to case state or ranking. |
| AC-11 | P2: draft email/message/phone script for approved partner; employee can edit/copy/simulate; no outbound delivery or autonomous call. |
| AC-12 | P2: reply extraction proposes fields; only accepted values are persisted after human confirmation; injected instructions in reply cannot invoke tools or change permissions. |
| AC-13 | P2: mock primary model 429, next eligible model succeeds; selected model and both attempts logged; provider retry instructions respected. |
| AC-14 | P2: all models exhausted or project-wide limit hit; no paid or credential-rotation fallback; clear unavailable state, Phase 1 continues. |
| AC-15 | P2: invalid AI output/source ID rejected or safely flagged; compliance cannot be bypassed; safety refusal not rerouted; model errors bounded. |
| AC-16 | P2: switch AI off; no further live inference or background briefings; historical AI artifacts remain labelled; baseline workflow stays intact. |
| AC-17 | Both: replay scenario reset yields identical baseline alerts and rules; live/synthetic data and recorded/live AI distinguishable. |

### Presentation flow

1. Show AS-IS business process and pain points; clarify lawful sourcing and employee responsibilities.
2. Show real weather data from selected regions and the 72-hour forecast map, plus data freshness/coverage.
3. Switch to a seeded replay scenario (fictional storm-related report and approved, lawful reclaimed/salvaged material investigation). Show deterministic alert, demand correlation, case creation and contractor shortlist.
4. As Phase 1, manually investigate, log simulated contact, review submitted evidence, demonstrate an approval block for missing documentation, then resolve or reject case as appropriate.
5. Reset to identical scenario and enable Phase 2. Generate regional briefing, advisory analysis, communication drafts and optionally extract a reply; human makes same final decision.
6. Demonstrate primary-model failure/fallback and complete AI exhaustion using mocks/replay if needed; baseline stays usable.
7. Compare business results; distinguish actual measured improvements from assumptions and limitations.

### Evaluation plan

Run the same cases across AS-IS (manual baseline exercise), Phase 1 and Phase 2 using consistent facts, objectives and comparable operators. Avoid claiming causal results from a tiny sample; counterbalance or acknowledge learning effects. Capture actual measurements and any simulated/replayed conditions.

| Metric | Measurement |
|---|---|
| Time to identify relevant case | Time from scenario event availability to first case identification. |
| Employee active handling time | Time spent reading, triaging, researching, drafting and recording; separate from contractor waiting time and provider latency. |
| Time to prepare outreach | Start of case review to human-approved simulated communication. |
| Relevance | Relevant/irrelevant opportunities and misses against seeded expected outcomes. |
| Evidence completeness | Checklist omissions detected and unresolved missing mandatory evidence at decision. |
| AI usefulness and factuality | Human rubric: grounded facts, correct source IDs, useful next steps, unsupported claims, editing effort. |
| Operational availability/cost | Forecast fetch failures, fallback rate, AI latency, quota exhaustion, token/call counts, zero paid AI cost. |
| Human accountability | All consequential decisions are human-approved and audited; zero unauthorized actions. |

Phase 1 may deliver most of the benefit; Phase 2 should be justified only by measured marginal gains, adoption effort, reliability, data privacy and organizational risk. The academic analysis should cover AS-IS/TO-BE process, stakeholders, alternatives (including no AI), autonomy limits, risks, KPIs and recommendation.

## 12. Requested SDD foundation and implementation sequence

If no existing SDD convention is present, create the following structure (adapt naming to repository conventions rather than duplicate frameworks):

```text
docs/specs/
  00-constitution.md
  01-business-context-and-alternatives.md
  02-stakeholders-and-processes.md
  03-domain-model-and-business-rules.md
  04-phase-1-functional-spec.md
  05-phase-2-ai-functional-spec.md
  06-non-functional-and-security.md
  07-external-integrations.md
  08-ui-and-workflows.md
  09-gemini-free-tier-and-routing.md
  10-acceptance-and-traceability.md
  11-demo-scenarios-and-evaluation.md
  12-assumptions-and-open-decisions.md
docs/architecture/
  architecture.md
  decisions/                  # ADRs
docs/plans/
  phase-1-plan.md
  phase-1-tasks.md
  phase-2-plan.md
  phase-2-tasks.md
```

Minimum outputs: constitution (invariants), business process alternatives, user stories with acceptance criteria, domain model and state machine, integration contracts, UI flow spec, architecture and ADRs, security and compliance controls, testing strategy, demo plan, traceability matrix and phased task breakdown. Include diagrams as Mermaid if useful, API/data schemas where appropriate, and identify requirements not feasible with available data sources. Do not start coding during the initial SDD preparation request.

Implementation gates after owner approval:

1. Foundation: repository, environment, database migrations, test fixtures, users/RBAC, seeds and app shell.
2. Phase 1 catalogue/CRM/demand and region map.
3. Phase 1 weather adapters, scheduled ingestion, alert normalization and rule engine.
4. Phase 1 case workflow, evidence, notifications, audit, replay, tests and deployment. Accept and tag Phase 1 as independent demo baseline.
5. Phase 2 provider gateway, quotas, fallback, prompt/schema management, flags and audit; add AI use cases incrementally.
6. Final regression, comparison evaluation, documentation and live/replay demonstration.

For each increment: specification → plan/tasks → implementation → automated tests → independent review → acceptance against requirements. Separate baseline tests from live AI smoke tests. Update specs on approved change, not retrospectively to hide implementation gaps.

## 13. Decisions, assumptions and unresolved items

**Agreed:** two phases, full standalone deterministic system first; AI augmentation second; global selected regions; preliminary automatic cases; human-approved communications and procurement decisions; real weather and curated timber information, fictional partners; functional MVP; prioritized demand; scheduled/on-demand AI; mandatory human compliance; Gemini free-tier only with automatic switching among eligible models. Model quality is not a priority for this demo beyond basic usable/valid output.

**Proposed (not yet locked):** exact region count, seed species list, thresholds and weighting, refresh rates, architecture stack, role granularity, map style, fixture contents, retention, test targets, model ordering and retry budgets. OpenCode should propose sensible defaults and document them, without blocking SDD preparation on minor unknowns.

**External dependencies / limitations:** actual Gemini model availability and project quotas have not been tested with the user's account; no guarantee of multiple independently usable free model allowances. Weather, alert, map and biodiversity adapters have not been implemented or live-tested. Regulatory/source coverage is incomplete by design and cannot serve as professional legal advice. Free weather/data access is for this educational demo under provider terms, not an assurance of a zero-cost commercial deployment.

### Reference links to verify during specification and implementation

- Gemini pricing: https://ai.google.dev/gemini-api/docs/pricing
- Gemini rate limits: https://ai.google.dev/gemini-api/docs/rate-limits
- Project-specific quota dashboard: https://aistudio.google.com/rate-limit
- Gemini model information: https://ai.google.dev/gemini-api/docs/models
- Gemini terms: https://ai.google.dev/gemini-api/terms
- Open-Meteo forecast docs: https://open-meteo.com/en/docs
- Open-Meteo pricing/usage: https://open-meteo.com/en/pricing
- GBIF sensitive species guidance: https://docs.gbif.org/sensitive-species-best-practices/master/en/
- Other provider references in section 8.

Gemini pricing/rate-limit documentation and Open-Meteo forecast documentation reviewed on 2026-12-06. Recheck current terms, model list and project-level quotas before enabling live integrations.
