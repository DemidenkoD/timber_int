# Phase 1 — G2 Evidence Pack

**Status:** **G2 was accepted** by the project owner on 2026-12-08, on the v0.2
tree. That tag is **not present in this repository**: D-103 squashed the history
to one `baseline` commit, so the tag object did not survive. The v0.3 addendum
(§10) is the tree now offered for acceptance; when the owner accepts it, the
annotated tag `phase-1-baseline` is cut at that commit. Until then Phase 2 stays
blocked.

The tag was first cut on 2026-12-07 at `baseline` during the earlier G2 pass, before
the owner's alerts → orders → cases refocus (T1-38…T1-51) and the workspace
refinements (T1-52…T1-60) moved the tree twelve commits forward. It is **re-cut**
here so the baseline names the accepted tree; that re-cut is recorded as `D-84`
rather than rewritten quietly. Phase 2 stays blocked until G3 planning is approved;
no Phase 2 code exists in this tree. The product
was re-focused on alerts → orders → cases (ADR-0019, D-60…D-72, AC-24…AC-28) and
the whole pack below is the **post-refocus** evidence: the backend, frontend,
acceptance and real-stack E2E numbers were all re-run on the v0.2 tree. Of the
ACs that predate the refocus, AC-02, AC-09, AC-17 and AC-20 are re-exercised by
the real-stack E2E suite (map and warnings, auth and namespace isolation,
replay isolation, accessibility/parity) and AC-18 by the `docker stats`
measurement in §4 — not by a separate acceptance pass, and it is written that
way rather than claimed wholesale. Tagging needs
one thing only: the owner's confirmation or veto of D-68…D-83 and PD-11…PD-13 —
given on 2026-12-08 together with the tag decision.

## 1. What G2 means

G2 = Phase 1 accepted and tagged, with zero AI calls verified (AGENTS.md). This
pack is the evidence an owner or reviewer needs to accept it without re-running
everything from memory. It links the board (`docs/plans/phase-1-tasks.md`), the
traceability rows (`docs/specs/10`), the decisions (`docs/specs/12`) and the
frozen contract (`docs/contracts/openapi.yaml`).

## 2. Gate evidence

| Check | Command | Result |
|---|---|---|
| Phase 1 boundary (no AI import/call) | `make ai-scan` | `Phase 1 boundary clean.`; the rebuilt stack logs zero AI-provider mentions and the browser E2E asserts zero AI requests |
| Lint | `make lint` | ruff + ESLint (`--max-warnings 0`) clean |
| Frontend unit | `cd src/frontend && npm test -- --run` | **503 passed / 49 files** |
| Backend + acceptance | see §6 | **1510 passed** |
| Integration + support | see §6 | **432 passed** (358 integration + 74 support) |
| Frontend build | `npm run build` | green (pre-existing >500 kB MapLibre chunk advisory only) |
| Real-stack E2E | `npx playwright test --config tests/e2e/playwright.config.ts` | **31 passed, 2 skipped** (both opt-in `E2E_MUTATE`), 0 failed (39.0 s) on the rebuilt stack with the v0.2 workspace, the one-line integration health, the case references and migration `0009` |
| Contract | YAML parse, duplicate-key scan, response check | 0.2.0, 66 paths / 76 operations / 195 schemas, 0 duplicate keys, 0 dangling refs |
| Migrations | `docker compose exec api alembic current` / `heads` / `check` | `0009_case_reference (head)`, single head, "No new upgrade operations detected." |
| Seed | `./app.sh seed` | exit 0, `RESULT: PASS (all five floors met in every region)` |
| Stack health | `docker compose ps` + `/health/live`, `/health/ready` | api, worker, db, web, caddy healthy; both probes 200 |

Final full backend run: see §6 (filled after the last task lands).

## 3. Demo script (local Compose, v0.2)

1. `./app.sh start` — builds, migrates to `0007`, waits for health; `./app.sh seed`
   is the explicit idempotent reload and prints the per-region coverage table.
2. Open `http://localhost:8080`, sign in with the seeded operator (`ADMIN_*`).
3. **Global tab** (first, visually distinct from the region tabs): Overview shows
   month/quarter/year m³ totals, separate GLOBAL and REGIONAL coverage graphs and
   the region activity table. With an admin or manager the scope is complete; a
   specialist sees the union with **Partial view — n of m regions** and the
   server's `coverage_note`. Cases switches Ongoing/Success/Failed on the derived
   outcome; Orders shows one GLOBAL ledger plus one per region and never a
   combined total; Contractors shows derived performance with its denominators;
   Users (admin only) creates and edits accounts and grants `CASE_OPEN` — no
   delete, and the password never comes back.
