# End-to-end tests (T1-20a, rewritten by T1-79)

Playwright specs that drive the **real local Compose stack** — no API mocking
except in `role-shell.spec.ts` and the first block of `stockpile.spec.ts`,
which are explicitly documented fixtures. `map.spec.ts` also carries one
documented fixture block for the historical case layer.

## Prerequisites

```bash
./app.sh start                 # db, api, worker, web, caddy healthy
# demo credentials: gitignored root `users.local` (D-106), template
# `users.local.example`. The specs log in as the `admin` row.
# CI may instead set both E2E_ADMIN_USERNAME and E2E_ADMIN_PASSWORD.
```

Credentials are read from `users.local` at the repo root (override the path with
`USERS_SEED_FILE`, the same variable the backend seed uses). The file is never
committed and no password is printed.

The specs need the API on `http://127.0.0.1:8000`. The config builds
`src/frontend` and serves `dist/` on `http://127.0.0.1:4173` with a same-origin
`/api/v1` proxy (`support/serve-dist.mjs`), so the browser sees the exact
production bundle and the real API. The production build runs React outside
StrictMode, so mount effects (including the map's case reads) fire once.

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
| `E2E_MUTATE=1` | also run the deliberately mutating case and stockpile legs |

## Specs

| File | Covers | Data changes |
|---|---|---|
| `auth.spec.ts` | anonymous refusal, generic login error, session, roles, no secrets, zero AI requests | none |
| `regions.spec.ts` | region tabs, keyboard, deep link, persistence, no reload | none |
| `map.spec.ts` | region switch, OWM overlay, attribution, list alternative, LAT-GULF FAILED coverage, plus a documented fixture for the point-first active cases and the **off-by-default FAILED/CLOSED historical layer** (one read per explicit toggle, list follows the toggle) | none |
| `alerts.spec.ts` | official warnings vs internal alerts, coverage/gaps, provider point rows and global overlay context (never `AREA UNKNOWN` for a point), status filter, "empty is not all-clear" | none |
| `cases.spec.ts` | queue count/filters vs API, filtered-empty state, `STALE_VERSION` + `ILLEGAL_TRANSITION` refusals, per-state form requirements (D-98 confirmation on `IN_TRANSPORT`, reason on `FAILED`, close volume/effort/line sums), terminal cases hide actions, Cases change-log footer (ADMIN/MANAGER, global scope) | none by default; three lifecycle legs under `E2E_MUTATE` |
| `case-notes.spec.ts` | append-only notes panel matches the server, separate from the communication timeline, no edit/delete, no write on view | none |
| `stockpile.spec.ts` | legacy `/global/orders` and `/demands` redirects, global table incl. a Surplus, region desired-only projection, role-visible controls (documented fixture), real-stack read vs API, Stockpile change-log footer; desired edit and use-stock + exact reversal under `E2E_MUTATE` | none by default; two stockpile legs under `E2E_MUTATE` |
| `replay.spec.ts` | REPLAY namespace empty, safe `409 REPLAY_DISABLED`, LIVE counts unchanged, UI namespace switch | none |
| `role-shell.spec.ts` | specialist vs manager gating on the five-state matrix, and the change-log footer (absent and no `/changes` read for a specialist, present for a manager) — documented fixture, not live API | none |
| `screens.spec.ts` | tour of all operational/admin/global screens, no uncaught exception, screenshots | none |

`E2E_MUTATE=1` runs, on fresh seed data:

- `IN_PROGRESS -> IN_TRANSPORT` with the D-98 confirmation reference/date, and
  the stored confirmation is re-read;
- `IN_TRANSPORT -> CLOSED` with reason, acquired volume, effort and per-line
  sums, then the terminal read-only surface;
- `IN_PROGRESS -> FAILED` with a reason, then the terminal read-only surface;
- a desired-target edit that is verified and then **restored** to the seeded
  figure;
- one production-use movement plus its exact `CORRECTION` reversal, which
  restores the seeded in-stock figure.

Record the case/stockpile id and version before/after in the evidence pack
(`test.info().annotations` carries them into the report). Re-run `./app.sh seed`
between mutating runs: the second run skips a leg whose seed row was consumed.

## Seed dependencies (T1-72)

The default suite derives every region, case, count and stock value from the
API; nothing is pinned to a fixture row. The mutating legs and the read-only
per-state assertions need:

- 8 LIVE cases: 2 `CLOSED` (with acquired volume), 2 `IN_TRANSPORT` (PASSED
  review + confirmation), 2 `IN_PROGRESS` (owner + contractor contact), 2
  `OPEN`;
- **no `FAILED` case is seeded** — `FAILED` is only reachable through the
  `E2E_MUTATE` leg, which is where its terminal surface is asserted;
- at least one `IN_PROGRESS` case owned by someone other than the E2E operator
  (D-98 segregation of duties on the transport edge); otherwise that mutating
  leg skips with an explicit reason;
- one global stockpile row per `(mode, species)`, and at least one row with
  `in_stock_m3 >= 1` for the use-stock leg;
- the five operational regions and the seeded change-log rows the panel pages.

## Locator rules

- A closed `?` popover (`HelpTip`, D-86) is **not in the DOM**, so a bare
  `getByText` can no longer match explanation copy. If a spec needs the copy,
  open the disclosure first, then scope the query to the opened popover.
- When a page repeats a word in a heading, a badge and a dialog (e.g.
  `PENDING`, `LIVE`, a provider name), scope the locator to the visible container
  (`getByRole('region' | 'dialog', { name })` + `within`) or pass
  `{ exact: true }`; do not rely on a substring matching only one node.
- The case-detail version token is the page-header description (`Version N.`),
  not a badge inside `#case-summary` (T1-84).

## Deliberately not claimed here

- A full S1/S2 replay rerun needs a REPLAY-configured process (`REPLAY_MODE` +
  `REPLAY_NOW`); the local demo stack is LIVE, so the reset is expected to
  return `409 REPLAY_DISABLED`. Determinism is covered by `tests/backend/replay`.
- The `OPEN -> IN_PROGRESS` assign edge is not walked in the browser: its
  server guard needs a logged contractor communication, which the seed does not
  guarantee for an `OPEN` case. The edge is covered by
  `tests/backend/workflow` and the case-detail component tests.
- Server-side authorization for the change log (`403` for a specialist) is
  covered by the backend changes tests and the component tests; the browser spec
  proves the specialist is never offered the trigger and never sends the read.
