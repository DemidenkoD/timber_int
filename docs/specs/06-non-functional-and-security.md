# 06 — Non-Functional Requirements and Security

**Status:** approved at G1 (2026-12-06); v0.2 and v0.3 owner-directed amendments, G2 re-acceptance pending · **Version:** 0.3 · **Date:** 2026-12-09

> **v0.2 amendment (2026-12-07, owner-directed):** refocuses Phase 1 on alerts, orders and acquisition cases. Decisions D-60…D-67 are owner-locked; acceptance is AC-24…AC-28. This is a draft delta to an approved baseline and **G2 re-acceptance is pending**.
>
> **v0.3 amendment (2026-12-09, owner-directed):** the order ledger becomes one global per-species stockpile with append-only movements (D-89/D-90), the case lifecycle becomes five states with C-05 gating `IN_TRANSPORT` (D-91/D-97/D-98), and a global ADMIN/MANAGER change log is added (D-94). Section 2 rows and rules below are authoritative for this delta.

## 1. Non-functional requirements

### NFR-01 — Maintainability

- Modular monolith with explicit boundaries: `domain`, `persistence`, `integrations`, `rules`, `workflow`, `api`, `ui`, `ai`.
- The AI module is removable: deleting it and its routes must not break Phase 1.
- API contracts are versioned (`/api/v1`). Database changes use Alembic migrations.
- No business rule duplicated between frontend and backend; the server is authoritative.
- Target: a new developer can run the stack from `README.md` in under 30 minutes.

### NFR-02 — Reliability

- Case transitions are transactional. A transition either commits state + audit + notification or rolls back.
- Ingestion jobs are idempotent, single-flight and bounded-retry (max 3 attempts, exponential backoff with jitter).
- External calls have connect/read timeouts and a circuit breaker.
- Last-good weather data remains readable and is labelled `STALE` with its age.
- Ingestion failure never blocks CRM, catalogue, case or approval screens.
- Scheduler uses a database advisory lock so only one worker runs a job.

### NFR-03 — Security

- HTTPS in deployment; HSTS; secure headers.
- Argon2id password hashing; seeded demo passwords are not reused in production.
- JWT access token (15 min) + refresh token (8 h) in an `HttpOnly`, `Secure`, `SameSite=Lax` cookie; access token kept in memory, not `localStorage`.
- CSRF protection for cookie-authenticated mutations.
- Server-side RBAC and region scoping on every endpoint.
- Input validation with Pydantic; output serialization with explicit schemas.
- File upload: allow-list MIME types, size limit (10 MB), SHA-256, private storage, no executable content, no public URL, malware scan hook (stub acceptable for demo).
- Rate limiting on login, refresh, manual ingestion, exports and AI endpoints.
- Dependency scanning in CI; no known critical vulnerability at release.
- Secrets only from environment; `.env` git-ignored; `.env.example` contains placeholders.

### NFR-04 — Privacy and compliance

- All personal/contractor/communication data is fictional.
- Species distribution is broad region-level only; no exact sensitive coordinates.
- Uploaded evidence is visible only to users with case access.
- AI receives minimized, sanitized text, not arbitrary attachments.
- Retention defaults (configurable): forecasts 90 days; warnings 1 year; audit 1 year; cases 1 year after closure; documents 1 year after closure; AI analyses 1 year; application logs 90 days.
- Deletion/anonymisation procedure is documented; audit records are retained per policy.
- The system does not claim legal certification or provide legal advice.

### NFR-05 — Performance

Measured on the demo dataset (5 regions, 30 points, 30 species, 15 contractors, one stockpile row per stocked species plus the movement ledger):

| Operation | Target |
|---|---|
| Core screen API p95 | ≤ 500 ms |
| Dashboard/region screen render p95 | ≤ 2 s (excluding external tiles/cold start) |
| Case list/detail p95 | ≤ 500 ms |
| Ingestion of 30 points (batched) | ≤ 60 s |
| Rule evaluation after ingestion | ≤ 10 s |
| Map initial render | ≤ 3 s on a normal connection |
| AI logical request deadline | 45 s hard cap |