4. **Region workspace**: the **map leads** — full content width at the top of the page and most of
   the viewport, with a compact legend strip directly under the canvas (hover or focus a legend
   label for its full description, count and honest state; click to toggle the layer). Then the
   impactful-alert list, then the open-case list, stacked so unequal lengths cannot read as
   misaligned columns. Only warning zones, approximate internal-alert zones and case points are
   drawn; region geometry, monitoring points, contractor coverage and the OWM raster overlay stay
   off. There is **no forecast time selector** (`D-78`): the page reads the current horizon, while
   the acquisition window offers Active now / Next 24h / Next 72h / All. The lens line states how
   many advisory, context and unknown alerts are hidden and offers **Show all**; a failed feed
   says `UNKNOWN`, never `0`.
5. **Alert popup**: classification basis (the threshold row for an internal
   alert, the event-type map for an official warning), provider and fetched-at,
   weather evidence or explicit "no evidence", candidate species and matching
   orders with remaining m³.
6. **Create case**: from an alert or from the workspace, with one to twenty
   species lines; exceeding an order is flagged and never blocked; the reason is
   required and recorded.
7. **Case detail**: append/edit lines against the case `version` (a stale version
   returns `409`), award a contractor, close with per-line acquired volumes that
   must sum to the case total, then the derived outcome flips to `SUCCESS` or
   `FAILED`. A terminal case is read-only.
8. **Compliance** still gates approval: a missing core item blocks it and names
   the code; fixing it allows approval; every transition is audited.
9. **REPLAY**: the REPLAY namespace has its own region ids and synthetic rows;
   a LIVE id is never a REPLAY key; reset returns `409 REPLAY_DISABLED` in this
   LIVE-configured stack and mutates nothing.
10. **AI**: no AI surface exists in Phase 1 and no AI request is made.

## 4. Resource budget (AC-18)

Re-measured on the rebuilt v0.2 stack (2026-12-07 16:40 UTC) after the ingestion
tick and more than five idle minutes. Compose `cpus` quotas sum to 2.00 cores
(db 0.40, api 0.80, worker 0.65, web 0.10, caddy 0.05) and memory limits to
2080 MiB.

| Container | Idle RSS | Limit |
|---|---:|---:|
| api | 262.10 MiB | 640 MiB |
| worker | 87.04 MiB | 512 MiB |
| db (PostGIS) | 513.20 MiB | 768 MiB |
| web | 18.16 MiB | 64 MiB |
| caddy | 47.16 MiB | 96 MiB |
| **Timber total** | **927.66 MiB ≈ 0.91 GiB** | **2080 MiB** |

| Metric | Value | Limit |
|---|---|---|
| Idle stack | 0.91 GiB | ≤ 1.5 GB idle |
| Headroom on a 4 GB VPS | 3.09 GiB | ≥ 1 GB |
| CPU quota / idle load | 2.00 cores / ≈ 2.7 % of one core | 2 vCPU |
| Stack disk | ≈ 3.0 GB (images 1.55 GB + pgdata 1.45 GB) | 20 GB |

A separate Langfuse development stack runs on the same Docker host (~3.6 GiB)
and is **excluded** from this measurement per the pack; it must not co-reside on
the 4 GB demo VPS. Evidence: `/tmp/opencode/t142/` (`stats-idle.txt`, `disk.txt`,
`e2e-evidence2.log`).

## 5. Zero-AI evidence

- `make ai-scan` and `./scripts/check_phase1_boundaries.sh` pass on the v0.2 tree.
- The rebuilt stack's logs contain **zero** AI-provider or generation mentions, and
  the browser E2E asserts that no AI-provider request leaves the page and that no
  `GEMINI`/key-shaped field appears in a response.
- No Gemini package or key is required by any Phase 1 path; `.env.example` keeps
  them optional and the demo runs with them unset.
- The v0.2 features added in this wave (impact lens, ledger, case lines, global
  reporting, users) are deterministic server derivations; none of them calls a
  model, and the acceptance suite asserts the same results with AI absent.

