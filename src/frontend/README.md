# Timber Intelligence — Web client

Phase 1 React + TypeScript client for the Timber Intelligence Platform. The
frontend is built into static assets at image-build time and served by nginx;
no Node runtime is deployed (architecture §8, NFR-09).

## Stack

- React 18, TypeScript (strict), Vite 5
- React Router 6 for region-scoped routes
- Tailwind CSS 3 with small local UI primitives
- Vitest + Testing Library for component tests
- Playwright for the demo-path E2E suite in `../tests/e2e`
- No AI client, no provider SDK, no provider keys in the bundle

## Local development

Requirements: Node **20.19+** (or 22 LTS) and npm 10+.

```bash
npm ci
npm run dev
```

Vite serves the app at `http://127.0.0.1:5173`. Requests to `/api` are proxied
to the backend at `http://127.0.0.1:8000`, matching the Caddy route in Docker
Compose. Override the dev target if needed:

```bash
VITE_DEV_API_TARGET=http://127.0.0.1:9000 npm run dev
```

The browser only calls the same-origin `/api/v1` surface. Set
`VITE_API_BASE_URL` only for a deliberate non-default origin; never point it at
a weather, warning or AI provider.

## Commands

```bash
npm test -- --run     # component/unit tests (non-watch)
npm run lint          # ESLint, zero warnings allowed
npm run typecheck     # tsc --noEmit
npm run build         # typecheck + production bundle in dist/
npm run test:e2e      # Playwright, requires browsers (see below)
```

E2E setup once (Playwright is installed at the repository root by the root
`package.json`; this keeps the web image and frontend install lean):

```bash
cd ..
npm ci                       # installs @playwright/test from the root manifest
npx playwright install chromium
cd frontend && npm run test:e2e
```

The Playwright config starts `npm run build && npm run preview` on
`127.0.0.1:4173` and mocks `/api/v1` inside the browser. It does not need a
running backend.

## Docker

```bash
docker build -t timber-web .
docker run --rm -p 8080:80 timber-web
```

Compose builds this directory as the `web` service and Caddy proxies `/api/*`
to the API and everything else to nginx port 80. The image serves:

- `/` and all SPA routes via `try_files ... /index.html`
- `/healthz` for an optional container probe
- immutable caching for hashed `/assets/*`
- revalidation for `index.html`

The Compose healthcheck uses `wget -q -O /dev/null http://127.0.0.1/`.

## Routes

| Route | Screen |
|---|---|
| `/login` | Sign in (no role selector) |
| `/r/:regionCode/workspace` | Workspace (map + accessible table), the region landing |
| `/r/:regionCode/map` | Legacy redirect to `/workspace`, keeping mode and horizon |
| `/r/:regionCode/alerts` | Internal alerts / official warnings |
| `/r/:regionCode/cases` | Opportunities queue |
| `/r/:regionCode/cases/:caseId` | Case detail |
| `/r/:regionCode/contractors` | Contractor directory |
| `/r/:regionCode/catalogue` | Timber catalogue |
| `/r/:regionCode/demands` | Procurement demands |
| `/global/:section` | Read-only global reporting (Overview, Regions, Cases, Orders, Contractors) |
| `/admin/*` | Global administration |

Bare operational links (`/alerts`, `/cases/:id`, …) redirect to the active
region scope. The selected region is written to
`localStorage["timber.active-region"]`, deep-linked in the URL, and defaults to
the first permitted region. The top bar holds one destination switcher whose
first entry is Global and whose remaining entries are the permitted regions.

## UI contracts

- Top bar: product mark, `LIVE`/`REPLAY` badge (Phase 1 is always `LIVE`), a
  persistent `AI OFF` badge, notifications placeholder and user menu.
- Destination switcher: one `tablist` whose first entry is Global and whose
  remaining entries are the permitted regions; `tablist`/`tab` semantics,
  roving tabindex, Arrow/Home/End navigation, selected state conveyed by check
  icon + underline + weight, not colour alone. Global's sections are local
  navigation inside the global panel, never a second chrome band.
- Region sub-navigation: Workspace (the landing), Alerts, Opportunities,
  Contractors, Timber catalogue, Procurement demands.
- Freshness strip: every provider renders `UNKNOWN` until a sourced ingestion
  payload exists. Missing data is never zero and never an all-clear.
- Official warnings carry a distinct badge and provider label; they are never
  merged with internal rule alerts.
- AI controls stay absent except the always-off badge. No AI-generated text is
  rendered in Phase 1.
- All external text is rendered as text; `dangerouslySetInnerHTML` is not used.

## API client

`src/lib/api.ts` wraps `fetch` with:

- `credentials: 'include'` for the HttpOnly refresh cookie;
- a generated `X-Request-ID`;
- bounded 15 s timeout and typed `ApiError` from the `Problem` envelope
  (`code`, `message`, `request_id`);
- `401` notification so the session clears and the auth guard redirects;
- functions for login, refresh, logout, me, health live/ready/integrations and
  region listing, matching `docs/contracts/openapi.yaml` and the health paths in
  `docs/specs/06`.

Access tokens are held in memory only. Refresh tokens stay in HttpOnly cookies.
No secret, provider key or absolute provider URL is part of the bundle.
