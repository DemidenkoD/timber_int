# Timber Intelligence Platform

A specification-driven student project for a fictional luxury-timber acquisition department. Phase 1 is a deterministic weather + sourcing intelligence platform. Phase 2 adds optional, advisory Gemini assistance on the free tier.

**Status:** G1 approved (2026-12-06). Phase 1 is implemented and under G2 review; the local Docker demo is the current target (VPS/OD-05 deferred). Evidence: [`docs/plans/phase-1-g2-evidence.md`](docs/plans/phase-1-g2-evidence.md).

## Read this first

| Document | Purpose |
|---|---|
| [`AGENTS.md`](AGENTS.md) | Operating rules, multi-agent protocol, gates, definition of done |
| [`docs/specs/00-constitution.md`](docs/specs/00-constitution.md) | Non-negotiable invariants |
| [`docs/specs/01-business-context-and-alternatives.md`](docs/specs/01-business-context-and-alternatives.md) | AS-IS / TO-BE A / TO-BE B, alternatives |
| [`docs/specs/03-domain-model-and-business-rules.md`](docs/specs/03-domain-model-and-business-rules.md) | Entities, state machine, BR-01..10 |
| [`docs/specs/04-phase-1-functional-spec.md`](docs/specs/04-phase-1-functional-spec.md) | Phase 1 scope and requirements |
| [`docs/specs/05-phase-2-ai-functional-spec.md`](docs/specs/05-phase-2-ai-functional-spec.md) | Phase 2 advisory AI |
| [`docs/specs/07-external-integrations.md`](docs/specs/07-external-integrations.md) | Provider contracts and limits |
| [`docs/specs/09-gemini-free-tier-and-routing.md`](docs/specs/09-gemini-free-tier-and-routing.md) | Model tiers, quotas, fallback |
| [`docs/specs/10-acceptance-and-traceability.md`](docs/specs/10-acceptance-and-traceability.md) | AC-01..AC-20 and traceability |
| [`docs/architecture/architecture.md`](docs/architecture/architecture.md) | Modules, runtime, deployment |
| [`docs/plans/phase-1-plan.md`](docs/plans/phase-1-plan.md) | Phase 1 milestones and waves |
| [`docs/plans/phase-1-tasks.md`](docs/plans/phase-1-tasks.md) | Task board |
| [`docs/plans/concurrency-plan.md`](docs/plans/concurrency-plan.md) | Multi-agent worktrees, ownership, waves, merge gate |
| [`docs/reviews/G1-review-checklist.md`](docs/reviews/G1-review-checklist.md) | Owner approval checklist |
| [`docs/briefs/timber-intelligence-sdd-brief.md`](docs/briefs/timber-intelligence-sdd-brief.md) | Original business/technical brief |

## Repository layout

| Path | Contents |
|---|---|
| `src/backend/` | FastAPI application, domain modules, worker, Alembic migrations |
| `src/frontend/` | React + TypeScript + Vite app, MapLibre map, UI shell |
| `tests/` | Backend, integration, support and E2E tests |
| `src/fixtures/` | Checked-in provider, seed and replay fixtures |
| `docs/` | All design documentation |
| `docs/specs/` | Requirements and acceptance criteria (`00`–`12`) |
| `docs/plans/` | Task boards, waves and concurrency plan |
| `docs/architecture/` | arc42-lite architecture, C4 diagrams, ADRs |
| `docs/contracts/` | OpenAPI and JSON Schemas |
| `docs/reviews/` | Gate checklists |
| `scripts/` | Repository checks (Phase 1 boundary scan) |

## Confirmed direction

- **Two phases:** deterministic Phase 1 first; advisory Gemini Phase 2 after G2.
- **Five regions:** Amazon Basin; Gulf of Mexico/Mesoamerica; India; China (Yunnan/Guangxi); Southeast Asia.
- **Data:** 30 monitoring points, 30 species, 15 fictional contractors, 11 demands (10 active, 1 paused).
- **Stack:** React + TypeScript + Vite, FastAPI, PostgreSQL + PostGIS, MapLibre, Docker Compose.
- **Weather:** Open-Meteo primary; OpenWeatherMap map tiles only (free tier); 10-minute map/current refresh with caching.
- **Map:** MapLibre + OpenFreeMap.
- **Auth:** one env-seeded operator + JWT access/refresh + server-enforced multi-role RBAC (D-24).
- **AI:** Gemini Developer API free tier only; Gemma 4 for easy tasks, Flash-Lite for middle, Flash/Hydrogen for high-end; no paid fallback.
- **Framework:** AI-assisted SDD (Spec Kit-style workflow + ISO 29148 grammar + arc42-lite/C4/MADR).

## Non-negotiables

- Phase 1 makes zero LLM calls.
- AI never changes state, priority, eligibility, compliance or permissions.
- Missing/expired/unknown mandatory evidence blocks approval.
- Live and replay data never mix.
- No secrets in the repository, browser or logs.
- All people and contractor data is fictional.

