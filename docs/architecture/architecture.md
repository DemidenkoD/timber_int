# Architecture — Timber Intelligence Platform

**Status:** approved at G1 (2026-12-06) · **Version:** 0.1 · **Date:** 2026-12-06 · **Style:** arc42-lite + C4 + MADR

## 1. Goals and constraints

- Deliver a deterministic Phase 1 platform that is independently useful and demonstrable without AI.
- Add Phase 2 as a removable, advisory AI module behind a global flag.
- One modular monolith, one database, one worker; no unnecessary distributed infrastructure.
- Zero paid AI/weather/map services in the demo path.
- Server-enforced RBAC, auditability, live/replay isolation and explicit data freshness.
- Deployable locally with Docker Compose and on a 2 vCPU / 4 GB VPS.
- **Hard resource ceiling: 2 vCPU / 4 GB RAM / 20 GB disk, no GPU, no managed services** (C-18, NFR-09, ADR-0008). Minimum resource use is a design requirement: the full Compose stack must idle ≤ 1.5 GB and peak ≤ 2.5 GB RSS, leaving ≥ 1 GB for the OS.

## 2. Context (C4 L1)

```mermaid
flowchart LR
  U[Acquisition staff<br/>Admin, Specialist, Manager] --> S[Timber Intelligence Platform]
  S --> OM[Open-Meteo<br/>forecast API]
  S --> OWM[OpenWeatherMap<br/>map tiles / current]
  S --> WN[Official warning providers<br/>GDACS / national CAP / fixtures]
  S --> OFM[OpenFreeMap<br/>basemap tiles]
  S --> SP[Species+ / WCVP<br/>curated references]
  S --> GEM[Google Gemini<br/>Developer API free tier]
  S --> FS[Private local document volume]
```

Trust boundaries: browsers are untrusted; the API is the only authority; provider content and contractor replies are untrusted input; AI output is untrusted advisory text.

## 3. Containers (C4 L2)

```mermaid
flowchart TB
  subgraph Browser
    WEB[React + TypeScript + Vite<br/>MapLibre]
  end
  subgraph Server
    CADDY[Caddy<br/>HTTPS, static, reverse proxy]
    API[FastAPI<br/>REST /api/v1]
    WORKER[Worker/Scheduler<br/>APScheduler]
    DB[(PostgreSQL + PostGIS)]
    STORE[(Private document volume<br/>ADR-0009)]
  end
  WEB --> CADDY --> API
  API --> DB
  API --> STORE
  WORKER --> DB
  WORKER --> STORE
  API --> EXT[External providers]
  WORKER --> EXT
```

No browser calls external providers directly. Map tiles are proxied or fetched from OpenFreeMap/OWM with server-side caching; weather numbers come from the API.

## 4. Module boundaries

| Module | Responsibility | May depend on |
|---|---|---|
| `auth` | Login, JWT, refresh, RBAC, region scope | `persistence` |
| `regions` | Region hierarchy, monitoring points, geometry | `persistence` |
| `catalogue` | Species, broad distribution, regulatory references | `persistence` |
| `contractors` | Contractors, coverage, capabilities, qualifications | `persistence` |
| `demand` | Procurement demands | `persistence` |
| `weather` | Provider adapters, normalization, ingestion runs | `integrations`, `persistence` |
| `warnings` | Official warning adapters, status updates, dedup | `integrations`, `persistence` |
| `rules` | Thresholds, internal alert generation, merge/update | `weather`, `persistence` |
| `correlation` | Event + demand + supply context → case upsert | `rules`, `catalogue`, `demand`, `persistence` |
| `priority` | Deterministic score, components, confidence | `correlation` |
| `shortlist` | Eligibility, ranking, exclusions | `contractors`, `catalogue` |
| `workflow` | State machine, transitions, notes, evidence, compliance | `persistence`, `audit` |
| `notifications` | In-app notifications, dedup | `persistence` |
| `audit` | Append-only event log (two REPLAY-only reset exceptions + the seed-owned row exemption, §6; role-scoped read) | `persistence` |
| `replay` | Scenario clock, fixtures, reset | `persistence` |
| `ai` | Model gateway, prompts, schemas, cache, history | `persistence`, read-only domain services |
| `api` | HTTP schemas, routing, error mapping | all |
| `frontend` | Screens, map, state, accessibility | `api` |

Rules:

- `domain` modules do not import FastAPI or React.
- `ai` is optional and imported only when `AI_ENABLED`. Phase 1 builds/tests must pass without it.
- `ai` reads through permission-checked query services; it never writes domain state.
- Integrations expose normalized types and are replaceable by fixtures.

## 5. Runtime flows

