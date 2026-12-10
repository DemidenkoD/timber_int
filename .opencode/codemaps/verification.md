# Verification map

## Policy

1. During development, run only the affected test paths.
2. Run a full suite at most once per task, at the end, and only when the brief
   asks for it.
3. A full suite that is red only because another task's fixtures have not
   landed is not yours to fix. Report the failing paths and continue.
4. Never run the same command twice with identical input. On the second
   failure, stop and report.
5. Do not start the stack unless the task is explicitly an e2e/stack task.

## Backend

Run from the package root (`src/backend`). The helper sets every per-suite
database URL and the test guards:

```bash
# One module or a few paths
scripts/verify-backend.sh --db timber_t172_test tests/backend/seed

# Full backend suite (wave end only)
scripts/verify-backend.sh --db timber_t172_test --full
```

The helper exports `DATABASE_URL`, `TEST_DATABASE_URL`,
`ACCEPTANCE_TEST_DATABASE_URL`, `ALERTS_TEST_DATABASE_URL`,
`AUDIT_DATABASE_URL`, `AUTH_TEST_DATABASE_URL`,
`CHANGES_TEST_DATABASE_URL`, `EXPORT_DATABASE_URL`,
`FORECAST_TEST_DATABASE_URL`, `OVERVIEW_TEST_DATABASE_URL`,
`REGIONS_TEST_DATABASE_URL`, `REPLAY_TEST_DATABASE_URL`,
`RULES_TEST_DATABASE_URL`, `STOCKPILE_TEST_DATABASE_URL`,
`WORKER_TEST_DATABASE_URL` and `WORKFLOW_DATABASE_URL` to the same database.

Create a task database first (the suite `ensure_test_database` helper often
does it, but a pre-created DB gives clearer failures):

```bash
docker compose exec -T db createdb -U timber timber_t172_test
```

Database rules:

- Local Compose Postgres is on `127.0.0.1:5433`; CI's 5432 is not present.
- Every URL must name a database ending in `_test` or `_t1xx`; the DB guard
  refuses the live `timber` database.
- Use one database per task/agent. Do not share a DB with another running
  suite.
- `REQUIRE_TEST_DB=1` makes an unreachable DB a failure instead of a skip; the
  helper sets it.

Targeted examples:

```bash
scripts/verify-backend.sh --db timber_t172_test \
  tests/backend/stockpile tests/backend/seed tests/backend/replay
```

Lint and format must run from `src/backend`; from the repo root Ruff
misclassifies first-party imports.

```bash
cd src/backend
uv run --extra dev ruff check app migrations ../../tests/backend ../../tests/integration ../../tests/support
uv run --extra dev ruff format --check app migrations ../../tests/backend ../../tests/integration ../../tests/support
```

## Frontend

```bash
# Targeted (fast)
scripts/verify-frontend.sh src/map

# Full suite + typecheck + lint + build (wave end)
scripts/verify-frontend.sh --full
```

Equivalent individual commands:

```bash
cd src/frontend
npx vitest run src/map                 # targeted
npm test -- --run                      # full suite
npx tsc --noEmit
npx eslint src/map --max-warnings 0
npm run build
```

Baselines as of 2026-12-10:

| Suite | Result |
|---|---|
| Frontend full | 541 passed / 55 files |
| Map | 101 passed / 7 files |
| Backend targeted (T1-71 owned) | 867 passed across priority/overview/alerts/shortlist/catalogue/workflow/correlation/models/db |

The backend full suite is intentionally red until T1-72 (seed/replay fixtures)
and T1-78 (acceptance rewrite) land. Do not chase those failures in another
task.

## E2E

Playwright lives in `tests/e2e/` and needs the local stack:

```bash
./app.sh start
cd src/frontend && npm run test:e2e
```

Use it only for the demo path, layout, keyboard/focus and console/network
errors. A screenshot is not evidence for an acceptance criterion that has no
automated test. `tests/e2e/map.spec.ts` contains route-mocked cases; the
historical-layer fixture is documented but must be executed by T1-79 against
the stack.

## Phase boundary and secrets

```bash
make ai-scan                 # no AI provider/SDK/key in Phase 1 paths
make lint                    # backend Ruff + frontend ESLint
```

Never print, read or commit `.env`, keys, tokens, passwords or raw sensitive
documents. Use `.env.example` for field names. `make ai-scan` is required
before G2 evidence.