All targets above are measured on the 2 vCPU / 4 GB reference host defined in NFR-09, running the full Compose stack; they are not promised on slower hardware.

Expensive work is asynchronous. No per-browser external provider calls.

### NFR-06 — Observability

- Structured JSON logs with `request_id`, `user_id` (if authenticated), `route`, `latency_ms`, `status`.
- Health endpoints: `/api/v1/health/live`, `/api/v1/health/ready`, `/api/v1/health/integrations`.
- Metrics: ingestion success/failure, records upserted, stale feeds, case transitions, notification backlog, AI attempts/cooldowns/tokens.
- Audit events for user actions, system rules and AI generations, separately typed.
- Never log secrets, raw documents, full prompts with personal data, or AI keys.

### NFR-07 — Reproducibility

- Docker Compose for API, database, scheduler/worker, frontend, reverse proxy.
- Two targets from the same images and Compose file: local developer/demo and VPS staging with a staging override (D-21). Staging uses its own `.env`, named volumes and seeded data.
- Pinned dependency versions and lockfiles.
- Migrations + seed command + replay fixtures.
- A root lifecycle script (`app.sh`) with `start`, `stop`, `restart`, `status` and `logs` subcommands. `start` is idempotent, builds if needed, waits for a healthy API and exits non-zero on failure; `stop` preserves named volumes; `restart` is `stop` then `start`. The script runs from the repository root, requires only Docker + Compose, and never prints secrets.
- Automated tests run without live provider calls by default.
- `.env.example` documents every variable.
- Backup/restore procedure documented.

### NFR-08 — Cost

- Zero paid AI calls; free-tier Gemini only.
- Open-Meteo free/non-commercial; OWM free map tiles; OpenFreeMap free basemap.
- No paid weather, map, or biodiversity API in the demo path.
- Any non-zero external cost requires owner approval and an ADR.
- Local counters are advisory; the provider is authoritative. Billing-disabled confirmation is a deployment checklist item.

### NFR-09 — Resource footprint (hard ceiling)

- **Host ceiling (hard constraint):** 2 vCPU, 4 GB RAM, 20 GB disk, no GPU; no managed services are assumed. The full stack must run inside this budget — minimum resource use is a requirement, not an optimisation goal. The same ceiling applies to local Docker Compose.
- **Stack memory budget:** PostgreSQL + PostGIS, API, worker, Caddy and the static frontend together use ≤ 1.5 GB RSS at idle steady state and ≤ 2.5 GB RSS at peak demo load (ingestion + dashboard/map + case workflow). The stack must never be OOM-killed at the 4 GB host limit and must keep ≥ 1 GB for the OS and page cache.
- **Disk budget:** the 20 GB disk holds container images, PostgreSQL data, private evidence storage and backups; retention rules (NFR-04) and `pg_dump` retention are sized to fit.
- **Small-host PostgreSQL tuning:** `shared_buffers` ≤ 256 MB, `max_connections` ≤ 25, modest `work_mem` (single-digit MB), and a bounded connection pool per service. Values are set in Compose/config, not left at defaults.
- **Compose memory limits:** every service declares an explicit memory limit, so a runaway job cannot take down the host. Jobs are single-flight and bounded.
- **Bounded caches:** tile, AI and response caches have explicit entry/size caps and eviction; caches are in-process or database-backed, never unbounded in memory.
- **Global reporting rollups:** the `/overview/*` aggregates are read-only SQL over the existing tables with supporting indexes. They add no materialised-view service, cache tier, worker job or container (D-60), so the NFR-09 budget and the forbidden-component list are unchanged.
- **AI is remote:** Gemini Developer API free tier only. No model weights are stored or downloaded, no local inference runtime, no GPU.
- **Forbidden without an owner-approved ADR:** Redis or any message broker; Elasticsearch/OpenSearch or another search cluster; a local model runtime or ML framework in the request path; per-request container spawning; a headless browser in production; unbounded in-memory caches; any extra always-on service.
- **Verification:** AC-18; a dependency audit at release for heavyweight packages (ML frameworks, headless browsers, search/JVM clients); peak-RSS measurement of the running Compose stack in the release checklist (idle and peak); Compose memory limits reviewed in the deployment checklist.