### 5.1 Ingestion

```mermaid
sequenceDiagram
  participant S as Scheduler
  participant A as Weather adapter
  participant P as Provider
  participant DB as PostgreSQL
  S->>DB: acquire advisory lock
  S->>A: fetch(region points)
  A->>P: batched request (timeout)
  P-->>A: forecast / warning payload
  A->>A: normalize + validate
  A->>DB: upsert records + ingestion_run
  S->>DB: evaluate rules
  S->>DB: correlate + upsert cases
  S->>DB: notifications + audit
  S->>DB: release lock
```

Failure: partial results are committed with `PARTIAL`; last-good data remains; health shows the error. No all-clear.

Disaster overlays (`gdacs`) are fetched **once globally**, not once per region
(`worker/warnings_job.py`). A provider `Point` is stored as a `Point` in
`weather_alerts.area_geojson` and assigned to **at most one** operational region
by point-in-polygon in SRID 4326; a point outside every region, or inside more
than one, keeps `region_id = NULL` and is surfaced by the region read's
`overlay` block (counts plus the unassigned events), never by proximity.
Visibility stays geometry-first: a stored point appears in a region through
`ST_Intersects`, so assignment adds attribution, not access. Nothing is
buffered into a synthetic area (ADR-0018).

Overlay events are **context only**: overlay providers are excluded from the
automatic correlation snapshot and from the automatic priority inputs, so a
global disaster can never open a case by itself. A user may open a manual
investigation from one through the existing `POST /cases`, linked as
`OFFICIAL_CONTEXT` and audited as a user action; that is the only path. The
seeded operational polygons are widened by a measured outward offset
(`ST_Buffer(...,0.75)` + topology-preserving simplify) so in-theatre events fall
inside; region identity and scope are unchanged, and 59 of the 76 sampled live
events remain explicitly unassigned (ADR-0018 §7).

### 5.2 Case transition

```mermaid
sequenceDiagram
  participant U as User
  participant API as FastAPI
  participant W as Workflow
  participant DB as PostgreSQL
  U->>API: POST /cases/{id}/transition
  API->>API: auth + RBAC + region scope
  API->>W: validate transition + guards
  W->>DB: BEGIN
  W->>DB: update case + insert audit + notification
  W->>DB: COMMIT
  API-->>U: new state + version
```

Illegal transition → `409`; unauthorized → `403`; stale version → `409` optimistic lock.
Authorization/not-found split (D-54): a case that exists outside the caller's
role or region scope → `403`; an unknown id, or a case that exists only in the
other namespace → `404`.
Approval (`COMPLIANCE_REVIEW → APPROVED`) additionally requires the latest
`v1` compliance review to be `PASSED`: the three core items (`OWNERSHIP`,
`ORIGIN_TRACEABILITY`, `SPECIES_IDENTIFICATION`) must be present and `VALID`,
and the four advisory items are surfaced as warnings rather than blockers
(ADR-0017 §1, BR-06/C-05).

### 5.3 AI request

```mermaid
sequenceDiagram
  participant U as User
  participant API as FastAPI
  participant AI as AI gateway
  participant C as Cache
  participant G as Gemini
  U->>API: POST /ai/briefing
  API->>API: auth + scope + AI enabled
  API->>C: context_hash lookup
  C-->>API: cached (validated) or miss
  API->>AI: generate(task, minimized context)
  AI->>G: attempt 1 (tier order)
  G-->>AI: 429 / 5xx / invalid / valid
  AI->>G: attempt 2..3 (bounded, cooldown)
  AI->>API: validated output + provenance
  API->>C: store
  API-->>U: advisory artifact + model/latency
```

No AI call when `AI_ENABLED=false`. AI never mutates case state.

## 6. Data architecture

