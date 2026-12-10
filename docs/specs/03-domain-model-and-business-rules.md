# 03 — Domain Model and Business Rules

**Status:** approved at G1 (2026-12-06); v0.3 stockpile amendment owner-directed 2026-12-09 (G2 re-acceptance pending) · **Version:** 0.3 · **Date:** 2026-12-09

> **v0.2 amendment (2026-12-07):** owner-directed refocus (D-60…D-67) — global read-only reporting, the alert impact lens, the endless order ledger, multi-species cases, derived outcomes and per-user permissions. The G1 approval stands; G2 re-acceptance is pending.
>
> **v0.3 amendment (2026-12-09):** the endless order ledger is replaced by one global per-species stockpile with an append-only movement ledger (D-89/D-90); the case lifecycle is exactly `OPEN`, `IN_PROGRESS`, `IN_TRANSPORT`, `FAILED`, `CLOSED` with C-05 still gating `IN_TRANSPORT` (D-91/D-97/D-98); cases gain a representative point (D-95); a role-gated change log and an off-by-default historical map layer are added (D-94/D-96). The G1 approval stands; G2 re-acceptance is pending.

## 1. Modelling principles

- Relational domain model, PostgreSQL + PostGIS.
- Every external fact carries provenance: `source`, `source_record_id`, `fetched_at`, `valid_from`, `valid_to`, `ingestion_run_id`, `mode`.
- `mode` is `LIVE` or `REPLAY` on every mutable business record. Queries are always scoped by mode.
- Broad geography only. Species distribution is region-level presence, never exact specimen coordinates.
- Operational screens and their list endpoints are region-scoped, and every operational row carries `region_id`. Global **read-only reporting** (`/overview/*`, `GET` only) is the named exception to `D-17`/`D-34`: it is intersected with the caller's region scope, every row carries geographic attribution — a region UUID, a contractor row's `coverage_regions[]` (`D-70`), or the explicit global label of the stockpile, which is a global ledger and is never attributed to a region (`D-89`) — and the envelope carries `scope{regions_included[], scope_complete, coverage_note}`. Admins and Managers see all regions; a Specialist sees the union of permitted regions with `scope_complete = false`, never an implied all-clear. Reporting never mutates (`D-60`, `D-70`).
- Live and replay IDs are never reused or joined across modes.
- Soft-delete is not used for evidence, decisions or audit. Those are append-only.

## 2. Entities

### 2.1 Reference and geography

| Entity | Key fields | Rules |
|---|---|---|
| `Region` | `id`, `code`, `name`, `parent_id`, `level`, `geometry` (MultiPolygon, SRID 4326), `timezone`, `active`, `mode` | Five operational regions; hierarchy may be one or two levels. Geometry is broad operational territory, not a legal boundary claim. |
| `MonitoringPoint` | `id`, `region_id`, `name`, `lat`, `lon`, `timezone`, `active` | 30 seeded points. A point belongs to one region. Coordinates are representative, not sensitive. |
| `TimberSpecies` | `id`, `code`, `scientific_name`, `common_names`, `family`, `description`, `uses`, `cites_appendix`, `conservation_status`, `source_refs`, `last_reviewed_at` | Scientific name unique. `code` is a curated 3-letter uppercase trade code (`^[A-Z]{3}$`, unique) used in the case reference (`D-81`); a species created later without a curated code gets a deterministic derived one. Regulatory fields are informational, dated, with source. |
| `SpeciesDistribution` | `species_id`, `region_id`, `presence_status`, `habitat`, `hazard_susceptibility`, `salvage_suitability`, `provenance`, `last_reviewed_at` | `presence_status` ∈ `NATIVE`, `INTRODUCED`, `CULTIVATED`, `UNCERTAIN`, `UNKNOWN`. `hazard_susceptibility` is JSONB keyed by `WIND`, `STORM`, `FLOOD`, `PRECIP` and `FIRE` with values `LOW`, `MEDIUM`, `HIGH` (D-69); a missing key is `UNKNOWN`, never "not susceptible". `habitat` and `salvage_suitability` are short qualitative text. The profile is **demo-curated broad reference data** with source and reviewed date: it is not a commercial-availability or legal-eligibility claim (D-67, `BR-02`). |
| `RegulatoryRestriction` | `id`, `species_id`, `jurisdiction`, `restriction_type`, `scope`, `source_url`, `source_date`, `reviewed_at`, `applicability_status` | `applicability_status` ∈ `APPLIES`, `POSSIBLY_APPLIES`, `UNKNOWN`, `NOT_APPLICABLE`. Unknown blocks approval when relevant. |