## 2. RBAC matrix

`A` = allowed, `S` = scoped to assigned regions/cases, `—` = denied.

| Action | Admin | Specialist | Manager |
|---|---|---|---|
| View region dashboard, workspace, catalogue and stockpile | A | A | A |
| View contractors; view the global stockpile (region screens show `desired_m3` only) | A | A | A |
| View case | A | S | S |
| Create/edit region, point, threshold, schedule | A | — | — |
| Create/edit species and contractor (never delete; every edit audited) | A | A | A |
| Edit global stockpile `desired_m3` (D-89) | A | — | A |
| Record or reverse a stock movement (D-90) | A | — | A |
| View a stockpile movement history (D-90) | A | — | A |
| Create manual case (`POST /cases`; role **and** `CASE_OPEN` grant, D-65) | A | S | S |
| Assign case | A | S | S |
| Transition `OPEN → IN_PROGRESS` (owner assigned + logged contractor contact) | A | S | S |
| Transition `IN_PROGRESS → IN_TRANSPORT` (D-98 confirmation + passing C-05 review) | — | — | S |
| Transition `IN_PROGRESS → FAILED` (closure reason, D-97) | A | S | S |
| Transition `IN_TRANSPORT → CLOSED` (acquired volume recorded) | — | — | S |
| Log communication / upload evidence | A | S | S |
| Submit compliance review | A | S | S |

| Record/update/clear human severity override on an open case (D-39) | — | S | S |
| Add/edit case species lines while non-terminal (`PUT /cases/{id}/species-lines`, D-63) | A | S | S |
| Set/clear the awarded contractor on a non-terminal case (`PUT /cases/{id}/awarded-contractor`, D-64) | — | S | S |
| Correct a closed case's evaluation metrics — audited adjustment (D-40) | — | — | S |
| View audit trail (`GET /admin/audit`, unchanged by v0.3) | A | S (own cases) | S (regions) |
| View the global change log (`GET /changes`, D-94) | A | — | A |
| Export case history | A | — | A |
| Enable/disable AI, edit model pool | A | — | — |
| Generate AI briefing/draft | A | S | S |
| View AI generation history | A | S | S |
| Reset replay scenario | A | — | — |
| Export case metrics (`GET /export/cases`, D-40/D-43) | A | — | A |
| View contractor shortlist for a case | A | S | S |
| Configure priority weights (`GET`/`PUT /admin/priority-weights`) | A | — | — |
| Read/mark own in-app notifications | A (own) | A (own) | A (own) |
| Global reporting reads (`GET /overview/*`, D-60) | A | S (union of permitted regions; `scope_complete = false`) | A |
| View user directory (`GET /admin/users`; own record via `/auth/me`) | A | Own record only (`/auth/me`) | Own record only (`/auth/me`) |
| Create/manage user accounts (`POST`/`PATCH /admin/users`, D-65) | A | — | — |
| Assign region scope and permissions (`PATCH /admin/users/{id}`, D-65) | A | — | — |

Rules:

- `ADMIN` alone is denied the severity override (D-39 names Specialists and Managers); a multi-role account that also holds `SPECIALIST` or `MANAGER` may proceed. The override is region-scoped on the case region and returns `403` for a wrong role or region, `409` when the case is terminal (`FAILED`, `CLOSED`) or the `version` is stale, and `422` outside `LOW`/`MEDIUM`/`HIGH`/`EXTREME`, for a blank reason, or for a client-supplied provenance field (`human_severity_override_raw`, `severity_override_by`, `severity_override_at`). `UserRole` has no `VIEWER` member: "viewer" means any caller lacking the role.
- Admin cannot confirm an acquisition unless separately granted manager authority; segregation of duties is always enforced (no toggle): `IN_PROGRESS → IN_TRANSPORT` requires a Manager who is not the case owner (D-98 `forbid_owner`), and `IN_TRANSPORT → CLOSED` keeps the same rule.
- A manager cannot confirm (`IN_TRANSPORT`) or close a case they own.
- Region scope is enforced in queries, not only in route guards.
- Direct API calls receive `403` for unauthorized actions; tests cover this.
- Notifications are global user chrome (D-36, D-46): own rows only; a foreign, unknown or other-mode id is `404`, never `403`; no email/SMS (C-14).
- Priority weights are admin-only, mode-scoped and append-only; `PUT` on REPLAY is `409`; a new version never rewrites existing case scores (D-44).
- The contractor shortlist is read-only and region-scoped (`ADMIN` any region, `SPECIALIST`/`MANAGER` own only, `403` out of scope; unknown or other-region case is `404`); no outreach (D-45).
- Setting or clearing `awarded_contractor_id` is an audited field action, not a state transition (D-64). It follows the severity-override role rule — `SPECIALIST`/`MANAGER` in the case region; `ADMIN` alone is `403` — and is rejected with `409` on a terminal case or a stale `version`. It changes no status, priority, compliance decision or shortlist eligibility.
- Case species lines are edited with the **case** `version` token (stale → `409`), only while the case is non-terminal, unique per `(case, species)`, and carry no order reference (D-63, D-89). Lines are not a separate permission: whoever may transition or log against the case may edit its lines, as above.
- `PATCH /stockpiles/{stockpile_id}` edits `desired_m3` only, is global (no region path), role-gated to `ADMIN`/`MANAGER`, mode-scoped and audited; it carries no version token, so the last write wins by design (ADR-0020). `POST /stockpiles/{stockpile_id}/movements` is append-only and `ADMIN`/`MANAGER` only; a movement that would drive `in_stock_m3` below zero is `409`, a movement may be reversed once by a single `CORRECTION` movement with a reason, and no movement is ever edited or deleted (`D-90`). Rows are never deleted.
- **Default read-only posture (D-65):** `users.permissions` defaults to `[]`, which is read-only. The only grant v0.2 defines is `CASE_OPEN`. Effective case creation is the role check **and** the grant: `POST /cases` requires `ADMIN`/`SPECIALIST`/`MANAGER` in scope plus `CASE_OPEN`, and returns `403` when either is missing. The grant never widens role scope or region scope, and it applies only to case creation — case-owner mutations (assign, transitions, communication, evidence, compliance) stay role-scoped exactly as above.
- Seeded accounts (D-24, D-47) are backfilled with `CASE_OPEN` so the demo path is unchanged; accounts created through `/admin/users` start at `[]`. Permissions are never accepted from the client on an operational request and never as a token claim; they are written only by an admin `POST /admin/users` (explicit list, default `[]`) or `PATCH /admin/users/{id}`. The server re-reads `users.permissions` on every request, so a revocation is effective on the next call rather than at token expiry.
- **User administration (D-65):** an admin creates and manages accounts from the Users tab. `POST /admin/users` requires an initial password supplied by the admin; it is hashed with Argon2id and is never returned by a response, never logged and never written to the audit trail (the audit entry records actor, username, display name, roles, region scope, permissions and active state — never the password or its hash). `PATCH /admin/users/{id}` may change `display_name`, `active`, `roles`, `region_ids` and `permissions`; there is no delete. Every admin write is audited. A non-admin caller is `403` before any id is resolved, and an unknown user id is `404`, so no route confirms whether another account exists. Assigning a region outside the caller's own scope is `403` (region authority, not an id lookup).
- **Global reporting reads (D-60):** `GET /overview/*` is the named exception to D-17/D-34 (same family as D-36/D-37/D-43). It is `GET`-only, has no `region_id` path segment, and intersects every query with the caller's permitted regions: `ADMIN` and `MANAGER` see all regions; `SPECIALIST` sees the union of permitted regions and receives `scope_complete = false`. Rows carry a `region_id` key — replaced by `coverage_regions[]` on a contractor summary row (`D-70`), while the stockpile block is explicitly global with no region attribution (`D-89`) — and the envelope carries `scope{regions_included, scope_complete, coverage_note}`, so a partial union is never presented as a global total. Operational mutations stay region-scoped; the reporting exception grants no write.
- **Global change log (D-94):** `GET /changes` is `ADMIN`/`MANAGER` only and global — it is not intersected with region scope, and a `SPECIALIST` is `403` before any row is resolved. It returns one row per audited domain change (actor, timestamp, action, entity, before→after), mode-scoped and filterable by entity type/id, action and time window; authentication/session events (`auth.*`) are excluded; other audited user-management changes stay in the domain stream (D-94). It is a separate read family from `GET /admin/audit`, whose role scope and semantics are unchanged.
- **Stockpile reads (D-89):** `GET /stockpiles` is readable by every authenticated role because the global list is the shared plan; `GET /regions/{region_id}/stockpiles` returns the same rows projected to `desired_m3` only and is region-scoped. Neither read exposes movement history to a Specialist.

