# End-to-end tests (T1-20a)

Playwright specs that drive the **real local Compose stack** — no API mocking
except in `role-shell.spec.ts`, which is explicitly a documented fixture.

## Prerequisites

```bash
./app.sh start                 # db, api, worker, web, caddy healthy
export E2E_ADMIN_USERNAME=...  # seeded D-24 operator (never committed)
export E2E_ADMIN_PASSWORD=...
```

The specs need the API on `http://127.0.0.1:8000`. The config builds
`src/frontend` and serves `dist/` on `http://127.0.0.1:4173` with a same-origin
`/api/v1` proxy (`support/serve-dist.mjs`), so the browser sees the exact
production bundle and the real API.

If another lane's in-flight files break `npm run build`, the run stops at the
build — do not patch `src/frontend/` from the QA lane.

## Run

```bash
cd src/frontend && npm run test:e2e
# or, with evidence output:
E2E_REPORT_DIR=/tmp/opencode/evidence-t120a \
E2E_EVIDENCE_DIR=/tmp/opencode/evidence-t120a/screens \
npm run test:e2e
```

Optional environment:

| Variable | Purpose |
|---|---|
| `E2E_BASE_URL` | use an already running server instead of starting one |
| `E2E_API_TARGET` | API origin for the proxy (default `http://127.0.0.1:8000`) |
| `E2E_REPORT_DIR` | HTML/JSON report + artefacts directory |
| `E2E_EVIDENCE_DIR` | write screen-tour screenshots here |
| `E2E_MUTATE=1` | also run the one deliberately mutating workflow spec |

## Specs

| File | Covers | Data changes |
|---|---|---|
| `auth.spec.ts` | anonymous refusal, generic login error, session, roles, no secrets, zero AI requests | none |
| `regions.spec.ts` | region tabs, keyboard, deep link, persistence, no reload | none |
| `map.spec.ts` | NOW/+24h/+48h/+72h vs API, region switch, OWM overlay, attribution, list alternative, LAT-GULF FAILED coverage | none |
| `alerts.spec.ts` | official warnings vs internal alerts, coverage/gaps, provider point rows and global overlay context (never `AREA UNKNOWN` for a point), status filter, "empty is not all-clear" | none |
| `cases.spec.ts` | queue count/filters vs API, filtered-empty state via the owner filter, detail, stale `409`, illegal `409`, compliance PENDING | none (mutation spec skipped by default) |
| `replay.spec.ts` | REPLAY namespace empty, safe `409 REPLAY_DISABLED`, LIVE counts unchanged, UI namespace switch | none |
| `role-shell.spec.ts` | specialist vs manager UI gating (documented fixture, not live API) | none |
| `screens.spec.ts` | tour of all operational/admin screens, no uncaught exception, screenshots | none |

`E2E_MUTATE=1` runs `DETECTED -> UNDER_REVIEW` through the case detail UI on one
LIVE demo case; record the case id and version before/after in the evidence pack.

## Locator rules

- A closed `?` popover (`HelpTip`, D-86) is **not in the DOM**, so a bare
  `getByText` can no longer match explanation copy. If a spec needs the copy,
  open the disclosure first, then scope the query to the opened popover.
- When a page repeats a word in a heading, a badge and a dialog (e.g.
  `PENDING`, `LIVE`, a provider name), scope the locator to the visible container
  (`getByRole('region' | 'dialog', { name })` + `within`) or pass
  `{ exact: true }`; do not rely on a substring matching only one node.

## Deliberately not claimed here

- A full S1/S2 replay rerun needs a REPLAY-configured process (`REPLAY_MODE` +
  `REPLAY_NOW`); the local demo stack is LIVE, so the reset is expected to
  return `409 REPLAY_DISABLED`. Determinism is covered by `tests/backend/replay`.
- Positive approval/close workflows are covered by `tests/backend/workflow`
  (T1-15a) and the case-detail unit tests; the E2E suite only proves the server
  refuses the illegal paths and that the UI never presents a manager action to a
  specialist.