### 2.2 Contractors and stockpile

| Entity | Key fields | Rules |
|---|---|---|
| `Contractor` | `id`, `name`, `legal_name`, `country`, `languages`, `approval_status`, `qualifications`, `capabilities`, `cooperation_history`, `notes`, `fictional` | Fictional data only. `approval_status` ∈ `APPROVED`, `PENDING`, `SUSPENDED`, `REJECTED`. |
| `ContractorRegion` | `contractor_id`, `region_id`, `coverage_level` | Many-to-many. `coverage_level` ∈ `PRIMARY`, `SECONDARY`. |
| `ContractorCapability` | `contractor_id`, `capability`, `verified`, `verified_at`, `evidence_ref` | Capability examples: `SALVAGE`, `TRANSPORT`, `MILLING`, `STORAGE`, `EXPORT_DOCS`. |
| `SpeciesStockpile` | `id`, `mode`, `species_id`, `desired_m3`, `created_at`, `updated_at` | Exactly one row per `(mode, species_id)`; no region, period or status dimension. `desired_m3 numeric(14,3) >= 0` is the only maintained number; `in_stock_m3`, `on_the_road_m3`, `potential_m3` and `to_acquire_m3` are derived at read time (`BR-12`) and never stored. Rows are **never deleted**, every `desired_m3` edit is audited, and only ADMIN or MANAGER may write it (`D-89`). |
| `StockpileMovement` | `id`, `stockpile_id`, `quantity_m3` (signed, non-zero), `kind`, `reason`, `note?`, `reversal_of_id?`, `created_by`, `created_at`, `mode` | Append-only consumption/correction record (`D-90`). `kind` ∈ `PRODUCTION_USE`, `CORRECTION`; a correction names the movement it reverses and a movement is reversed at most once. No edit or delete path. A movement that would make `in_stock_m3` negative is rejected `409`; stock is never shown as negative. ADMIN or MANAGER only; each movement is audited. |

The stockpile is one **global per-species ledger** (`D-89`): every region sees the same rows, so there is no per-region and no per-period stockpile and no summing of regional and global figures. Region pages show the full global list with species identity and `desired_m3` only, read-only. The global surface shows all four derived quantities plus `to_acquire_m3`; a negative `to_acquire_m3` is a **surplus**, shown as such and never clamped. The ledger answers "what do we still need", not "what did we order this month".

### 2.3 Weather and warnings

| Entity | Key fields | Rules |
|---|---|---|
| `WeatherForecast` | `id`, `point_id`, `provider`, `source_record_id`, `fetched_at`, `valid_from`, `valid_to`, `temperature_c`, `wind_speed_kmh`, `wind_gust_kmh`, `precipitation_mm`, `weather_code`, `raw_json`, `ingestion_run_id`, `mode` | Hourly rows, 72h horizon. Unique on `(point_id, provider, valid_from, mode)`. |
| `WeatherAlert` | `id`, `provider`, `source_record_id`, `alert_kind` (`INTERNAL`/`OFFICIAL`), `alert_type`, `severity`, `urgency`, `certainty`, `headline`, `description`, `area_geojson`, `point_id?`, `rule_id?`, `threshold_id?`, `threshold_version?`, `rule_facts?`, `valid_from`, `valid_to`, `status`, `fetched_at`, `raw_json`, `ingestion_run_id`, `mode` | `status` ∈ `ACTIVE`, `UPDATED`, `CANCELLED`, `EXPIRED`. `valid_to` nullable = expiry `UNKNOWN` (never invented). Internal alerts carry rule provenance; official alerts do not. Preserve original ID; history in `WarningVersion` (ADR-0011). |
| `RuleThreshold` | `id`, `mode`, `region_id`, `rule_id`, `version`, `metric`, `comparator`, `threshold_value`, `window_hours`, `weather_codes`, `all_of_rule_ids`, `hazard_class`, `impact_tier`, `severity`, `enabled`, `effective_from`, `created_by`, `created_at`, `note` | Append-only: an edit inserts `version + 1`; disabling is a version with `enabled = false`. Selected by highest `version` with `effective_from <= as_of` (ADR-0010). `hazard_class` ∈ `WIND`, `STORM`, `FLOOD`, `PRECIP`, `OTHER`; `impact_tier` ∈ `IMPACTFUL`, `ADVISORY` (D-61). Both are threshold configuration: the per-alert tier is derived at read time from the immutable threshold row/version, never stored on `WeatherAlert`. |
| `WarningVersion` | `id`, `mode`, `alert_id`, `version_no`, `change_type`, `status`, `severity`, `urgency`, `certainty`, `headline`, `description`, `area_geojson`, `valid_from`, `valid_to`, `fetched_at`, `ingestion_run_id?`, `changed_fields`, `created_at` | Append-only snapshot per material change; `change_type` ∈ `CREATED`, `UPDATED`, `CANCELLED`, `EXPIRED` (ADR-0011). |
| `IngestionRun` | `id`, `provider`, `started_at`, `finished_at`, `status`, `records_in`, `records_upserted`, `error_code`, `error_detail`, `mode` | `status` ∈ `RUNNING`, `SUCCESS`, `PARTIAL`, `FAILED`. |