## 3. Authentication and session design

- `POST /api/v1/auth/login` → access token (JSON) + refresh token (HttpOnly cookie).
- Access token: 15 min, `sub`, `roles`, `region_ids`, `jti`.
- Refresh: 8 h, rotated on use, stored hashed in DB, revocable.
- Logout revokes refresh token and clears cookie.
- The access token carries **no permissions claim** (D-65): the principal — roles, region scope and `permissions` — is rebuilt from the user row on every request, so grant and revoke are effective immediately rather than at token expiry.
- `GET /api/v1/auth/me` returns `permissions` (the stored grants) and `effective_permissions` (what the server will honour for this account, e.g. `CASE_OPEN` only when the role also permits creation), so the UI disables actions the server would reject.
- A deactivated account (`users.active = false`) is rejected on its next request even with an unexpired access token; refresh is refused and the session ends.
- Failed login: generic message, rate-limited, audited.
- Accounts are seeded from one local file, never from environment variables (**D-106**, amending D-24). `users.local` sits in the repository root, is gitignored, and holds `username`, `display_name`, `roles` (`admin`, `manager`, `specialist`) and the plaintext password; `users.local.example` is the committed template with empty passwords. The seed hashes each password with Argon2id and upserts by username, so a rerun updates the account instead of duplicating it. `USERS_SEED_FILE` moves the path (Compose mounts it at `/users.local`) and `SEED_USERS=false` disables the boot seed. The template carries no secret and the real file is never committed.
- Multiple concurrent sessions for the demo account are allowed; each refresh token is independent and revocable.
- No anonymous or public read-only surface on either target (D-21, D-24). Staging uses its own `users.local` with a single admin row and a unique password; the local file is never copied.
- D-47 (as amended by D-106): the `admin` row is the operator (global scope, `admin` + `manager`); the five `demo-*` rows are local-only `specialist` accounts, each scoped to one LIVE region; any row may carry `manager`. One CLI (`python -m app.auth.seed`) seeds every row from the file; there is no `--demo` flag and no env-only password path.

## 4. Threat model (abbreviated STRIDE)

| Threat | Control |
|---|---|
| Spoofing | Strong password hashing, rate-limited login, short JWT, refresh rotation. |
| Tampering | Server-side validation; append-only audit; immutable decisions; transactional transitions. |
| Repudiation | Actor + request ID + before/after audit; AI generations separated. |
| Information disclosure | RBAC/region scoping, private document storage, no secrets in logs, minimized AI payloads. |
| Denial of service | Rate limits, bounded retries, job locks, query limits, pagination. |
| Elevation of privilege | Server-enforced role checks; no role from client input; tests for IDOR. |
| Prompt injection | External content delimited and treated as data; no tools; schema validation; no permission changes. |
| SSRF | Provider URLs allow-listed; no user-supplied URLs in server fetches. |
| Malicious upload | MIME/size validation, private storage, no execution, checksum, scan hook. |
| XSS | Escape AI and external text; no `dangerouslySetInnerHTML`; CSP. |
| Quota abuse | AI rate limits, per-user budget, single-flight, admin kill switch. |

## 5. Secrets and configuration

