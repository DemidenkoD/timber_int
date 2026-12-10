# Frontend map

Root: `src/frontend/src/`. Build: Vite. Tests: Vitest + Testing Library,
colocated `*.test.tsx`. E2E: `tests/e2e/` (Playwright, needs the stack).

## Routes (`App.tsx`, `AppRoutes`)

| Path | Screen |
|---|---|
| `/login` | `pages/LoginPage.tsx` |
| `/` | `LandingRedirect` -> region or global |
| `/r/:regionCode/workspace` | `pages/MapPage.tsx` -> `map/MapPage.tsx` |
| `/r/:regionCode/map` | legacy redirect to `workspace` |
| `/r/:regionCode/alerts` | `pages/AlertsPage.tsx` |
| `/r/:regionCode/cases` | `pages/CasesPage.tsx` |
| `/r/:regionCode/cases/:caseId` | `pages/CaseDetailPage.tsx` |
| `/r/:regionCode/contractors` | `pages/ContractorsPage.tsx` |
| `/r/:regionCode/catalogue` | `pages/CataloguePage.tsx` |
| `/r/:regionCode/stockpile` | `pages/stockpile/RegionStockpilePage.tsx` |
| `/r/:regionCode/demands` | legacy redirect to `stockpile` |
| `/global/overview` | `pages/global/overview/GlobalOverviewPage.tsx` |
| `/global/regions` | `pages/global/regions/GlobalRegionsPage.tsx` |
| `/global/cases` | `pages/global/cases/GlobalCasesPage.tsx` |
| `/global/stockpile` | `pages/stockpile/GlobalStockpilePage.tsx` |
| `/global/orders` | legacy redirect to `stockpile` |
| `/global/contractors` | `pages/global/contractors/GlobalContractorsPage.tsx` |
| `/global/users` | `pages/global/users/GlobalUsersPage.tsx` |
| `/admin/*` | `pages/admin/AdminPages.tsx` + `AdminLayout.tsx` |

## Directory map

| Path | Purpose |
|---|---|
| `lib/` | Typed API clients and shared helpers |
| `pages/` | Region screens, global reporting screens, admin screens |
| `cases/` | Case detail panels (workflow, compliance, documents, notes, stock-gap, shortlist) and `detail/` page sections |
| `map/` | MapLibre workspace map, layers, features, sync, components |
| `changes/` | Change-log client, model, panel, section footer trigger |
| `alerts/` | Alert detail/quick-open panels and helpers |
| `shell/` | Region feed status/context hooks |
| `state/` | Auth and active-region providers |
| `components/` | Layout, auth, notifications, UI primitives, data states |
| `admin/` | Admin page primitives/formatting |
| `test/` | Shared render helpers, fixtures, global reporting stubs |

## API clients

| Client | Contract area |
|---|---|
| `lib/api.ts` | 30-line re-export barrel; importers stay unchanged |
| `lib/api/` | Domain clients split from the old monolith: `auth`, `regions`, `alerts`, `priority`, `cases`, `contractors`, `notifications`, `map`, `audit`, `admin`, `caseExport`, plus internal `http`/`errors`/`session`/`contract` |
| `lib/apiCases.ts` | Case detail/workflow mutations |
| `lib/apiGlobal.ts` | `/overview/*` reporting reads |
| `lib/apiStockpile.ts` | `/stockpiles`, region stockpiles, movements |
| `lib/apiWorkspace.ts` | `/regions/{id}/workspace` and nested workspace types |
| `lib/apiUsers.ts` | Admin user reads/writes |
| `lib/jsonRequest.ts` | Fetch wrapper, error envelope, auth header |
| `lib/loadable.ts` | Loading/loaded/error state helper |
| `lib/format.ts`, `formatLabels.ts`, `severity.ts` | Formatting and labels |
| `lib/currentRegion.ts`, `regions.ts` | Region selection/helpers |

The server is the authorization boundary. Client role checks only shape the UI;
every mutation still handles `403`/`422`/`409` from the API.

## Map (`src/frontend/src/map/`)

| File | Purpose |
|---|---|
| `MapPage.tsx` | Workspace map orchestration, data loads, layer toggles, error strips |
| `features.ts` | GeoJSON feature builders; point-first cases, labelled centroid fallback, D-100 AREA UNKNOWN grouping |
| `layers.ts` | Layer ids/definitions and default visibility (historical layer off) |
| `sync.ts` | MapLibre sources/layers, marker styling, interaction |
| `MapCanvas.tsx` | MapLibre canvas lifecycle |
| `components/FeatureInspector.tsx` | Selected-feature popup, case/historical labels, AREA UNKNOWN note |
| `components/FeatureTable.tsx` | List/table alternative; follows layer toggles |
| `components/WorkspaceLegend.tsx` | Legend, counts, layer toggles |
| `components/WorkspaceCounts.tsx`, `WorkspaceBoard.tsx` | Workspace counts/board |
| `components/AcquisitionBar.tsx`, `AlarmFollowBar.tsx` | Selected-case/alert actions |
| `time.ts`, `forecast.ts` | Time selector and forecast summaries |

Rules: active cases are `OPEN`/`IN_PROGRESS`/`IN_TRANSPORT`; `FAILED`/`CLOSED`
are a separate off-by-default historical layer; a null point uses the documented
centroid offset with an explicit `LOCATION UNKNOWN — centroid fallback`, never a
guessed coordinate; warnings without usable geometry group into one counted
`AREA UNKNOWN` marker (D-100).

## Change log (`src/frontend/src/changes/`)

`SectionChangeLog.tsx` is the footer trigger used by the region Cases page,
Global Cases page, and both Stockpile pages. `ChangeLogPanel.tsx` is the
ADMIN/MANAGER side sheet; `client.ts` calls `GET /changes`; `model.ts` handles
paging and section filters. `auth.*` events are excluded by the server.

## Stockpile screens

- `pages/stockpile/GlobalStockpilePage.tsx`: global rows, desired edit,
  movements, change log; ADMIN/MANAGER write controls, readers see all derived
  quantities.
- `pages/stockpile/RegionStockpilePage.tsx`: species + `desired_m3` only.
- `pages/stockpile/StockRowDetail.tsx`, `model.ts`, `testFixtures.ts`: row
  detail and fixtures.
- Legacy `/demands` and `/global/orders` redirect to the stockpile routes.

## Tests and commands

```bash
cd src/frontend
npx vitest run src/map                 # targeted
npm test -- --run                      # full suite (currently 541)
npx tsc --noEmit
npx eslint src/map --max-warnings 0
npm run build
```

Or batch with `scripts/verify-frontend.sh src/map`.

Baselines as of 2026-12-10: full frontend **541** tests / 55 files; map **101**
tests / 7 files. Do not treat a baseline as a reason to weaken a test.

## Current gaps (2026-12-10)

- Alerts v0.2 panel is **fixed** (T1-82): `AlertDetailPanel` renders
  `matching_stock` with `desired_m3`, and `apiWorkspace.ts` exposes v0.3
  `stock`/`matching_stock`. Remaining follow-ups: remove the deprecated
  `OrderOption`/`orders` prop from `cases/CreateCaseDialog.tsx`, after which the
  stale `WorkspaceResponse.orders` field can be dropped from any remaining map
  fixture.
- `pages/global/regions/GlobalRegionsPage.tsx` gates its body on
  `period_start`/`period_end`, which the v0.3 `/overview/regions` response no
  longer returns. The page would render blank against a live API. Reported to
  the owning session; do not edit from another lane.