## 6. Final full test run (2026-12-08, v0.2)

Run sequentially on isolated databases — every suite pins its own `_test`/`_t1xx`
DSN, because two suites on one database reset the schema under each other.

| Layer | Command | Result |
|---|---|---|
| Backend (all packages, incl. acceptance) | `pytest tests/backend` | **1510 passed** in 622 s |
| Integration (adapters, OWM, warnings, jobs) + support | `pytest tests/integration tests/support` | **432 passed** (358 + 74) |
| Frontend unit | `npm test -- --run` | **503 passed / 49 files** |
| Real-stack E2E | `npx playwright test --config tests/e2e/playwright.config.ts` against the rebuilt Compose stack | **31 passed, 2 skipped, 0 failed** (39.0 s) |
| Lint | `make lint` | ruff + ESLint clean |
| Phase 1 boundary | `make ai-scan` | clean |
| Migrations | `alembic heads` / `current` / `check` | single head `0009_case_reference`, no pending ops |
| Contract | duplicate-key + reference scan | 66 paths / 76 operations / 195 schemas, clean |

The backend run includes the 52 AC-24…AC-28 acceptance tests (AC-24 11, AC-25 12,
AC-26 13, AC-27 10, AC-28 6), the 46 contractor tests, and the full pre-existing
suites. Two defects were found and fixed by these runs rather than papered over:
`GET /contractors/{id}` was missing the contract-required `performance` block
(T1-43), and the fixture-hygiene suite globbed the D-61 event-type map as if it
were a provider sample — it now has its own invariants instead.

Demo-path smoke on the same stack: non-empty overview, a workspace lens with
`hidden {advisory 1, context 2, unknown 1}`, an alert detail with 3 candidate
species and 4 matching orders, a two-species case created (10 + 5 m³), awarded,
taken through compliance to `APPROVED`, closed with per-line volumes summing to
15 m³ → `CLOSED` / `SUCCESS`, and a read-only specialist getting `403` on
`POST /cases` while seeing a partial scope. Evidence: `/tmp/opencode/t142/`.

The backend run includes the 281 workflow, 55 correlation, 86
warnings-persistence, 62 rules, 43 replay, 41 contractors, 41 regions/forecast
and 24 DB-guard tests. The E2E run is the T1-20a suite updated for the T1-27
point/overlay model; it mutates nothing by default.

## 7. Known limitations and open decisions

- **OD-11** overlay expiry notifications (GDACS `STALE_DATA` after assignment).
- **OD-12** `overlay.events` cap (design default 100).
- **OD-13** CAP `references` are carried but not resolved, so a cancelled
  original can stay `ACTIVE` until its own expiry.
- **OD-14** tile cookie is not re-read against the user row for up to 8 h.
- **OD-15** `CaseOut` has no `created_at`/`updated_at` (queue sorts on it).
- **OD-16** no user-directory endpoint; assignment takes a raw UUID.
- **OD-05** VPS/domain deferred; the local Compose demo is the current target.
- **OD-17** multi-species cases approve on the case-level checklist; lines do not
  carry their own evidence requirement (before v0.3).
- **OD-19** `PUT /cases/{id}/species-lines` has no `maxItems` in the contract
  while create caps at 20 (before v0.3).
- **OD-20** the global reporting rows are thin: no `confidence`/`updated_at`/
  species names on `OverviewCaseRow`, no priority or `period_end` on
  `OverviewOrderRow`, no `total` on the contractor detail, and no
  capability/language filters. Every omission is stated on screen and the table
  links to the region record; `specs/08` §4.5 says so.
- **OD-21** the closed `DemandUpdate` schema has no `reason`, so a ledger edit is
  audited with actor/before-after but not with a human why.
- **OD-23** a mutating E2E run appends a LIVE ledger row that `seed`/`seed reset` do not
  prune (the loader only touches deterministic seed ids) and whose `demand.created`
  audit row is immutable, so the residue is removable only by hand. The spec picks an
  unused `(species, period_start)` key and self-skips, which bounds it. The local demo
  ledger already shows the same effect from the 2026-12-06 batch: `seed` reports 13
  LIVE rows but the table holds 20, the extra seven being pre-fix keys the upsert-only
  loader never removed. They sit on different keys from the create form, so they do not
  collide with it; they are described here rather than deleted, because the demo data is
  the owner's and a silent prune is exactly what OD-23 is about.