| Variable | Purpose | Required |
|---|---|---|
| `DATABASE_URL` | PostgreSQL connection | Yes |
| `JWT_SECRET` | Token signing | Yes |
| `GEMINI_API_KEY` | Gemini free-tier key | Phase 2 only |
| `OPENWEATHERMAP_API_KEY` | OWM map/current overlay | Optional |
| `AI_ENABLED` | Global AI flag, default `false` | Yes |
| `AI_FREE_TIER_ONLY` | Must be `true` | Phase 2 |
| `REPLAY_MODE` | Default mode | Yes |
| `USERS_SEED_FILE` | Path to the local users file, default `users.local` (D-106) | Optional |
| `SEED_USERS` | Seed the users file at boot, default `true` (D-106) | Optional |
| `STORAGE_PATH` | Private evidence storage | Yes |

`.env` and `users.local` are never committed (the latter holds plaintext local passwords for the POC; Argon2id hashes are what reach the database). Production uses a secret manager or host environment. Keys are never returned by an API or rendered in the UI.

**Compatibility aliases:** the existing local `.env` uses `GEMINI_KEY` and `openweathermap_key`. The config loader accepts both these and the canonical names `GEMINI_API_KEY` / `OPENWEATHERMAP_API_KEY`; the canonical names are preferred in new code and documentation.

## 6. Testing strategy

| Layer | Tool | Scope |
|---|---|---|
| Unit | Pytest | Rules, priority, shortlist, state machine, validators |
| Integration | Pytest + Testcontainers/Postgres | Repositories, migrations, ingestion adapters with fixtures |
| Contract | Pytest + JSON Schema | Provider adapters, AI output schemas |
| API | Pytest + httpx | RBAC, validation, transitions, replay isolation; default-deny `POST /cases` without `CASE_OPEN`, grant/revoke immediacy, `/overview/*` scope intersection, `/admin/users` create/patch audit, no password in a response or a log |
| Frontend unit | Vitest | Formatting, state, guards |
| E2E | Playwright | Demo path, AI on/off, live/replay labels |
| Performance | k6 or Locust (optional) | Core screen p95 |

Live provider smoke tests are manual/optional and never run in CI by default. Deterministic fixtures and a controllable clock are mandatory.

RBAC tests cover both directions: an account holding the role but not `CASE_OPEN` gets `403` on `POST /cases`, an account holding both inside its scope succeeds, and a revoked grant gets `403` on the very next call without re-login. `/overview/*` tests assert the scope intersection (admin/manager full, specialist union with `scope_complete = false`, empty scope returns an empty result rather than an all-clear) and that no `/overview/*` route accepts a write. User-administration tests assert that create and patch write one audit row each, that an unknown or out-of-authority user id is `404` and a non-admin caller is `403` before any id is resolved, and that the initial password appears in no response body, no log line and no audit payload (AC-24…AC-28).

## 7. Deployment assumptions

- Single small VPS for the demo with a **hard ceiling of 2 vCPU, 4 GB RAM and 20 GB disk**, no GPU and no managed services assumed (NFR-09). Running on a 2 GB host is a stretch target, not guaranteed; the 2.5 GB peak budget assumes the 4 GB host. Local Docker Compose must meet the same budget.
- Caddy reverse proxy with HTTPS.
- PostgreSQL + PostGIS; no managed service required. Tuned for a small host: `shared_buffers` ≤ 256 MB, `max_connections` ≤ 25, modest `work_mem`.
- One scheduler/worker instance; no distributed queue in MVP.
- No GPU, no local model hosting.
- Every Compose service sets an explicit memory limit so the stack stays within budget (idle ≤ 1.5 GB, peak ≤ 2.5 GB, ≥ 1 GB OS headroom).
- Global reporting (`GET /overview/*`, D-60) is served by the existing API process from SQL and indexes on the existing tables; it adds no service, cache, scheduled rollup or container and stays inside the 2 vCPU / 4 GB budget (NFR-09).
- Backups: nightly `pg_dump` + document storage snapshot; restore procedure tested once.