### 2.4 Cases and work

| Entity | Key fields | Rules |
|---|---|---|
| `AcquisitionOpportunity` | `id`, `case_key`, `reference`, `title`, `region_id`, `status`, `owner_id`, `priority_score`, `priority_components`, `confidence`, `human_severity_override?`, `human_severity_override_raw?`, `severity_override_reason?`, `severity_override_by?`, `severity_override_at?`, `awarded_contractor_id?`, `acquired_volume_m3?`, `effort_hours?`, `confirmation_reference?`, `confirmed_at?`, `point_id?`, `dedup_key`, `mode`, `created_at`, `updated_at`, `closed_at`, `closure_reason` | `case_key` unique per mode and remains the internal dedup identity. `reference` is the short **display** identity, unique per mode and assigned once by the server on every create path: `<region short code>-<species code>-<4-digit number>`, e.g. `AMZ-MAH-0001`, from the case's **first species line** (or `UNK` when there is none). The number is one counter across all regions, separate per namespace (`LIVE`, `REPLAY`), starting at `0001`; a REPLAY reset restarts the REPLAY counter. `reference` never participates in dedup, correlation, priority or shortlist (`D-81`). Owner required from `IN_PROGRESS`; `status` ∈ `OPEN`, `IN_PROGRESS`, `IN_TRANSPORT`, `FAILED`, `CLOSED` (`D-91`). `point_id` is a nullable representative `MonitoringPoint` in the same region and mode — set from the first `TRIGGER` alert for pipeline cases, optional on a manual case — and `NULL` is an explicit location `UNKNOWN`, never a guessed coordinate (`D-95`). `confirmation_reference` and `confirmed_at` are recorded on `IN_TRANSPORT` and immutable afterwards (`D-98`). Optional human severity override preserves `WeatherAlert` provenance (`D-39`): `human_severity_override` is normalized (`LOW`/`MEDIUM`/`HIGH`/`EXTREME`), `human_severity_override_raw` snapshots the provider label at override time, and neither feeds `priority_score`. Closure/evaluation fields (`acquired_volume_m3 numeric(12,3)`, `effort_hours numeric(8,2)`) are written once on the close transition and immutable afterwards; corrections are an audited `case.metric_adjusted` event (`D-40`, ADR-0013). `awarded_contractor_id` is nullable and audited; existing cases backfill from the earliest contractor-linked `Communication`, and `NULL` renders `UNKNOWN`, never "no contractor needed" (`D-64`). Derived `lead_time_hours` = `closed_at` − earliest `TRIGGER` alert `fetched_at` (ADR-0013 §5). Derived `outcome` is computed at read time (§5), never stored and never a new status value. |
| `CaseSpeciesLine` | `id`, `opportunity_id`, `species_id`, `expected_volume_m3`, `acquired_volume_m3`, `unit` (default `m³`), `mode`, `created_at` | One row per species on a case; unique on `(opportunity_id, species_id)`. Volumes are optional at creation and non-negative. Lines may be added or edited only while the case is non-terminal, guarded by the **case** `version` token (mismatch → `409`). A line's acquired volume is the stock contribution of a `CLOSED` case (`BR-12`); a case whose only line carries no acquired volume falls back to its case-level acquired volume, and migration 0010 materialises one line for a legacy single-species `CLOSED` case so no acquired volume disappears. There is no per-line order target, so no over-order warning exists. The case-level `acquired_volume_m3` remains the export authority (`D-40`). |
| `OpportunityAlert` | `opportunity_id`, `alert_id`, `relationship` | `relationship` ∈ `TRIGGER`, `RELATED`, `OFFICIAL_CONTEXT`. |
| `Communication` | `id`, `opportunity_id`, `contractor_id`, `channel`, `direction`, `occurred_at`, `summary`, `body`, `created_by`, `mode` | Manual only. `channel` ∈ `EMAIL`, `PHONE`, `SMS`, `MEETING`, `OTHER`. |
| `CaseNote` | `id`, `opportunity_id`, `body`, `created_by`, `created_at`, `mode` | Append-only internal commentary attached to a case (`D-76`, P1-13). No edit or delete path; `body` is bounded and stored verbatim; the author is a `User` and the timestamp comes from the case-mode clock. A note is not a `Communication`: it makes no contact claim, carries no direction or channel, and never satisfies a workflow guard. Adding a note is audited as `case.note_added` with the note id and actor; the body is never copied into the audit row. Region- and mode-scoped through the case. |
| `Document` | `id`, `opportunity_id`, `document_type`, `filename`, `mime_type`, `storage_ref`, `sha256`, `uploaded_by`, `uploaded_at`, `sensitivity`, `mode` | Metadata + private local volume (D-19). No public URL. |
| `ComplianceReview` | `id`, `opportunity_id`, `checklist_version`, `items`, `decision`, `reviewer_id`, `decided_at`, `notes`, `mode` | `decision` ∈ `PENDING`, `PASSED`, `BLOCKED`, `REJECTED`. |
| `Notification` | `id`, `user_id`, `type`, `entity_type`, `entity_id`, `dedup_key`, `read_at`, `created_at`, `mode` | Deduplicated per user and business key. |
| `User` | `id`, `username`, `password_hash`, `display_name`, `roles`, `region_ids`, `permissions`, `active` | Seeded operators come from D-24; `roles` is a list so approval can be exercised; RBAC is server-side. `permissions` is an allowlist (JSONB, default `[]` = read-only); in v0.2 the only grantable value is `CASE_OPEN` (D-65). Effective case creation = role check **and** `CASE_OPEN`; a grant never widens region scope. Accounts are created by an admin with an admin-supplied initial password (Argon2id, never echoed or logged) and are never deleted, only deactivated. |
| `AuditLog` | `id`, `actor_type`, `actor_id`, `action`, `entity_type`, `entity_id`, `before`, `after`, `request_id`, `created_at`, `mode` | Append-only. `actor_type` ∈ `USER`, `SYSTEM`, `AI`. Secrets never logged. |