- **D-72** contractor performance is on the detail and the global tab, not the
  region directory; `ContractorSummary.performance` is explicitly optional.
- **v0.2 review notes that are known, not fixed:** `lib/jsonRequest.ts` is a
  second transport beside `lib/api.ts` — it shares the token store and the
  `ApiError` shape but does not emit the 401 session-invalidated signal, does
  not apply the request timeout and drops `Retry-After`; no caller passes an
  `AbortController`, so an unmounted fetch is ignored rather than aborted.
  Consolidating the two clients is the next frontend refactor, not a G2 item.
- **Local demo database hygiene:** `alembic check` is clean on a fresh database
  built with `alembic upgrade head`. The long-lived local demo database had
  accumulated five ad-hoc scratch tables from earlier one-off scripts, which
  appear to Alembic as pending `remove_table` operations; they were dropped
  before the final check. No migration, model or fixture was changed. The demo
  database also carries expected drift from the running stack (scheduled
  ingestion and the demo-path case), which is why the E2E compares case queues
  with `outcome_group=ongoing` like-for-like rather than on a raw count.
- **`matching_orders` scope:** an alert's matching-order list includes ACTIVE
  orders for present-but-not-susceptible species; `candidate_species` applies the
  susceptibility rule. Consistent with D-69 as written, flagged for a wording
  decision.
- **v0.2 workspace refinements (2026-12-07/08, T1-52…T1-60):** the workspace
  leads with the map and drops the forecast-horizon selector (D-78), explanations
  moved behind one `?` primitive while state stayed on the surface (D-79), regions
  display as one word with canonical codes kept (D-80), cases carry a short
  server-assigned `reference` while `case_key` stays the dedup identity (D-81), the
  freshness strip is one `Integration health check` line reading `Actual` when all
  providers are fresh and naming the degraded ones otherwise (D-82), and the
  workspace header no longer carries a second `FRESH` pill while the legend uses
  the same conservative gap rule as the strip (D-83).
- **Narrow viewport, out of the spec'd envelope:** `specs/08` §1 says "desktop-first,
  responsive down to tablet". At 768 px the workspace has no horizontal overflow; at
  390 px the map toolbar's `Jump to alarm` select (`flex-1` without `min-w-0`) and the
  top-bar right cluster push `document.scrollWidth` 163 px past the viewport. Not
  fixed here because it is outside the stated range — recorded so it is a decision,
  not an accident.
- T1-20a findings closed in this pass: Compose `cpus` quotas were added (2.00
  cores) and idle re-measured under them (≈ 932 MiB); the stack was rebuilt from
  HEAD and the E2E suite re-ran green (22 passed, 1 skipped) on the final images.
  The separate Langfuse dev stack is outside the 4 GB measurement.

## 8. Traceability

`docs/specs/10` carries the AC text, the requirement matrix and a per-task
evidence row (commit, tests, evidence path). `docs/specs/12` carries D-01…D-72,
the assumptions and the open decisions above.

## 9. Post-baseline addendum (2026-12-08)

The accepted pack above describes the v0.2 tree that was tagged `phase-1-baseline`
at the time (the tag object itself was lost in the D-103 squash; see the status
note at the top of this file). Three small owner-approved follow-ups landed afterwards as
additive commits; they do not move the tag and do not change any accepted
behaviour.

- **D-85 / T1-61, T1-63 — workspace count line.** The workspace header now carries
  one compact server-published line (window label, impact-lens count, open cases,
  awaiting approval, one `Work queue →` link), and the workspace publishes
  `awaiting_approval` from the same shared status definition the `/overview/` KPI
  uses. Every number comes from the server; loading shows `…`, failure shows
  `UNKNOWN`, a real zero stays `0`. At 1440×1000 the line sits on the `h1` row and
  the canvas top is unchanged at 297 px.
- **D-86 / T1-62 — `HelpTip` renders only while open.** Closed explanation text is
  no longer in the DOM, which removes the text-locator trap that produced two E2E
  failures; open/close semantics and the viewport clamp are unchanged.