## Local demo (Docker Compose)

Prerequisites: Docker Engine + Compose v2. `.env` is required; copy `.env.example` and adjust. For Phase 1 the OWM and Gemini keys are optional — the stack must run without them.

```bash
./app.sh start      # build, migrate, seed an empty DB, wait for health
./app.sh seed       # reload the deterministic demo dataset (idempotent)
./app.sh seed reset # remove only seeded rows, then reload
./app.sh status
./app.sh logs api   # follow all logs if no service is given
./app.sh restart
./app.sh stop       # named volumes are preserved
./app.sh reset      # destructive: removes database/storage volumes
```

`start` seeds only when the `regions` table is empty, so an operator's admin edits
survive a restart. Accounts are seeded from the gitignored root `users.local`
(`users.local.example` is the template): `admin` is the operator, the five
`demo-*` accounts are region-scoped specialists, and any row may carry the
`manager` role (D-106). No password lives in `.env`. Staging uses its own
`users.local` with a single admin row.

- App: `http://localhost:8080` (Caddy → web/API); API health: `http://127.0.0.1:8000/api/v1/health/live`.
- The stack is capped for the 2 vCPU / 4 GB reference host (NFR-09): Postgres `shared_buffers` ≤ 256 MB, `max_connections` ≤ 25, and every service has a Compose memory limit. Check with `docker stats`.
- Slower laptop? Keep the limits — they simulate the target VPS. Do not raise them without an ADR.

## Tests

```bash
make test                             # backend + integration + test-support
make lint                             # ruff + frontend ESLint
make ai-scan                          # Phase 1 boundary scan
cd src/frontend && npm test -- --run      # frontend unit tests
docker compose config --quiet         # Compose validity
```

Tests run on the host through `uv` (`uv run --project src/backend --extra dev …`); the runtime image intentionally has no dev dependencies. Lifecycle itself is checked with `./app.sh start|restart|stop` (AC-19).

## Gates

| Gate | Meaning |
|---|---|
| G1 | Owner approves specs, architecture and plans → implementation may start |
| G2 | Phase 1 accepted and tagged `phase-1-baseline` → Phase 2 may start |
| G3 | Phase 2 accepted; free-tier evidence reviewed |

## Working with agents

1. Read `AGENTS.md` and the relevant spec.
2. Pick a `TODO` task from `docs/plans/phase-N-tasks.md`; claim it before editing.
3. Use one worktree/branch per task; respect file ownership and `[P]` rules.
4. Add tests, update traceability, request review.
5. Never merge without tests and reviewer approval.

## Agent tooling (MCP)

`opencode.jsonc` configures local MCP servers for development. None of them requires a key or a paid service, and all run as on-demand stdio processes (nothing is always-on, so the NFR-09 footprint is unchanged).

| Server | Purpose | Default |
|---|---|---|
| `graft` | Repo symbol graph — `graft_find_code`, `graft_trace_calls`, `graft_file_api`, `graft_repo_map` | enabled |
| `context7` | Current library documentation for FastAPI, SQLAlchemy, React, MapLibre and friends | enabled |
| `playwright` | Browser automation for authoring e2e tests | enabled (optional — the global `chrome-devtools` server also gives agents browser control) |

`graft` is the separate `@nanonets/graft` CLI (`npm i -g @nanonets/graft`). The graph lives in `/graft/`, is rebuilt with `graft build`, and is git-ignored. If the CLI is absent, OpenCode reports that server as unavailable and everything else keeps working. To turn the Playwright MCP server off, add `"disabled": true` to its entry in `opencode.jsonc`; browsers for it are installed with `npx -y @playwright/mcp@latest install-browser chromium`.

## Environment

Copy `.env.example` to `.env` and fill in local values. `.env` is git-ignored and must never be committed. The optional local aliases `GEMINI_KEY` and `openweathermap_key` are accepted; canonical names are `GEMINI_API_KEY` and `OPENWEATHERMAP_API_KEY`. Phase 1 runs with no Gemini key and no OWM key.

## Academic vs engineering documentation

The `docs/architecture/` and `docs/plans/` documents are engineering support for the AI-assisted SDD workflow. They are not intended as an additional academic design deliverable. The academic submission focuses on the organisational analysis, AS-IS/TO-BE comparison, alternatives, risks, KPIs and recommendation described in `docs/specs/01`, `docs/specs/02` and `docs/specs/11`.

## Current next step

W0 and T1-02 are complete. The seed, auth and schema-extension waves are in progress; see [`docs/plans/phase-1-tasks.md`](docs/plans/phase-1-tasks.md) for the live board and dependency waves. Staging uses the same images plus `docker-compose.staging.yml`; see [`deploy/staging/README.md`](deploy/staging/README.md). The exact VPS provider/domain (OD-05) is still deferred, but the 2 vCPU / 4 GB ceiling applies everywhere.