### 2.5 Phase 2 AI entities

| Entity | Key fields | Rules |
|---|---|---|
| `AIAnalysis` | `id`, `feature`, `opportunity_id?`, `region_id?`, `context_hash`, `prompt_version`, `schema_version`, `model_id`, `status`, `output`, `evidence_refs`, `token_usage`, `latency_ms`, `human_disposition`, `created_at`, `mode` | Advisory only. `status` ∈ `PENDING`, `SUCCEEDED`, `INVALID`, `FAILED`, `CACHED`, `REFUSED`. |
| `AIRequestAttempt` | `id`, `logical_request_id`, `analysis_id?`, `model_id`, `attempt_no`, `status`, `error_code`, `retry_after`, `started_at`, `finished_at` | Every attempt, including retries and invalid output. |
| `AIModelState` | `model_id`, `tier`, `enabled`, `cooldown_until`, `last_error`, `requests_today`, `tokens_today`, `day_key` | Local advisory counters only; provider is authoritative. |

## 3. Relationships (ERD)

```mermaid
erDiagram
  REGION ||--o{ MONITORING_POINT : contains
  REGION ||--o{ SPECIES_DISTRIBUTION : has
  TIMBER_SPECIES ||--o{ SPECIES_DISTRIBUTION : present_in
  TIMBER_SPECIES ||--o{ REGULATORY_RESTRICTION : regulated_by
  CONTRACTOR ||--o{ CONTRACTOR_REGION : covers
  CONTRACTOR ||--o{ CONTRACTOR_CAPABILITY : offers
  CONTRACTOR ||--o{ ACQUISITION_OPPORTUNITY : awarded_to
  REGION ||--o{ CONTRACTOR_REGION : covered_by
  TIMBER_SPECIES ||--o{ SPECIES_STOCKPILE : stocked_as
  SPECIES_STOCKPILE ||--o{ STOCKPILE_MOVEMENT : moved_by
  MONITORING_POINT ||--o{ WEATHER_FORECAST : forecasts
  INGESTION_RUN ||--o{ WEATHER_FORECAST : produces
  INGESTION_RUN ||--o{ WEATHER_ALERT : produces
  REGION ||--o{ ACQUISITION_OPPORTUNITY : hosts
  MONITORING_POINT ||--o{ ACQUISITION_OPPORTUNITY : locates
  ACQUISITION_OPPORTUNITY ||--o{ OPPORTUNITY_ALERT : triggered_by
  WEATHER_ALERT ||--o{ OPPORTUNITY_ALERT : links
  ACQUISITION_OPPORTUNITY ||--o{ CASE_SPECIES_LINE : itemises
  TIMBER_SPECIES ||--o{ CASE_SPECIES_LINE : specified_as
  ACQUISITION_OPPORTUNITY ||--o{ COMMUNICATION : logs
  ACQUISITION_OPPORTUNITY ||--o{ DOCUMENT : evidences
  ACQUISITION_OPPORTUNITY ||--o{ COMPLIANCE_REVIEW : reviewed_by
  ACQUISITION_OPPORTUNITY ||--o{ AI_ANALYSIS : advises
  AI_ANALYSIS ||--o{ AI_REQUEST_ATTEMPT : attempted_by
```