- **D-87 / T1-61 — 390 px overflow.** The §7 note above ("narrow viewport, out of
  the spec'd envelope") is now resolved: `document.documentElement.scrollWidth`
  drops from 553 to 390 at 390×844, while 768×1024 stays clean. The supported
  envelope remains tablet-and-up; this is a defensive fix, not a new target.

Wave gate on the rebuilt stack: frontend **510 passed / 50 files**, E2E **32
passed / 2 skipped / 0 failed**, backend **1515 passed**, `make lint` and
`make ai-scan` clean, single migration head `0009_case_reference` with
`alembic check` clean, contract 66 paths / 76 operations / 195 schemas with 0
dangling refs. A separate, pre-existing issue — the locked `ruff 0.17.6` would
reformat 97 committed files while `make lint` runs `ruff check` only — is
recorded as OD-24 in `docs/specs/12` rather than fixed inside this wave.

## 10. v0.3 addendum (2026-12-10)

The accepted pack above describes the v0.2 tree tagged `phase-1-baseline`. The
v0.3 POC wave kept Phase 1 deterministic and zero-AI and changed the product
surface: the global stockpile replaces demands/orders, cases have the five-state
lifecycle, alerts carry `stock`/`matching_stock`, the eleven-revision migration
chain is squashed into `0001_baseline`, `seed reset` is repeatable on a running
stack, and the real-stack E2E suite is rewritten for the v0.3 surfaces. This
addendum records the re-verification on the v0.3 tree; nothing above is edited.

### 10.1 Gate evidence

| Check | Command | Result |
|---|---|---|
| Phase 1 boundary | `make ai-scan` | `Phase 1 boundary clean.` |
| Lint | `make lint` | ruff check + `ruff format --check` (429 files) + ESLint `--max-warnings 0` clean |
| Backend + acceptance | `pytest tests/backend` | **1,383 passed / 1 skipped** (1,384 collected), exit 0 |
| Integration + support | `make test-integration test-support` | 358 + 74 = **432 passed**, exit 0 for both |
| Frontend unit + build | `scripts/verify-frontend.sh --full` | `[verify-frontend] OK` — unit suite, tsc, ESLint and the production build all green |
| Real-stack E2E | `E2E_MUTATE=1 --workers=1 npx playwright test` | **43 passed (1.1m)**, 10 files, report `/tmp/opencode/evidence-t194-final`, screenshots `screens/` — run on a **from-scratch stack** (§10.6). Re-run after D-106 with no credential env exported: **43 passed (1.1m)**, `/tmp/opencode/evidence-t194-usersfile` |
| Fresh bootstrap | `./app.sh reset --yes` → `./app.sh start` → `./app.sh seed reset` | volumes deleted, all five services healthy, migration `0001_baseline (head)` on an empty database, seed `RESULT: PASS`, `LIVE` 8 / `REPLAY` 5 cases, `/health/ready` 200 — the demo host bootstraps with images alone |
| Migrations | `alembic upgrade head` → `current` → `check` → `downgrade base` → `upgrade head` on `timber_t180_mig_test` | single head `0001_baseline`; `current` = `0001_baseline (head)`; "No new upgrade operations detected."; round-trip clean; live `timber` at `0001_baseline` |
| Seed | `./app.sh seed` | exit 0, `rows=200` LIVE and REPLAY, `RESULT: PASS` (stockpile ≥11, buckets 2/2/2/2, every floor met) |
| Stack health | `docker compose ps` + `/health/ready` | api, worker, db, web, caddy up; ready 200 |
| Contract | YAML parse + duplicate-key + ref scan | 0.3.0, 67 paths / 77 operations / 197 schemas, 0 duplicate keys, 0 dangling refs |

### 10.2 Resource budget (AC-18)

Re-measured on the v0.3 stack after ingestion, with the same Compose quotas
(2.00 cores / 2080 MiB): api 90.47, worker 87.06, db 361.60, web 15.11, caddy
9.86 MiB → **564.1 MiB ≈ 0.55 GiB** for the Timber stack, leaving ≈3.4 GiB
headroom on a 4 GB VPS. Stack disk is `pgdata` 722 MB plus ≈756 MB of Timber
images (shared base layers), well inside 20 GB. The separate Langfuse dev stack
on the same host is excluded, as in §4.

### 10.3 Zero-AI evidence

`make ai-scan` is clean, the seed and replay paths never call the network
(`app/seed/loader.py`), the v0.3 additions are deterministic server
derivations, and `.env.example` still keeps the Gemini variables optional and
unset for the demo. No Phase 2 code, import or request exists in the tree.

### 10.4 What changed for the demo

- **Stockpile** at `/global/stockpile` and `/r/:code/stockpile`: species +
  desired/in stock/on the road/potential/to acquire in m³, surplus kept signed,
  desired edits and use-stock/correction for ADMIN/MANAGER only, region page
  read-only. Legacy orders/demands URLs redirect with `?mode=`.
- **Five-state cases** (OPEN → IN_PROGRESS → IN_TRANSPORT → CLOSED / FAILED)
  with the confirmation reference on transport, the compliance gate before it,
  and the terminal read-only surface. Seeded data is 8 LIVE cases 2/2/2/2,
  including one transport-ready APPROVED-review case for the demo.
- **Alerts** show the v0.3 `stock`/`matching_stock` (species + `desired_m3`),
  never the retired `matching_orders`.
- **One migration baseline** `0001_baseline` (PostGIS, both case-reference
  sequences, a real downgrade) and a repeatable `./app.sh seed reset` that
  purges only its own mode's derived rows and reloads the dataset.
- **Case queue priority help**: the Priority header carries a `?` popover with
  the deterministic priority-v2 formula (weights, normalisation, confidence and
  the stock-gap input), stating that the server computes it.
- **Assigned contractor**: the seeded CLOSED and IN_TRANSPORT cases carry the
  fixture's same-region contractor, and the user-facing noun is **Assigned
  contractor** while the API field, route and audit actions keep the original
  `awarded_contractor` names (D-64a).
- **Accounts from `users.local`** (D-106): the operator and the five regional
  demo specialists are defined only in the gitignored root `users.local`
  (`users.local.example` is the template), seeded with Argon2id, mounted
  read-only into api and worker. No `ADMIN_PASSWORD`/`DEMO_PASSWORD_*` exists
  any more; `USERS_SEED_FILE` and `SEED_USERS` replace them.

### 10.5 Known limitations and follow-ups (v0.3)

- A LIVE `seed reset` purges LIVE documents rows but does not delete the
  private files under `STORAGE_PATH/documents/LIVE`; they become orphans.
- A LIVE reset still deletes `rule_thresholds`/`priority_weight_versions`
  REPLAY rows it re-seeds immediately; a REPLAY internal alert citing a REPLAY
  threshold could still block a LIVE reset (rules owner).
- The append-only AST guard exempts `seed/loader.py` for `WarningVersion` at
  **file** scope, not function scope as the replay repair does; a future
  unscoped delete in that file would pass the guard.
- Seeded dedup keys render as `SEED-LIVE-SEED-LIVE-…` in the UI; the key is
  correct, the label is ugly.
- The `IN_PROGRESS → IN_TRANSPORT` E2E mutate leg selects the first
  IN_PROGRESS case, so it depends on the PASSED-review case sorting first.
- `lib/jsonRequest.ts` remains a second transport that does not emit the 401
  session-invalidated signal (pre-existing, recorded in §7).

### 10.6 Pre-acceptance rehearsal (2026-12-10)

Run in this order on the shared checkout, with the worker stopped only for the
E2E run so the case counts cannot drift:

1. `./app.sh reset --yes` — containers and the `pgdata`/`storage` volumes removed.
2. `./app.sh start` — images built, `0001_baseline` applied to an empty database,
   api/worker/db/web/caddy all healthy, `/health/ready` 200.
3. `./app.sh seed reset` — `RESULT: PASS` for every region floor; 8 LIVE / 5
   REPLAY cases; `alembic current` = `0001_baseline (head)`.
4. Full real-stack E2E (`E2E_MUTATE=1`, `--workers=1`, throttle temporarily 400)
   — **43 passed (1.1m)**, `/tmp/opencode/evidence-t194-final`.
5. Throttle restored to 60, worker restarted, `seed reset` re-run, stack healthy.

The queue read path was checked against the running API as part of the same pass:
`GET /regions/{id}/cases?outcome_group=ongoing` returns `awarded_contractor` for
the seeded IN_TRANSPORT case (`Maderas del Golfo`) and `null` for OPEN and
IN_PROGRESS, and the table renders `Maderas del Golfo` / `UNKNOWN` accordingly.
The earlier "UNKNOWN everywhere" observation came from a stale `web` image, not
from the serialisation: `cases_read` projects `awarded_contractor` for the list
endpoint exactly as for the detail endpoint.
