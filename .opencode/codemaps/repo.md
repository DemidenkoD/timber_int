# Repository map

As of 2026-12-10. Phase 1 is past G1; G2 is not yet passed. Phase 2 code is
blocked until G2.

## Stack

- Backend: Python >= 3.12, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL/PostGIS,
  `uv`, pytest, Ruff.
- Frontend: React 18.3, TypeScript 5.7, Vite 5.4, Tailwind 3.4, MapLibre GL JS
  6.21, Vitest 2.1, Playwright.
- Local runtime: Docker Compose; `./app.sh` is the only supported lifecycle
  entry point.

## Top-level layout

| Path | Contents |
|---|---|
| `src/backend/` | FastAPI app, Alembic migrations, backend `pyproject.toml` |
| `src/frontend/` | React app, Vite config, frontend tests |
| `src/fixtures/` | LIVE/REPLAY seed, replay scenarios, weather/warning fixtures |
| `tests/backend/` | Backend unit/API/DB/acceptance tests (per-module conftests) |
| `tests/integration/` | Provider adapter and persistence integration tests |
| `tests/e2e/` | Playwright tests (need the running stack) |
| `tests/support/` | Shared test support (DB guards, etc.) |
| `docs/specs/` | Requirements, domain rules, acceptance traceability |
| `docs/architecture/` | Architecture and ADRs |
| `docs/contracts/` | Frozen OpenAPI contract (v0.3.0) |
| `docs/plans/` | Task boards; the only claim channel |
| `scripts/` | Phase-1 boundary scan and verification helpers |
| `deploy/` | Deferred staging/VPS deployment material |

Ignore `graft/` (local symbol-graph cache; it contains a copy of the tree),
`node_modules/`, `dist/`, `__pycache__/`, `.venv/`, `.pytest_cache/`,
`.ruff_cache/` and `.git/`.

## Entry points

- Backend app factory: `src/backend/app/main.py` -> `create_app()`.
- Feature router auto-discovery: `src/backend/app/api/router.py`
  (`FEATURE_ROUTER_MODULES`).
- Frontend boot: `src/frontend/src/main.tsx`.
- Frontend routes: `src/frontend/src/App.tsx` (`AppRoutes`).
- Seed CLI: `src/backend/app/seed/__main__.py`; loader:
  `src/backend/app/seed/loader.py`.
- Replay reset: `src/backend/app/replay/service.py`.
- Frozen contract: `docs/contracts/openapi.yaml`.

## Local runtime

- `./app.sh start` builds, migrates, starts and waits for health.
- Compose services: `db` on host `127.0.0.1:5433`, `api` on
  `127.0.0.1:8000`, `web` (Caddy) on `0.0.0.0:8080` by default.
- The API prefix is `/api/v1`.
- Do not use port 5432: CI defaults point there, but the local Compose
  Postgres is 5433.
- `.env` is required by `./app.sh`; never read, print or commit it. Use
  `.env.example` for field names.

## Test databases

Every DB-backed suite accepts a task-specific URL and must never touch the live
`timber` database. Use a per-task database on 5433, for example:

```bash
docker compose exec -T db createdb -U timber timber_t172_test
scripts/verify-backend.sh --db timber_t172_test tests/backend/seed
```

The helper exports the per-suite names (`STOCKPILE_TEST_DATABASE_URL`,
`OVERVIEW_TEST_DATABASE_URL`, ...) to the same database. See
`.opencode/codemaps/verification.md`.

## Gates and phase boundary

| Gate | State |
|---|---|
| G0 brief | passed |
| G1 specs/architecture/plans | passed 2026-12-06 |
| G2 Phase 1 accepted | **not passed** |
| G3 Phase 2 accepted | not started |

Phase 1 must run with zero LLM calls. No Gemini key, AI package, embedding or
generated text in Phase 1 paths. Phase 2 is advisory only and starts only after
G2.

## Commits

- Subagents never commit.
- The orchestrator batches completed work into occasional, topic-sized commits
  (one big topic or a few related topics; roughly a couple per day), never one
  commit per task or file.
- Never stage a file an in-progress task is still writing.
- Never commit `.env`, secrets, local screenshots or `graft/` output.

## First read for a task

1. The task row in `docs/plans/phase-1-tasks.md` (claim, owned paths, AC).
2. The area code map (`backend.md`, `frontend.md` or `domain.md`).
3. The exact spec section and contract path named in the brief.