`CASE_SPECIES_LINE` is the multi-species breakdown of a case (§2.4); `awarded_to` is a nullable, audited `Contractor` reference on `AcquisitionOpportunity`, not a new relationship table. The `SPECIES_DISTRIBUTION` entity keeps its existing relationships and carries the habitat/hazard-susceptibility/salvage profile fields as columns (§2.1), not as new entities.

## 4. Business rules

### BR-01 — Separate fact types

The system shall distinguish, with different types, labels and visual treatment:

1. **Forecast-derived internal alert** — produced by our rule engine.
2. **Official meteorological warning** — ingested from an official/provider warning source.
3. **Observed environmental event** — measured/observed data or replay fixture.
4. **Contractor-reported availability** — a human claim, unverified.
5. **Verified legal eligibility** — a human compliance decision with evidence.

No state implies the next. An internal alert is never rendered as an official warning. A contractor claim is never rendered as availability. A confirmed acquisition is never rendered as proof of purchase.

### BR-02 — Presence is not availability

Regional species presence is not commercial availability. `UNKNOWN` and stale data are explicit. Exact sensitive specimen locations are not stored, displayed or inferred. Occurrence records are not converted into coordinates.

### BR-03 — Contractor eligibility

Only contractors that are `APPROVED`, `active`, cover the region and hold the required verified capability/qualification may enter the suggested shortlist. Restricted material requires an additional authorised review. Matching never overrides a legal restriction.

### BR-04 — Stockpile relevance

Automatic relevance requires the species to be present in the case region **and** a global stockpile row with `to_acquire_m3 > 0`. A weather event without that match may remain visible but does not automatically create a case. Once stock and confirmed transport cover the target, new alerts stop creating cases; an authorised user may still open a manual investigation with a recorded reason.

### BR-05 — Severe weather is a lead, not a right

Severe weather may create a preliminary case. It never confirms salvage, ownership, permission or site access. Outreach concerns lawful, documented supply after safe conditions are established.

### BR-06 — Compliance hard gate

The transition to `IN_TRANSPORT` (acquisition confirmed) requires human review and evidence of ownership, applicable salvage/harvest permits, origin, species identification and trade/import/export permissions as relevant. Missing, expired or `UNKNOWN` mandatory evidence blocks that transition. AI cannot override, waive or confirm an acquisition.

### BR-07 — Deduplication and history

Recurring warning updates and case generation shall deduplicate on a stable business key. Original source provenance is preserved. Withdrawn/expired warnings update the linked case status context but do not erase investigation history.

### BR-08 — Failure is visible

External data failure, partial coverage and stale data shall be visible. `NO DATA` is not `NO HAZARD`. Last-good data is labelled with its age.

### BR-09 — Audit separation

User actions, automated rules and AI generations are audited separately. Approved evidence and decisions are append-only. No silent modification.

### BR-10 — Live/replay isolation

Live and replay records are isolated, clearly marked and never produce real external communications.

### BR-11 — Impact classification and the honest lens

Every rule threshold carries a `hazard_class` (`WIND`, `STORM`, `FLOOD`, `PRECIP`, `OTHER`) and an `impact_tier` (`IMPACTFUL`, `ADVISORY`) as append-only configuration (D-61, §2.3). The tier of an individual alert is **derived at read time** from the immutable threshold row/version that the alert recorded; it is never stored on `WeatherAlert` or `WarningVersion`, so reclassifying a rule is a new threshold version and never rewrites history.

The operational workspace defaults to `IMPACTFUL` alerts with status `ACTIVE`/`UPDATED`, while always showing the count of hidden `ADVISORY` and context/overlay alerts with a "show all" control. Filtering is a lens, not a deletion: the hidden rows stay reachable, so a quiet board is never read as a quiet region (`BR-08`).

