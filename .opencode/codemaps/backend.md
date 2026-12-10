# Backend map

Root: `src/backend/`. App package: `src/backend/app/`. Migrations:
`src/backend/migrations/versions/`.

## Request path

1. `app/main.py` -> `create_app()` mounts `/api/v1`, health and the feature
   router.
2. `app/api/router.py` imports every module in `FEATURE_ROUTER_MODULES` that
   exists and expects a module-level `APIRouter` named `router`. Add a new
   feature by creating `<module>/routes.py` and adding its dotted path there.
3. Routes depend on `app.db.session.get_session`, `app.auth.dependencies` and
   the module service. Mutations write the domain row, audit row and any
   notification in one transaction.

## Feature modules

| Path | Purpose |
|---|---|
| `app/auth/` | JWT login/refresh/logout, roles, region scope, admin users, `users.local` seed (D-106), password hashing, rate limit |
| `app/regions/` | Region hierarchy, points, geometry, region reads/admin writes |
| `app/catalogue/` | Species catalogue, distributions, region species reads, admin import/CRUD |
| `app/contractors/` | Contractor directory, capabilities, contacts, coverage |
| `app/correlation/` | Case creation from alerts/conditions, case list/detail reads, species lines |
| `app/workflow/` | Five-state transitions, compliance reviews, evidence, notes, communications, severity/metrics, close metrics |
| `app/cases/` | Canonical case status vocabulary and derived outcome (`status.py`); no second copy |
| `app/priority/` | Priority weights, score components, stock-gap v2 formula, auto-create threshold |
| `app/stockpile/` | Global per-species stockpile: derivation, reads, desired edit, movements |
| `app/changes/` | `GET /changes` global ADMIN/MANAGER change log (D-94) |
| `app/overview/` | Global/region/case/contractor reporting projections |
| `app/alerts/` | Internal alerts, workspace projection, alert detail, impact classification |
| `app/rules/` | Threshold rules, hazard classification, alert emission |
| `app/warnings/` | Official warning ingestion, geometry, health, queries, assignment |
| `app/integrations/open_meteo/` | Forecast adapter routes/health |
| `app/integrations/owm/` | OpenWeatherMap provider adapter |
| `app/map_tiles/` | Server-side OWM tile proxy/cache |
| `app/seed/` | Deterministic LIVE/REPLAY fixture loader, ids, coverage report, replay cases |
| `app/replay/` | Scenario clock, REPLAY reset/purge, reset routes |
| `app/notifications/` | In-app notification reads/mark-read |
| `app/audit/` | `/admin/audit`, `/admin/integrations` |
| `app/export/` | Case CSV export |
| `app/shortlist/` | Contractor shortlist for a case |
| `app/worker/` | Scheduled forecast/warning/pipeline jobs |
| `app/storage/` | Evidence file storage |
| `app/core/` | Settings, errors, logging, request context |
| `app/db/` | Session/engine/repositories |
| `app/models/` | SQLAlchemy models and enums |
| `app/api/` | Health and router aggregation |

## Route families

| Method + path | Module |
|---|---|
| `POST /auth/login`, `/auth/refresh`, `/auth/logout`; `GET /auth/me` | `auth/routes.py` |
| `PATCH /admin/users/{user_id}` (+ list/create) | `auth/admin_routes.py` |
| `GET /regions`, `/regions/{id}`, `/regions/{id}/points`, `/regions/{id}/weather/forecast` | `regions/routes.py` |
| `GET /regions/{id}/alerts`, `/regions/{id}/workspace`, `/regions/{id}/alerts/{alert_id}` | `alerts/routes.py`, `alerts/workspace_routes.py` |
| `GET /regions/{id}/species`, `/regions/{id}/species/{species_id}`; admin species CRUD/import | `catalogue/routes.py` |
| `GET /regions/{id}/contractors`; contractor read/create/update/contacts | `contractors/routes.py` |
| `GET /regions/{id}/cases`, `GET /cases/{id}`, `POST /cases` | `correlation/routes.py` |
| `POST /cases/{id}/transition`; species lines, award, communications, notes, documents, compliance | `workflow/routes.py` |
| `GET /regions/{id}/cases/{case_id}/shortlist` | `shortlist/routes.py` |
| `GET /stockpiles`, `GET /regions/{id}/stockpiles`, `PATCH /stockpiles/{id}`, `POST/GET /stockpiles/{id}/movements` | `stockpile/routes.py` |
| `GET /changes` | `changes/routes.py` |
| `GET /overview/overview`, `/regions`, `/cases`, `/contractors` | `overview/routes.py` |
| `GET /notifications`; mark read/read-all | `notifications/routes.py` |
| `GET /admin/audit`, `/admin/integrations` | `audit/routes.py` |
| `GET/PUT /admin/priority-weights` | `priority/routes.py` |
| `GET/PUT /admin/thresholds` | `rules/routes.py` |
| `GET /admin/species` (+ CRUD/import) | `catalogue/routes.py` |
| `POST /replay/reset` | `replay/routes.py` |
| `GET /export/cases` | `export/routes.py` |
| `GET /map-tiles/owm`, `/map-tiles/owm/{layer}/{z}/{x}/{y}.png` | `map_tiles/routes.py` |
| `GET /health/live`, `/health/ready` | `api/health.py` |

