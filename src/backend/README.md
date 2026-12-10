# Timber Intelligence — Backend (Phase 1)

FastAPI modular monolith for the deterministic Phase 1 platform. Containers are
built from this directory (`build: ./src/backend` in the root Compose file).

- Python 3.12, FastAPI, SQLAlchemy 2.x, Alembic, PostgreSQL + PostGIS.
- **No AI packages, keys or settings.** `app/` contains no AI import or AI env read (C-01).
- API prefix: `/api/v1`. Health: `/api/v1/health/live`, `/api/v1/health/ready`.

## Layout

```text
src/backend/
  app/
    main.py          # app factory, request-id middleware, error envelope
    core/            # settings, JSON logging, request context, errors
    db/              # lazy engine/session, Base metadata, mode-scoped repository
    models/          # Phase 1 ORM models (specs/03 §2.1-2.4 only)
    api/health.py    # liveness/readiness probes
    integrations/    # provider adapters (Open-Meteo: T1-06a)
    worker/main.py   # idle-safe worker entry point (jobs: T1-06)
  migrations/        # Alembic environment; revisions added by T1-02
  alembic.ini
  Dockerfile
```

Tests live at the repository level in `tests/backend` (owned by the backend
agent).

## Local setup

Configuration is read from environment variables only — no `.env` file is
loaded by the app. Export values yourself or run through Compose:

```bash
export APP_ENV=development
export DATABASE_URL='postgresql+psycopg://timber:timber@localhost:5432/timber'
export JWT_SECRET='local-development-secret'
export STORAGE_PATH='./storage'
```

Install (Python 3.12):

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Run

```bash
# API
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# Worker (idle stub; stops cleanly on SIGTERM)
python -m app.worker.main

# Probes
curl -i http://127.0.0.1:8000/api/v1/health/live
curl -i http://127.0.0.1:8000/api/v1/health/ready
```

The API fails fast if `DATABASE_URL` or `JWT_SECRET` is missing. `/health/live`
never touches the database; `/health/ready` returns `503` with
`{"status": "degraded", "checks": {"database": "unavailable"}, "version": ...}`
when the database is unreachable. No DSN or exception text is returned.

## Test and lint

Run from `src/backend/` with the virtualenv active:

```bash
pytest                                   # uses testpaths = ../tests/backend
pytest ../tests/backend -q               # equivalent explicit form
ruff check app ../tests/backend
ruff format --check app ../tests/backend
```

Tests use only the in-process ASGI client (no network, no database). The
readiness check is exercised by overriding the `get_session` dependency.

Database-backed schema tests are marked `db`:

```bash
pytest                              # unit tests; db tests skip if no database
DATABASE_URL='postgresql+psycopg://timber:timber@localhost:5432/timber_test' \
  pytest -m db                      # requires PostgreSQL + PostGIS
```

The DB tests apply and later downgrade the schema, so point `DATABASE_URL` at a
dedicated test database. Without a reachable `DATABASE_URL` they skip with a
clear reason.

## Migrations

`env.py` reads `DATABASE_URL` from the environment, so no credential is stored
in `alembic.ini`. Offline SQL generation works without a live database:

```bash
alembic upgrade head
alembic upgrade head --sql > migration.sql   # offline mode
alembic downgrade base
alembic revision -m "describe change"        # revisions after 0001
alembic check                                # detect model/migration drift
```

Revision `0001_initial_schema` creates every Phase 1 table (specs/03 §2.1-2.4),
enables `postgis`, and creates the `regions.geometry` `MULTIPOLYGON`/4326 column
with a GiST index. `downgrade base` drops the application tables but never the
PostGIS extension. The migration is reversible; the upgrade/downgrade round trip
is covered by `pytest -m db`.

PostGIS-managed tables in the `tiger`/`topology` schemas and `spatial_ref_sys`
are filtered from autogenerate.

## Docker

```bash
docker build -t timber-api ./src/backend
docker run --rm -p 8000:8000 \
  -e DATABASE_URL='postgresql+psycopg://timber:timber@host.docker.internal:5432/timber' \
  -e JWT_SECRET='local-development-secret' \
  timber-api
```

The runtime image is `python:3.12-slim`, runs as a non-root user (uid/gid
10001), contains no build tooling and listens on port 8000. Compose supplies
the memory limit (NFR-09).