Official warnings have no rule row; their event types map to a hazard class and tier through the single documented mapping table in spec `07` §5.6. An unmapped or unparseable event type stays visible as advisory context with an `UNKNOWN` class — it is never silently dropped and never promoted to `IMPACTFUL` on a guess. Overlay providers stay context-only and never become `IMPACTFUL` (`D-56`).

Classification is presentation only: it is not an input to automatic correlation (`BR-04`), to `priority_score`/`priority_components` (§8), to the compliance gate (`BR-06`) or to the human severity override (`D-39`). Turning the lens off changes what is shown, never which cases exist.

### BR-12 — Stockpile derivation and no double count

The global stockpile (`D-89`, §2.2) reports one row per `(mode, species)` in m³:

- **desired** — `desired_m3`, the maintained target;
- **in stock** — acquired volume on `CLOSED` cases plus the signed sum of `StockpileMovement` rows (`PRODUCTION_USE` is negative, so a consumption reduces stock); a consumption therefore raises `to_acquire`;
- **on the road** — expected volume on `IN_TRANSPORT` cases (acquisition confirmed);
- **potential** — expected volume on `OPEN` + `IN_PROGRESS` cases (not yet confirmed);
- **to acquire** — `desired − in_stock − on_the_road`; a negative value is a **surplus** and is shown, never clamped. `potential` is deliberately not subtracted: unconfirmed supply does not cover the target.

`in_stock` uses species lines; a `CLOSED` case whose only line carries no acquired volume contributes its case-level acquired volume, so a manual close cannot silently disappear from stock. A `CLOSED` case with no species at all (legacy, D-99) is disclosed as unattributed rather than guessed into a species. A post-close metric adjustment must reconcile that same source, so stock and export cannot disagree. A movement that would make `in_stock` negative is rejected `409`; a mistake is corrected by one reversing `CORRECTION` movement with a reason, never by editing or deleting a row (`D-90`).

`IN_TRANSPORT` is counted once, on the road, and is excluded from `potential`; `CLOSED` is counted once, in stock, and is excluded from both. No figure is stored, so no read can drift from the cases and movements it derives from. Every `desired` edit and every movement is audited (`BR-09`).

Region pages show the same global rows with `desired` only; no regional stock quantity exists, and regional and global figures are never summed.

## 5. Case lifecycle

```mermaid
stateDiagram-v2
  [*] --> OPEN
  OPEN --> IN_PROGRESS: owner assigned + contractor contact logged
  IN_PROGRESS --> IN_TRANSPORT: confirmation recorded + all mandatory evidence valid
  IN_PROGRESS --> FAILED: failed acquisition, reason
  IN_TRANSPORT --> CLOSED: wood acquired, volume recorded
  FAILED --> [*]
  CLOSED --> [*]
```

Warning status (`ACTIVE`, `UPDATED`, `CANCELLED`, `EXPIRED`) is independent of case status. A cancelled warning does not delete a case.

### 5.1 Derived outcome

`outcome` (`D-64`) is a read-model label, not a state and not a new enum value. It is computed from the current status and the close volume on every read:

| Status | `acquired_volume_m3` | Derived `outcome` |
|---|---|---|
| `OPEN`, `IN_PROGRESS`, `IN_TRANSPORT` | any | `ONGOING` |
| `CLOSED` | `> 0` | `SUCCESS` |
| `CLOSED` | `0` or null | `FAILED` |
| `FAILED` | any | `FAILED` |

The state diagram, its guards and the transition matrix use exactly these five values; `outcome` groups them for reporting and can never be written directly.

## 6. Transition matrix

| From | To | Allowed roles | Required fields / guards |
|---|---|---|---|
| `OPEN` | `IN_PROGRESS` | Specialist, Manager | `owner_id` with region access; ≥1 `Communication` with a contractor — the logged contact is what makes the case "in progress" |
| `IN_PROGRESS` | `IN_TRANSPORT` | Manager | `confirmation_reference` + `confirmed_at`; decision reason; reviewer ≠ case owner where segregation is configured; C-05: every mandatory checklist item `VALID` |
| `IN_PROGRESS` | `FAILED` | Specialist, Manager | `closure_reason`; no acquired volume |
| `IN_TRANSPORT` | `CLOSED` | Manager | `closure_reason`; acquired volume and effort hours; when species lines exist, Σ acquired lines = case total |