The frozen contract is `docs/contracts/openapi.yaml` (v0.3.0). If code and
contract disagree, stop and report; do not invent a field.

## Models and enums

- `app/models/enums.py`: `Mode` (`LIVE`/`REPLAY`), `OpportunityStatus` (exactly
  `OPEN`, `IN_PROGRESS`, `IN_TRANSPORT`, `FAILED`, `CLOSED`), `UserRole`
  (`ADMIN`, `MANAGER`, `SPECIALIST`), compliance/approval/impact/warning enums.
- `app/models/cases.py`: `AcquisitionOpportunity`, `CaseSpeciesLine`,
  `ComplianceReview`, `Communication`, case notes, evidence.
- `app/models/stockpile.py`: `SpeciesStockpile` (one per `mode`+species,
  `desired_m3`) and `StockpileMovement` (signed `quantity_m3`, append-only).
- `app/models/reference.py`: regions, points, species, distributions,
  restrictions.
- `app/models/priority.py`, `rules.py`, `system.py`, `weather.py`,
  `contractors.py`.

## Lifecycle and stockpile owners

- Five-state vocabulary, terminal/ongoing sets, `derive_outcome`,
  `count_awaiting_approval`: `app/cases/status.py`. Never copy these sets.
- Transition matrix and guards: `app/workflow/matrix.py`; checklist:
  `app/workflow/checklist.py`.
- Stock derivation (read-time, no stored derived quantity):
  `app/stockpile/derivation.py`; movement write/floor/reversal:
  `app/stockpile/service.py`.
- Change log filtering (`auth.*` excluded before paging):
  `app/changes/service.py`.

## Migrations

One forward-only baseline: `0001_baseline` (`down_revision = None`) creates the
whole current schema (PostGIS extension, enums, CHECKs, partial/unique indexes,
the two `case_reference_number_*` sequences). It was squashed from
`0001_initial_schema` … `0011_retire_demands` on 2026-12-10 (D-105); older
revision names in docs are history, not files. The `downgrade()` drops what the
baseline creates, so `downgrade base` → `upgrade head` is a supported
round-trip. Migration heads are orchestrator-owned; do not branch or edit an
applied revision.

## Backend tests

`tests/backend/<module>/` mirrors the feature modules. DB suites have their own
`conftest.py` with a task-specific URL (`STOCKPILE_TEST_DATABASE_URL`,
`OVERVIEW_TEST_DATABASE_URL`, `WORKFLOW_DATABASE_URL`, ...); the shared
`DATABASE_URL` default in `tests/backend/conftest.py` is only a fallback.
`tests/backend/db/db_guard.py` refuses non-test database names and provides
`reset_public_schema` because forward-only migrations cannot downgrade to base.

Run from `src/backend` (the package root), not the repository root:

```bash
scripts/verify-backend.sh --db timber_t172_test tests/backend/seed
scripts/verify-backend.sh --full        # only at the end of a wave
```

## Conventions and pitfalls

- Every query and write is `mode`-scoped; LIVE and REPLAY never mix.
- Server-enforced RBAC on every mutation; hiding a UI control is not auth.
- Compliance is a hard gate; missing/expired/UNKNOWN evidence blocks transport
  and close.
- No AI import or provider call in Phase 1 paths (`make ai-scan`).
- Use exact `Decimal` arithmetic for m³; do not use float.
- A missing value is not zero: keep `UNKNOWN`/`PARTIAL` visible.
- Ruff must run from `src/backend`; from the repo root it misclassifies
  first-party imports.