- PostgreSQL + PostGIS is the system of record.
- `mode` (`LIVE`/`REPLAY`) on every mutable business record; all queries scoped by mode.
- **Region scope is operational and keyed by `Region.code`:** `users.region_ids` stores LIVE ids as the storage form only; authorization resolves them to codes and accepts every region with the same code in both namespaces (fail closed: `*` unrestricted, empty stays empty, unknown/malformed ids grant nothing, no widening across codes). Applied at principal resolution and token minting (ADR-0015 §2.1 as amended, ADR-0017 §5).
- **Append-only has two REPLAY-only reset exceptions, each behind one named builder, plus the pre-existing seed-reset exemption for seed-owned versioned rows:** a replay reset clears REPLAY scenario rows including REPLAY audit rows and the `documents/REPLAY/**` tree, and purges the REPLAY versioned seed rows (`rule_thresholds`, `priority_weight_versions`) so a rerun is reproducible; the separate seed reset removes only the deterministic seed-owned versioned rows it created, in the mode being re-seeded (ADR-0010 §3, ADR-0014 §7). `LIVE` audit and `LIVE` evidence are never deleted and no admin-created row is touched by either path (ADR-0017 §2).
- **Compliance checklist v1:** one version, three blocking core codes and four advisory codes; `decision` is computed at submission (`PASSED` iff all core items are present and `VALID`), and applicability changes are a version-table change, never a rewrite of stored reviews (ADR-0017 §1).
- **Evaluation export is derived, audit is authoritative:** `GET /export/cases` recomputes per request, including per-case `severity_override_history` read ascending from the `case.severity_override_*` audit rows; no second history table (ADR-0017 §3).
- Unique indexes enforce idempotency (`forecast point+valid_from`, `warning provider+source_id`, `case_key`).
- **Overlay point assignment is derived, not material:** for an overlay `Point`, `weather_alerts.region_id` is a snapshot of the ADR-0018 point-in-polygon rule at ingestion time (SRID 4326, exactly one containing `REGION`, else `NULL`); it is not versioned, while the geometry that enables it is. No new column or index.
- **Overlay events never trigger cases automatically:** the correlation snapshot and scoring inputs exclude registry-declared overlay providers; overlays reach a case only through an audited user quick-open (`POST /cases`, `OFFICIAL_CONTEXT`). Operational region geometry is a seed-owned broad approximation whose widening changes only coordinates, never region ids, codes or scope (ADR-0018 §6-§7).
- Advisory locks for scheduler jobs; optimistic locking (`version`) for case transitions.
- Private local document volume for evidence (`STORAGE_PATH`); DB stores metadata + SHA-256; no public URL, no S3 (ADR-0009).
- No Redis in MVP; in-process single-flight + DB locks are sufficient.
- Small-host PostgreSQL settings: `shared_buffers` ≤ 256 MB, `max_connections` ≤ 25, modest `work_mem`, bounded pools.

## 7. Security architecture

- Browser → Caddy (HTTPS) → API. API is the only authority.
- JWT access + rotating refresh; RBAC and region scope in the service layer.
- Provider API keys only in server environment.
- AI context minimized; no attachments; external text delimited and treated as data.
- CSP, secure headers, CSRF protection, rate limits, upload validation.
- Audit is append-only; AI generations are separated from human decisions.
  The read surface is role-scoped per `specs/06` §2: Admin all rows, Manager by
  derived region scope, Specialist only rows for cases they own; the response
  shape is unchanged and integration health and thresholds stay admin-only
  (ADR-0017 §4).

## 8. Deployment

```text
docker compose:
  db       postgres:16 + postgis
  api      FastAPI (uvicorn/gunicorn)
  worker   APScheduler + same codebase
  web      built React static assets
  caddy    TLS + reverse proxy + static
```

Named volumes: PostgreSQL data plus a private document volume mounted at `STORAGE_PATH` into `api` and `worker` only — never into `caddy` or the web image (ADR-0009). The frontend is built at image-build time and served as static files by Caddy; no Node runtime is deployed. All caches (tile, AI, response) are bounded with explicit entry/size caps and eviction. No Redis, message broker, search cluster or other always-on service is deployed (ADR-0008).

Resource budget on the 2 vCPU / 4 GB reference host (C-18, NFR-09). Per-component figures are planning targets; the whole-stack ceilings are binding:

| Component | Typical idle RSS | Peak budget | Notes |
|---|---|---|---|
| PostgreSQL 16 + PostGIS | ~300 MB | ≤ 768 MB | `shared_buffers` ≤ 256 MB, `max_connections` ≤ 25 |
| API (uvicorn) | ~250 MB | ≤ 640 MB | Bounded pool, pagination, query limits |
| Worker (APScheduler) | ~150 MB | ≤ 512 MB | Single instance, single-flight bounded jobs |
| Caddy (reverse proxy) | ~40 MB | ≤ 96 MB | TLS/HTTP, headers, static fallback |
| Web (nginx static build) | ~10 MB | ≤ 64 MB | Built assets, no Node at runtime |
| OS + page cache + Docker | reserved | ≥ 1 GB | Never allocated to services |
| **Stack total** | **≤ 1.5 GB** | **≤ 2.5 GB** | 4 GB host limit, no OOM kill |

Every service declares a Compose memory limit so a runaway job cannot take down the host; the per-component peak column equals the Compose limit (ceilings, not reservations). The stack must never be OOM-killed at the 4 GB limit and must keep ≥ 1 GB headroom for the OS.

Migrations run as an explicit release step. No auto-migrate in production. Backups: nightly `pg_dump` + storage snapshot. Restore tested once.