`FAILED` and `CLOSED` are terminal and reject every further transition. `IN_TRANSPORT` is not terminal, but compliance evidence submission closes at it: a review may only be submitted while the case is `OPEN` or `IN_PROGRESS`, so a later review cannot retroactively contradict a confirmed acquisition. Returning a case for evidence is a checklist state (`PENDING` with missing items), not a case status.

Every transition writes an `AuditLog` row with `before`, `after`, actor and request ID. Illegal transitions return `409 Conflict`.

In addition, Specialists and Managers with access to the case region may record or update a `human_severity_override` on an open `AcquisitionOpportunity` (`D-39`, Teczka A5), provided `severity_override_reason` is non-empty. Every override records `severity_override_by` and `severity_override_at` and writes an `AuditLog` row; the linked `WeatherAlert` severity remains immutable as source provenance (`C-08`, `BR-01`). The override is a normalized triage level: the provider's original label is snapshotted into `human_severity_override_raw` at override time and is never accepted from a client. The override is display, triage and notification only and is never an input to `priority_score` or `priority_components` (ADR-0013 §3); clearing it restores the provenance label. A case in a terminal status (`FAILED`, `CLOSED`) rejects the override with `409`.

**Awarding a contractor.** The same authorised roles may set or clear `AcquisitionOpportunity.awarded_contractor_id` while the case is non-terminal (`D-64`). This is an audited field action, **not** a state transition and not a row in the matrix above: it changes no status, no priority, no compliance decision and no eligibility, and it creates no purchase obligation (`BR-01`, `BR-03`). The contractor must exist in the same mode and be visible to the caller; the reference does not by itself imply approval, availability or a shortlist rank. Each set or clear writes an `AuditLog` row with `before`, `after`, actor and request ID, and a terminal case rejects it with `409`. `NULL` renders `UNKNOWN`, never "no contractor needed".

**Compliance stays case-level.** A multi-species case still needs one passing `v1` review: the checklist, its core/advisory split and the transition guards are untouched by species lines, derived `outcome` and the award field. Per-species compliance evidence is an open decision (OD-17, §10).

## 7. Deduplication keys

| Object | Business key |
|---|---|
| Internal rule alert | `sha256(rule_id \| point_id \| interval_start_utc \| severity)` |
| Official warning | `provider + ":" + source_record_id`; if absent, `sha256(provider \| alert_type \| area_hash \| valid_from)` |
| Case | `sha256(region_id \| trigger_key \| mode)`; `trigger_key` already identifies the hazard and sampled location, and the case carries every matched species as a line |
| Case species line | unique `(opportunity_id, species_id)`; one line per species per case |
| Species stockpile | unique `(mode, species_id)`; exactly one row per species per namespace |
| Stockpile movement | unique `id`; a movement may be reversed once, enforced by a unique `reversal_of_id` |
| Notification | `sha256(user_id \| type \| entity_type \| entity_id \| change_version)` |

Ingestion and case generation are idempotent upserts. A revised forecast updates the same interval row; it does not create a duplicate case.

## 8. Deterministic priority

```
priority = w_sev * severity_norm
         + w_urg * urgency_norm
         + w_gap * stockpile_gap_norm
         + w_fresh * freshness_norm
```

Default weights: `0.30`, `0.25`, `0.25`, `0.20`; configurable by admin, normalised to 1.0. Components are stored and displayed. Missing inputs lower `confidence` and are labelled; they are not silently treated as zero. `stockpile_gap_norm` is `to_acquire_m3 / desired_m3` for a species with a stockpile row, bounded to `[0,1]`; when `desired_m3 = 0` the component is neutral and labelled, never a silent zero. The input is the global stockpile, not a per-order priority (`D-89`). Legal restrictions are **hard gates**, never score components.

## 9. Contractor shortlist rules

Eligibility (hard):
1. `approval_status = APPROVED` and active.
2. Covers the case region.
3. Holds required capability for the case.
4. Verified qualification for restricted material, if applicable.
5. No active suspension or conflict flag.

Ranking (explainable):
1. Capability match count.
2. Coverage level (`PRIMARY` > `SECONDARY`).
3. Language match with contractor/region.
4. Positive cooperation history.
5. Current workload (lower is better).

Excluded contractors are shown with a reason. No automatic outreach.

Contractor performance is **derived, never a stored score**: it aggregates the derived `SUCCESS`/`FAILED` outcomes (§5.1) and acquired volumes of the contractor's awarded, closed cases (`D-64`), with the case count shown alongside. It is context on the contractor and case pages. It is not an eligibility rule (the five hard gates above are unchanged), not a new ranking key, and it never changes `approval_status`, region coverage, qualifications or a compliance decision (`BR-03`).

