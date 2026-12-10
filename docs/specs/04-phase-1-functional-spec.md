# 04 — Phase 1 Functional Specification (Deterministic Platform)

**Status:** approved at G1 (2026-12-06); v0.2 and v0.3 owner-directed amendments, G2 re-acceptance pending · **Version:** 0.3 · **Date:** 2026-12-09

> **v0.2 amendment (2026-12-07):** owner-directed refocus (D-60…D-67). The global overview, the order ledger, multi-species cases and user administration are promoted to MVP; the workspace becomes alert-first and impact-first. The original G1 approval stands; **G2 re-acceptance is pending**. New v0.2 behaviour is traced to AC-24…AC-28, whose text is owned by `10-acceptance-and-traceability.md`.
>
> **v0.3 amendment (2026-12-09):** the endless order ledger is replaced by one global per-species stockpile with an append-only movement ledger (D-89/D-90); the case lifecycle is exactly `OPEN`, `IN_PROGRESS`, `IN_TRANSPORT`, `FAILED`, `CLOSED`, with C-05 still gating `IN_TRANSPORT` (D-91/D-97/D-98); cases gain a representative point (D-95); a role-gated change log and an off-by-default historical map layer are added (D-94/D-96). AC-25 is rewritten by `10`.

Phase 1 is the independent demo baseline. It must operate with **no LLM package, key, model request, embedding or AI-generated content**. Fixed system notifications and rule explanations are allowed; generated external correspondence is not.

## 1. Scope decision

The owner selected a **trimmed MVP with full traceability**. All 17 Phase 1 requirements remain specified, but the implementation depth is tiered.

| Tier | Meaning |
|---|---|
| **MVP** | Required for the demo and for G2 acceptance. |
| **Stretch** | Useful, implemented only if the MVP is stable. |
| **Deferred** | Explicitly out of the MVP; interface may exist but no promise. |

| Requirement | MVP scope | Stretch / deferred |
|---|---|---|
| P1-01 Dashboard | Global overview (portfolio m³ progress by month/quarter/year, received vs potential, region activity and success view) + region dashboard with counts, alerts, work queue, freshness | Trend charts, custom widgets |
| P1-02 Regions | 5 seeded regions, 2-level hierarchy, many-to-many coverage | Full CRUD hierarchy editor |
| P1-03 Map | MapLibre workspace: impactful alerts + open cases by default, opt-in data layers, acquisition-window selector | Gridded overlay, 3D, clustering |
| P1-04 Weather ingestion | Open-Meteo current + hourly 72h, scheduled, manual refresh, provenance | Multi-model comparison |
| P1-05 Official warnings | Provider-agnostic adapter; GDACS + national CAP where accessible; documented event-type → hazard-class/impact-tier map; fixtures otherwise | New national adapters |
| P1-06 Rule alerts | Configurable wind/gust/precipitation/weather-code thresholds per region, each with hazard class and impact tier | Learned thresholds |
| P1-07 Catalogue | 30 species, broad distribution, habitat/hazard/salvage profile, regulatory refs, filters, import | Full editorial workflow |
| P1-08 Contractor CRM | 15 contractors, coverage, capabilities, approvals, contact log, derived performance | Document expiry automation |
| P1-09 Global stockpile | One global row per species in m³: desired, derived in stock/on the road/potential/to acquire, append-only consumption movements, never deleted | Per-region or per-period stock; forecasting |
| P1-10 Correlation | Event + region + species present + stockpile `to_acquire > 0` → one case; manual multi-species case with optional volumes | Cross-region correlation |
| P1-11 Priority | Weighted deterministic score with components and confidence | Sensitivity analysis UI |
| P1-12 Shortlist | Eligible approved contractors, explainable ranking/exclusions | Availability polling |
| P1-13 Case workflow | Species lines, outcome groups, awarded contractor, queue, transitions, evidence, checklist, approval | Inline document viewer |
| P1-14 Notifications | In-app, deduplicated, configurable categories | Email/push |
| P1-15 Admin | Thresholds, schedule, integration health, audit, user administration (create/manage, region assignment, permissions, no delete) | Quota dashboards |
| P1-16 Replay | One seeded storm scenario, reset, deterministic clock, per-region seed coverage report | Scenario editor |
| P1-17 Auth/audit/export | 3 roles, `CASE_OPEN` grant, permissions in `/auth/me`, JWT, audit, CSV/JSON export | SSO, advanced reporting |