## 9. Quality requirements mapping

| Quality | Design response |
|---|---|
| Reliability | Transactions, idempotent jobs, bounded retries, last-good cache, health. |
| Security | RBAC, JWT, CSP, validation, rate limits, private storage. |
| Performance | Indexed queries, pagination, batched ingestion, tile cache, async jobs; targets measured on the 2 vCPU / 4 GB reference host. |
| Resource footprint | Single worker, no Redis, bounded caches, small-host Postgres tuning, remote AI, Compose memory limits. |
| Maintainability | Module boundaries, typed contracts, migrations, ADRs. |
| Observability | Structured logs, request IDs, integration health, AI attempt logs. |
| Reproducibility | Compose, pinned deps, seeds, fixtures, replay reset. |
| Cost | Free providers, caching, budgets, no paid fallback. |

## 10. Risks and technical debt

- Warning coverage for Asia/South America is the largest external uncertainty; adapter + fixtures mitigate.
- Map tile quotas and provider terms can change; cache and attribution are mandatory.
- Single worker is a deliberate MVP limitation; no horizontal scaling guarantee.
- Document scanning/OCR and full-text search are deferred.
- AI quality is not a selection criterion; valid, grounded output is.

## 11. Decisions

See `docs/architecture/decisions/`. Diagrams: `docs/architecture/c4/`, `docs/architecture/models/`.

| ADR | Status | Decision |
|---|---|---|
| `0001-modular-monolith.md` | proposed | Modular monolith, single worker, no distributed queue. |
| `0002-postgres-postgis.md` | proposed | PostgreSQL + PostGIS as the system of record. |
| `0003-ai-gateway-free-tier-routing.md` | proposed | One AI gateway, tiered free-tier routing, no paid fallback. |
| `0004-live-replay-isolation.md` | proposed | Mode column + separate namespaces + reset semantics. |
| `0005-weather-and-map-providers.md` | proposed | Open-Meteo primary, OWM map-only, OpenFreeMap basemap. |
| `0006-multi-agent-development-workflow.md` | proposed | Worktrees, agent roles, concurrency limits, gates. |
| `0007-warning-sources-asia-south-america.md` | accepted (owner, 2026-12-06) | Six zero-key P0 warning sources + GDACS + labelled gap fixtures; coverage gaps explicit (D-18). |
| `0008-minimal-resource-footprint.md` | accepted (owner, 2026-12-06) | 2 vCPU / 4 GB / 20 GB ceiling, per-service memory budget, small-host Postgres tuning, remote-only AI. |
| `0009-private-local-document-storage.md` | accepted (owner, 2026-12-06) | Private named Docker volume at `STORAGE_PATH`, API-only access with RBAC + region scope, no S3, no public URL (D-19). |
| `0010-rule-threshold-configuration.md` | proposed | Region/mode-scoped, append-only `rule_thresholds` with effective dates; alerts pin `threshold_id`; `rule_thresholds` + `weather_alerts.alert_kind`. |
| `0011-warning-version-history.md` | proposed | `weather_alerts` stays the current row; append-only `warning_versions` for every material change, materialized expiry, nullable `valid_to`. |
| `0013-severity-override-and-case-metrics.md` | accepted (owner, 2026-12-06) | Normalized human severity override that never feeds the score; close metrics written once; `lead_time_hours` definition; `GET /export/cases`. |
| `0014-priority-weights-and-shortlist.md` | proposed | Append-only mode-scoped priority weights, explainable components/confidence, total-order shortlist, own-rows-only notifications. |
| `0015-test-user-seeding.md` | accepted (owner, 2026-12-06) | D-24 amendment: optional local-only 6-user demo set; region scope is operational and keyed by code (§2.1, amended). |
| `ADR-0017-phase-1-poc-simplifications.md` | accepted (owner, 2026-12-06; §5 architect, G2 review) | POC checklist v1 (3 blocking + 4 advisory), two REPLAY-only reset exceptions + pre-existing seed exemption, export override history, scoped audit read, region scope by code (D-49…D-53; D-54 403/404 split). |
| `ADR-0018-gdacs-point-warnings.md` | accepted (owner, 2026-12-06; OD-4/OD-5 open) | GDACS `Point` stored as a location (never buffered), assigned to at most one region by point-in-polygon (SRID 4326, unambiguous only); overlays excluded from automatic correlation and scoring; manual quick-open via `POST /cases` linked as `OFFICIAL_CONTEXT`; `geometry_type`/`region_id` and an `overlay` block in the warning read; seeded polygons widened by a measured 0.75° outward offset; refetch-only repair of existing rows. |