## 10. Compliance checklist (seeded v1)

Checklist version `v1` separates **core** items (block `IN_TRANSPORT`) from **advisory** items (warn only), owner decision D-49 / ADR-0017 §1:

Core, mandatory for `IN_TRANSPORT`:

- `OWNERSHIP` — proof of ownership or lawful transfer.
- `ORIGIN_TRACEABILITY` — origin declaration and traceability.
- `SPECIES_IDENTIFICATION` — species identification (scientific name).

Advisory (the "where applicable" items; a non-`VALID` value warns but does not block):

- `HARVEST_PERMIT` — salvage/harvest permit.
- `TRADE_PERMISSION` — trade/import/export permission.
- `SITE_ACCESS` — site-access permission.
- `CONTRACTOR_QUALIFICATION` — contractor qualification for restricted material.

Each item: `VALID`, `MISSING`, `EXPIRED`, `CONFLICTING`, `UNKNOWN`, with document reference and reviewer note. A review's `decision` is computed at submission: `PASSED` iff every core item is present and `VALID`, otherwise `PENDING`. `IN_TRANSPORT` requires the latest `v1` review to be `PASSED`; if several reviews share the latest timestamp, **every** one of them must be `PASSED` (fail-closed, D-59). The block reason names the missing/non-`VALID` core codes and lists advisory warnings separately.

In v0.2 the checklist stays **case-level**: a case with several species lines is reviewed once against the same `v1` version, and per-species evidence is an open decision (OD-17).

## 11. Data integrity rules

- `valid_to > valid_from` for forecasts; for warnings `valid_to IS NULL OR valid_to > valid_from` (`NULL` means expiry `UNKNOWN`).
- `RuleThreshold` and `WarningVersion` are append-only; they are never updated or deleted outside a replay reset.
- Forecast `valid_from` aligned to the hour in UTC.
- Warning `area_geojson` must be a valid area geometry, a `Point`, or null; null is `UNKNOWN` coverage, not global. A `Point` is a provider location: it is never buffered, expanded into an area, or labelled as an unknown area (D-55).
- Case cannot enter `IN_TRANSPORT` unless a passed `ComplianceReview` exists for the current checklist version.
- On `CLOSED`, if the case has at least one `CaseSpeciesLine`, the sum of its `acquired_volume_m3` values equals the case-level `acquired_volume_m3`; a mismatch rejects the close with `422 SPECIES_LINE_TOTAL_MISMATCH` (a semantic validation failure, distinct from the `409` used for a stale `version` or a terminal case). The case-level value remains the export authority (`D-63`, `D-40`).
- `CaseSpeciesLine` volumes are `>= 0`; lines are created and edited only while the case is non-terminal, guarded by the case `version` (mismatch → `409`). A line's `species_id` must have a `species_distributions` row in the case region, otherwise the write is `422 SPECIES_NOT_PRESENT_IN_REGION`; a row whose presence is `UNCERTAIN`/`UNKNOWN` is accepted as unknown, not absent (`D-71`, ADR-0019 §5.2), while the derived candidate list on an alert detail requires `NATIVE`/`INTRODUCED`/`CULTIVATED` and counts the rest as excluded. An unknown species is `422`.
- `SpeciesStockpile` is unique on `(mode, species_id)` and `desired_m3 >= 0`; a second row for the same mode/species is rejected `409 CONFLICT`. `StockpileMovement.quantity_m3 <> 0`, a reversal is unique on `reversal_of_id`, and a movement that would make `in_stock_m3` negative is rejected `409` (`D-89`, `D-90`).
- Legacy `rule_thresholds` rows are backfilled in migration `0007` with `hazard_class` derived from `metric` (`WIND_GUST`/`WIND_SPEED` → `WIND`, `PRECIP_ACCUM`/`PRECIP_*` → `PRECIP`, otherwise `OTHER`) and `impact_tier = 'IMPACTFUL'` for rows that were enabled trigger rules, so the default lens reproduces the pre-v0.2 alert set (`D-61`).
- `User.permissions` accepts only the allowlist `CASE_OPEN`; an unknown entry is rejected rather than ignored. `[]` is read-only, and no grant widens `region_ids` or the role set (`D-65`).
- Documents are immutable after upload; replacement creates a new version and preserves the old.
- Deleting a contractor or species referenced by a case or stockpile is blocked; use deactivation.
- Replay reset deletes only `mode = REPLAY` rows for the scenario namespace.