## 2. Functional requirements

### P1-01 — Dashboard

The system **shall** provide two dashboard surfaces. Neither performs an operational mutation; the global overview is `GET` only.

**Global overview** — the portfolio view across every region the caller may see. It is the named reporting exception to region scoping (`D-60`), with no operational mutation and no case-state change.

- the global stockpile block in m³: desired, in stock, on the road, potential and to acquire (`03` §BR-12), with a surplus shown as a negative `to_acquire` and never clamped; the four derived figures are reported separately and never merged into one "progress" number;
- which regions are **active and successful**: open/closed case counts, derived `SUCCESS`/`FAILED` groups, acquired volume and terminal conversion per region;
- case lists split into **ongoing**, **finished** and **failed**, with a history view sortable by outcome and close date;
- every returned row carries `region_id`; the envelope carries `scope{regions_included[], scope_complete, coverage_note}`; Admin and Manager see all regions, a Specialist sees only the union of permitted regions with `scope_complete = false`, and an empty permitted scope renders explicit "no access", never an all-clear.

**Region dashboard** — the region-scoped operational view:

- counts of active internal alerts, official warnings, open cases and cases awaiting approval in that region;
- a work queue for the current user, sorted by priority then age;
- recent activity from the audit log (human actions only by default);
- feed freshness per provider for the active region with `FRESH`, `STALE`, `FAILED`, `PARTIAL`;
- filters by severity, status and time window; the region is chosen through the persistent region tabs (P1-02);
- explicit `UNKNOWN`/`NO DATA` states, never a false all-clear.

**Acceptance:** AC-02, AC-08, AC-20, AC-25, AC-27. **Data:** `WeatherAlert`, `AcquisitionOpportunity`, `CaseSpeciesLine`, `SpeciesStockpile`, `StockpileMovement`, `IngestionRun`, `Notification`.

### P1-02 — Regions

The system **shall** store a configurable region hierarchy (region → subregion → operational territory), with broad geometry, timezone and active flag, and many-to-many relationships to contractors and species.

- Seeded regions: Amazon Basin; Gulf of Mexico / Mesoamerica (Mexico, Guatemala, Belize, Honduras); India; China (Yunnan/Guangxi); Southeast Asia.
- No Europe or US operational regions.
- Region geometry is an operational approximation and is labelled as such. It may be widened outward to cover in-theatre events (D-57); widening changes only the coordinates, never region identity, code or scope.
- Admin may edit names, geometry and active status in MVP; full hierarchy CRUD is stretch.
- The UI **shall** expose one persistent destination switcher (Global first, then one entry per region the user may access) that switches the active destination; selecting a region dedicates the whole operational workspace to it, selecting Global opens the read-only portfolio reporting (D-73). The region landing is the Workspace (D-74).
- The active region **shall** be deep-linkable, restored on return, and marked as selected; the default is the last used region or the first permitted one.
- A user with restricted region scope sees only permitted region tabs; the server enforces the same scope.

**Acceptance:** AC-02, AC-09, AC-20.

### P1-03 — Interactive map (workspace)

The system **shall** render a MapLibre map that is the operational workspace and the default landing view of a region tab:

- default layers, only these two: **impactful alerts** (derived tier `IMPACTFUL`, status `ACTIVE`/`UPDATED`) and **open cases** (`D-61`, `D-66`);
- opt-in data layers: monitoring points with current/forecast summary, the broad region polygon, broad species presence (catalogue presence only) and contractor coverage;
- official warning areas where geometry is available, **or provider point locations** rendered as markers (a point is never buffered or drawn as an area);
- selecting an alert opens a summary, the species that may be acquired there (region presence ∩ stockpile `to_acquire_m3 > 0` ∩ susceptible to the alert's hazard class) and whether a case would close part of that gap; selecting a case marker deep-links to the case page;
- the count of alerts hidden by the impact lens (advisory and context/overlay) is always shown together with a "show all" control, and never reads as an all-clear (`BR-11`).

Acquisition-window selector: `Active now`, `Next 24h`, `Next 72h`, `All`, anchored to the selected reference time. Weather is **evidence inside alert and case detail** only: there is no standalone weather destination, and weather ingestion, endpoints and provenance are unchanged (P1-04, `D-66`). The map is scoped to the active region; the region tab bar switches it without a full-page reload. Region drill-down opens a details drawer. A list/table alternative shall present the same information for accessibility. Map attribution is always visible.

The UI **shall not** present sampled point forecasts as radar or a continuous field. Point symbols and region summaries are explicitly labelled.

**Acceptance:** AC-02, AC-17, AC-20, AC-24.

### P1-04 — Weather ingestion

The system **shall** ingest, on a schedule and on manual refresh:

- current conditions and hourly forecast for each active monitoring point;
- at least `temperature_2m`, `wind_speed_10m`, `wind_gusts_10m`, `precipitation`, `weather_code`;
- a rolling 72-hour horizon from the reference time;
- provider, source, fetched-at, valid-from/to, units and ingestion status.

Scheduling: default every 60 minutes for forecasts (configurable, minimum 15 minutes), batched by region. Manual refresh is rate-limited and audited. Jobs are idempotent, bounded-retry, timeout-guarded and single-flight. Last-good data is retained and labelled stale.

**Acceptance:** AC-02, AC-08, AC-17.

### P1-05 — Official warnings

The system **shall** ingest official or official-grade warnings through a provider-agnostic adapter, normalising:

- provider, source record ID, event type, severity, urgency, certainty;
- headline/description, area geometry (if available), valid-from/to;
- status (`ACTIVE`, `UPDATED`, `CANCELLED`, `EXPIRED`);
- coverage and limitations.

Requirements:

- Official warnings are visually and semantically distinct from internal alerts.
- GDACS is a **disaster overlay**, not a national meteorological warning; it is labelled separately and never counts as national coverage. Overlay events stay context-only (`P1-10`, `D-56`).
- Official warning event types map to a hazard class and impact tier through the single documented mapping table in spec `07` §5.6 (`D-61`); an unmapped or unparseable event type stays visible as advisory context with an `UNKNOWN` class and is never dropped or guessed upward.
- Cancelled/expired warnings update linked cases but never delete history.
- Coverage limits are displayed per region. Unassigned placed events appear in the additive `overlay` envelope, and the global unassigned count is always shown; it is never an all-clear (`D-55`).
- If no reliable feed exists for a region, the system shows `OFFICIAL WARNING COVERAGE: NONE` and uses labelled replay fixtures for the demo. It never relabels internal alerts as official.
- Deduplicate on provider + source ID.

**Acceptance:** AC-03, AC-04, AC-08.

### P1-06 — Rule-based internal alerts

The system **shall** evaluate configurable thresholds per region:

- wind speed and gust thresholds (km/h);
- precipitation accumulation over a window (mm);
- severe weather codes;
- optional compound rule (e.g. gust AND precipitation).

Each threshold version also declares a `hazard_class` (`WIND`, `STORM`, `FLOOD`, `PRECIP`, `OTHER`) and an `impact_tier` (`IMPACTFUL`, `ADVISORY`) as append-only configuration (`D-61`). The per-alert tier is derived at read time from the threshold row/version the alert already records; it is never stored and never rewrites alert history.

Rules produce **internal alerts**, not damage claims or official warnings. Intervals are merged per rule; a coincidence of two rules on the same point/window is a read-model union, not a third alert. Revised forecasts update the existing alert. Each alert stores rule ID, the immutable threshold row/version used, observed/forecast values, point and validity (ADR-0010). Rule explanations are fixed text, not generated. The impact tier never changes which alerts exist, and is not an input to correlation or priority (`BR-11`).

**Acceptance:** AC-03, AC-17.

### P1-07 — Timber catalogue

The system **shall** provide CRUD and filtered search for timber species with:

- scientific and commercial names, family, description, intended uses;
- broad native/introduced distribution by region with provenance;
- a demo-curated regional profile per distribution row: habitat, hazard susceptibility (`WIND`/`STORM`/`FLOOD`/`PRECIP`/`FIRE` → `LOW`/`MEDIUM`/`HIGH`) and salvage suitability, with source and reviewed date — reference data at broad resolution, never a commercial-availability or legal claim (`D-67`, `D-69`, `BR-02`);
- conservation/trade reference and source date;
- last-reviewed date;
- separation of catalogue presence, supply and legal eligibility.

Import accepts a curated CSV/JSON with validation and a dry-run report. 30 species are seeded. No exact occurrence coordinates. Catalogue presence is shown for the active region only.

**Acceptance:** AC-05, AC-09, AC-20.

### P1-08 — Contractor CRM

The system **shall** store fictional contractors with:

- organisation and contact details (fictional), languages, country;
- region coverage (many-to-many) and coverage level;
- capabilities and verified qualifications;
- approval status (`APPROVED`, `PENDING`, `SUSPENDED`, `REJECTED`);
- cooperation history and notes;
- manual contact attempts and replies.

Search/filter within the active region's coverage by capability, language and approval status. No supplier portal.

**Acceptance:** AC-05, AC-07, AC-20.

### P1-09 — Global stockpile (one row per species, m³)

The system **shall** maintain one **global per-species stockpile** (`D-89`, `03` §2.2 and §BR-12), not a per-region or per-period order ledger:

- exactly one row per `(mode, species)` in m³; there is no scope, period, priority, intended use, target date or row status;
- `desired_m3` is the maintained target, editable only by ADMIN or MANAGER on the global surface and audited on every edit; region users read it and cannot change it;
- `in_stock_m3`, `on_the_road_m3`, `potential_m3` and `to_acquire_m3` are derived at read time from case states and movements — never stored and never entered;
- `to_acquire_m3 = desired − in_stock − on_the_road`; a negative value is a **surplus**, shown as such and never clamped; `potential` is deliberately not subtracted;
- a MANAGER or ADMIN may record a stock movement to simulate production use; movements are append-only and audited, a movement that would make `in_stock_m3` negative is rejected `409`, and a mistake is corrected by one reversing movement with a reason (`D-90`);
- region pages show the full global list with species identity and `desired_m3` only, read-only; the global surface shows all four derived quantities;
- rows are never deleted; no stock quantity is attributed to a region, and regional and global figures are never summed;
- presentation: one global table (species, desired, in stock, on the road, potential, to acquire) with a row detail carrying the movement history; the region table carries species and desired only.

**Acceptance:** AC-06, AC-20, AC-25.

### P1-10 — Deterministic correlation and case creation

The system **shall** create or update a preliminary case when **all** hold:

1. a relevant internal alert or official warning exists for the region;
2. the species is present in the region and a global stockpile row has `to_acquire_m3 > 0`;
3. broad lawful-supply context exists (species present in region, not `UNKNOWN` where required);
4. no case with the same business key exists.

It **shall not** create a case when the species has no stockpile need, or when stock and confirmed transport already cover the target. An authorised user with the `CASE_OPEN` grant may create a manual investigation with a recorded reason. The case displays the source alert and the matching stockpile gap.

A manual case (`POST /cases`) may carry an optional `species_lines[]` — `species_id` and optional `expected_volume_m3` — so one case can pursue several wood types (`D-63`, P1-13). There is no per-line order reference and no over-order warning. Creating a case requires the role **and** the per-user `CASE_OPEN` permission (P1-17, `D-65`).

Overlay providers (currently GDACS) are **context only**: they are excluded from automatic trigger selection, so an assigned earthquake or tsunami can never open a timber case automatically. A human may nevertheless open a manual investigation from an overlay event through the existing manual-case endpoint; it is linked as `OFFICIAL_CONTEXT`, never `TRIGGER`, and the warning's own region assignment is not changed (D-56).

Automatic correlation is otherwise unchanged by v0.3: event + region + species present + stockpile `to_acquire_m3 > 0` + supply context, and the alert's impact tier never selects or excludes a case (`BR-11`).

**Acceptance:** AC-03, AC-06, AC-26.

### P1-11 — Deterministic priority

The system **shall** compute and display a priority score with:

- normalised severity, urgency, stockpile-gap and freshness components;
- configurable weights;
- confidence and missing-data indicators;
- a plain-language rationale.

Legal restrictions are hard gates, not score components. Overlay alerts (GDACS) are excluded from the automatic priority inputs; a human severity override remains the triage channel (D-56). AI may later propose an advisory priority but never changes this score.

**Acceptance:** AC-05, AC-10.

### P1-12 — Contractor shortlist

The system **shall** produce an explainable shortlist of eligible approved contractors using region coverage, capability, qualifications and language. Ineligible contractors are excluded with a reason. No automatic outreach. Restricted material requires additional authorised review.

Derived contractor performance (`03` §9, `D-64`) is context beside the shortlist, not an eligibility source and not a ranking key: awarding a contractor never changes the shortlist order.

**Acceptance:** AC-05.

### P1-13 — Case work queue and workflow

The system **shall** provide:

- a filterable work queue (status, owner, priority, age), scoped to the active region;
- assignment to a specialist with region access;
- allowed transitions per the matrix in `03`;
- notes and manual communication logging (channel, direction, time, summary, body);
- **species lines** (`CaseSpeciesLine`): one row per species with `expected_volume_m3` and `acquired_volume_m3`, unique per `(case, species)`, created with the case or added while it is non-terminal; lines carry no version of their own — edits use the **case** `version` token (stale → `409`);
- **derived outcome groups** — `ONGOING`, `SUCCESS`, `FAILED` per `03` §5.1 — used to filter the queue and the case lists; the underlying status values and transitions are unchanged (`D-64`);
- **awarded contractor**: set or clear `awarded_contractor_id` while the case is non-terminal, audited as a field action, not a transition; `NULL` renders `UNKNOWN` (`D-64`);
- audited human severity/category override on the case (`human_severity_override`, mandatory `severity_override_reason`) without altering immutable `WeatherAlert` provenance (`D-39`, Teczka A5);
- evidence upload with metadata and private storage;
- a structured compliance checklist, still one `v1` review for the whole case (`03` §10);
- manager approval/rejection with reason, plus optional closure/evaluation inputs (`acquired_volume_m3`, `effort_hours`, `D-40`); on close, when species lines exist, their `acquired_volume_m3` sum must equal the case-level value (`D-63`);
- immutable decision history.

**Acceptance:** AC-07, AC-09, AC-20, AC-26, AC-28.

### P1-14 — In-app notifications

The system **shall** create in-app notifications for new/changed alerts, assigned cases, stale data, approval requests and deadlines. Notifications are deduplicated, configurable by category, and never sent externally. No email/SMS in MVP.

**Acceptance:** AC-03, AC-08.

### P1-15 — Administration

The system **shall** allow an administrator to manage:

- region metadata and monitoring points;
- catalogue and contractor data;
- rule thresholds and versions, including `hazard_class` and `impact_tier` (an edit inserts a new version; `REPLAY` thresholds are seed-owned and immutable through the API — ADR-0010);
- ingestion schedule and manual refresh;
- integration health and job run history;
- audit inspection;
- **user administration** (`D-65`): create and manage accounts, assign region scope, grant or revoke the `CASE_OPEN` permission, and deactivate. An initial password is admin-supplied, hashed with Argon2id and never echoed in a response, written to a log or stored in an audit row. Accounts are never deleted, new accounts start read-only (`permissions = []`), and every account change and grant is audited.

**Acceptance:** AC-09, AC-27.

### P1-16 — Live and replay modes

The system **shall** support:

- `LIVE` mode using real providers;
- `REPLAY` mode using a seeded scenario clock, predefined forecasts/warnings, contractors, stockpile, replies and evidence;
- reset and rerun independently of live feeds;
- a visible `LIVE`/`REPLAY` badge on every affected screen;
- identical rule and workflow behaviour in both modes;
- no outbound communication in replay.

The seed **shall** guarantee (`D-67`, `D-92`): at least 6 present species per region, at least one stockpile row per species the demo needs, at least 1 enabled `IMPACTFUL` `LIVE` rule per region, at least 1 `APPROVED` contractor holding `SALVAGE` and the restricted-material qualification per region, at least 1 open `REPLAY` case per region, and 8 `LIVE` cases — 2 `CLOSED`, 2 `IN_TRANSPORT`, 2 `IN_PROGRESS`, 2 `OPEN` — spread across regions, distinct monitoring points and distinct species. The seed prints a coverage report so a thin region is visible before the demo rather than during it.

**Acceptance:** AC-17, AC-09, AC-24, AC-25.

### P1-17 — Authentication, authorization, audit and export

The system **shall** provide:

- seeded users, password hashing, JWT access tokens (short-lived) and refresh handling;
- server-enforced RBAC and region scoping;
- a per-user `permissions` allowlist (`D-65`): default `[]` (read-only), `CASE_OPEN` the only grantable value in v0.2, effective case creation = role check **and** the grant; grants are audited and never widen region scope;
- `GET /auth/me` exposing the caller's `roles`, `region_ids`, `permissions` and the `effective_permissions` the server will honour, so the UI can hide an action it must still refuse on the server;
- input validation and safe file-upload handling;
- append-only audit for user actions, system rules and AI generations;
- data-source health;
- CSV/JSON export of case history and evaluation measurements, including derived `lead_time_hours` (`closed_at - earliest TRIGGER-alert fetched_at`, Teczka M5; ADR-0013 §5), terminal conversion outcome and optional `acquired_volume_m3` (M1/M4), optional `effort_hours` (M3/B2.1), and `human_severity_override` history (`D-39`, `D-40`);
- no secrets in responses or logs.

**Acceptance:** AC-01, AC-09, AC-17, AC-27.

## 3. Phase boundary checks

- No import of `google-genai`, no AI provider URL, no AI key read in Phase 1 code paths.
- No AI-generated text in notifications, explanations or drafts.
- The AI feature flag defaults to disabled and is absent from Phase 1 builds.
- Phase 1 tests run with AI environment variables unset.

## 4. Deferred items (not promised)

- Supplier portal.
- Automated email/SMS/phone.
- Purchase orders, payments, shipping, ERP.
- Per-species compliance evidence inside a multi-species case (OD-17; v0.2 stays case-level).
- Self-service password change and password reset (initial passwords are admin-supplied).
- OCR/document text extraction.
- Gridded weather overlay.
- Multi-language UI (English UI; contractor languages are data).
- GDACS as a required adapter (optional).
- Learned thresholds or forecasting ML.
- Full notification preference centre.

## 5. Traceability

Every P1 requirement maps to acceptance scenarios in `10-acceptance-and-traceability.md` and to tasks in `docs/plans/phase-1-tasks.md`. A requirement without a task is a planning defect; a task without a requirement is scope creep.
