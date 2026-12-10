# ADR-0012 — Region Scoping in the HTTP Contract

**Status:** accepted (reconciliation record: it writes down decisions D-34…D-37
that already shipped; it introduces no new rule) · **Date:** 2026-12-07

**Basis:** owner decisions D-34…D-37, 2026-12-06 (`specs/12` §1, lines 42–45);
shipped routers (`src/backend/app/api/router.py:19-39`); published contract
(`docs/contracts/openapi.yaml:5-13`, `1861-1885`).

**Scope:** HTTP path and query conventions for region and namespace scoping in
Phase 1. No code, contract, migration or spec change is made by this record.

**Related:** D-17 (amended by D-34), D-34…D-37, D-43, D-46, D-52…D-54; C-04,
C-06, C-16; `specs/06` §2; `specs/12` §7; ADR-0004, ADR-0013 §7, ADR-0014,
ADR-0015 §2.1.

**Numbering note:** this file fills the ADR-0012 slot ADR-0013 and ADR-0014 left
reserved (`specs/12` §7 still marks it "pending"; the orchestrator owns that).

## 1. Context

- Phase 1 renders one active region at a time across dashboard, map, alerts,
  warnings, catalogue, contractors, demands and cases (`specs/06` §2; frontend
  tab route `/r/{code}`). Two shape questions were expensive to settle late:
  **is the region a path segment or a `?region_id=` filter**, and **what does an
  omitted `mode` mean**.
- Two user-facing surfaces cannot be region-nested without lying about the
  data: notifications (the row has no `region_id`) and the admin catalogue
  (`TimberSpecies` has no `region_id`; presence is a join table).
- C-04 (never mix LIVE/REPLAY), C-06 (server-enforced scope) and C-16 (no
  invented region or all-regions answer) constrain every shape below. The
  decisions shipped before this record existed, so code and contract are already
  authoritative; without a written reference the next endpoint has no rule for
  whether it must be nested — which is how a surface becomes silently unscoped.

## 2. Decision (D-34…D-37, recorded as shipped)

**D-34 — region is a path segment.** Every operational list/read that belongs
to one region is nested as `/regions/{region_id}/…`; `?region_id=` is not a
supported scoping filter. The path segment is the region **UUID**. The
frontend mirrors the convention at `/r/{code}` and resolves code → UUID once
(`src/frontend/src/shell/useRegionRecord.ts:4-13`).

**D-35 — `mode` is optional and defaults to LIVE.** Omitted means LIVE; REPLAY
returns only REPLAY rows and never mixes with LIVE (C-04), and there is no
"both" value. Reference data with no namespace column ignores `mode`. Shipped as
`ModeQuery = Mode.LIVE` in the routers (`src/backend/app/regions/routes.py:47`),
with the namespace predicate in the query, not only the route
(`src/backend/app/regions/repository.py:77-80`).

**D-36 — notifications are global user chrome.** `GET /notifications` takes no
`region_id`; the server filters by caller and mode and the client deep-links
from `entity_type`/`entity_id`. This is the documented exception to D-34, not a
precedent (`src/backend/app/notifications/routes.py:43-66`,
`src/backend/app/notifications/service.py:14-23`; links in
`src/frontend/src/components/notifications/labels.ts:34-48`).

**D-37 — the admin catalogue read is the sanctioned unscoped read.**
`GET /admin/species` is admin-only, global and takes optional `q`
(`src/backend/app/catalogue/routes.py:152-179`). Operational catalogue reads
stay region-scoped and return only species with a presence row for the active
region (`src/backend/app/catalogue/routes.py:71-110`). The write side is not
covered by this record.

### 2.1 Shipped region-scoped paths

| Family | Path | Router |
|---|---|---|
| Region detail | `GET /regions/{region_id}` | `regions/routes.py:69` |
| Points | `GET /regions/{region_id}/points` | `regions/routes.py:87` |
| Forecast | `GET /regions/{region_id}/weather/forecast` | `regions/routes.py:107` |
| Warnings | `GET /regions/{region_id}/warnings` | `integrations/warnings/routes.py:265` |
| Species | `GET /regions/{region_id}/species[/{species_id}]` | `catalogue/routes.py:71`, `:109` |
| Contractors | `GET /regions/{region_id}/contractors` | `contractors/routes.py:51` |
| Demands | `GET /regions/{region_id}/demands` | `demand/routes.py:52` |
| Cases | `GET /regions/{region_id}/cases`, nested case actions | `correlation/routes.py:68`, `workflow/routes.py:227` |
| Alerts | `GET /regions/{region_id}/alerts` | `alerts/routes.py:72` |

## 3. Consequences

### 3.1 One server-side scope convention

`resolve_region_for_user(…)` is the nested-region guard: it checks scope first
(`403` even for an id that does not exist, so the table cannot be probed), then
loads an active region in the requested namespace (`404` if unknown/inactive)
(`demand/service.py:143-167`; `catalogue/service.py:78-97`). Region lists filter
in the query (`regions/repository.py:83-91`); detail checks access after loading
the row (`:102-108`) — `specs/06` §2 line 140.

D-53 is the other half: authorization is keyed by region **code**, so LIVE ids in
`users.region_ids` expand to every region carrying those codes in both
namespaces (`auth/service.py:100-142`); otherwise every seeded principal is
`403` on REPLAY. `*` stays unrestricted, empty stays empty, malformed grants
nothing.

### 3.2 Predictable client code

- The URL is the state: `/r/{regionCode}/dashboard` etc. are the shipped routes
  (`src/frontend/src/App.tsx:36-46`). Legacy flat paths redirect
  (`App.tsx:49-55`), so a deep link never silently changes region.
- `useRegionRecord` is the **only** place code and UUID meet
  (`src/frontend/src/shell/useRegionRecord.ts:4-13`); an unknown code renders
  `not-found`, never "first region wins".
- Every operational request helper appends the UUID path segment and an
  optional `mode`, e.g. `src/frontend/src/pages/demand/api.ts:153`,
  `src/frontend/src/pages/contractors/api.ts:161`. A client never constructs a
  `?region_id=` filter, so there is one shape to test rather than two.
- A scoped principal with no region receives an empty result, and the UI must
  render explicit "no access"; it must never render an all-clear (D-53,
  `specs/12` §6).

### 3.3 Where the region segment is absent (exhaustive by intent)

Absence of `/regions/{region_id}/` must be justified, not assumed. The shipped
non-nested surfaces are:

| Surface | Why not nested | Scope is still enforced by |
|---|---|---|
| `GET /notifications`, mark-read, read-all (D-36/D-46) | Row has no `region_id`; it is user chrome | `user_id = caller` + mode (`notifications/service.py:116-138`); foreign/other-mode id is `404` |
| `/admin/species` read (D-37) and its import/editor writes | Reference data has no region; D-37 records only the read | Role gate (read/editor `WriteUser`, import `manager`/`admin`; `catalogue/routes.py:61-67`) |
| `GET /export/cases` (D-43) | Reporting endpoint aggregates per region and in total; Managers may export | Role gate + server intersects `region_id` with caller scope; empty scope → empty result (`src/backend/app/export/routes.py:80-111`) |
| `GET /admin/audit` (D-52) | Audit is a cross-region trail viewed by role | Visibility predicate; manager sees rows whose **derived** region is in scope, specialist only own cases (`audit/service.py:138-201`); an out-of-scope filter is an empty page, not `403` |
| `GET /regions` collection | It enumerates the regions the caller may use; nesting it would be circular | Query filter by principal scope (`regions/repository.py:83-91`) |
| `GET /cases/{id}` and case-addressed actions | The id is globally unique; the case row carries the region and mode | `load_case` → `ensure_region_access` (`correlation/routes.py:142-167`; workflow `service.py:441-454`) |

Resource-addressed reads (`/demands/{demand_id}`, `/contractors/{id}`) check the
row's own region/coverage and return `404` on an out-of-scope row, not `403`
(`demand/service.py:183-205`; `contractors/service.py:168-179`): scoped by
resource, not by path.

**Rule for the next endpoint:** if it is not under `/regions/{region_id}/…`, it
must be added to this table with its scope proof. Being global is a decision.

### 3.4 Error split (D-54)

A case that exists but is outside the caller's role or region is `403`; unknown,
or in the other namespace, is `404` (`workflow/service.py:441-454`,
`correlation/routes.py:142-167`; `specs/06` §2 line 141). Under a **nested** path
the contract differs deliberately: a case not belonging to the URL region is
`404`, so existence does not leak across regions (`workflow/service.py:202-228`;
`openapi.yaml:1893-1897`). Neither rule is re-decided here.

### 3.5 Mode consequences

One parameter, one default, one predicate: the audit reader applies the
namespace filter unconditionally (`audit/service.py:187-188`), so even a global
page cannot mix namespaces. A reference table with no `mode` column ignores the
query rather than growing a fake namespace. Clients may send `mode` explicitly
even for LIVE (`NotificationsPanel.tsx:96`); omitting it is equivalent.

## 4. Alternatives considered

- **`?region_id=` query parameter on flat paths.** Rejected: it makes scope
  optional and forgettable, collides with ordinary filters, and duplicates the
  UI tab state in two places. Kept only as the explicit exception surface in
  D-43, where it is a report filter intersected with scope.
- **Both nested and flat forms for every resource.** Rejected: two addresses
  for one resource means two authorization paths, two cache keys and twice the
  contract test matrix.
- **Infer the region from a single-region principal, omitting it from the
  path.** Rejected: `*` principals and multi-role accounts have no single
  region, and a shared URL would resolve differently per viewer.
- **Put the region code in the API path instead of the UUID.** Rejected: the
  code is presentation (also the frontend tab key); the UUID is the foreign
  key. The single code → UUID resolution lives in the client hook.

## 5. Status and follow-ups

- No code, contract or spec change is made here; D-43, D-52 and D-54 stay
  owner-visible at G2 and this record only maps them.
- Orchestrator: clear the "Pending — architect to write" marker in `specs/12` §7
  (orchestrator-owned, not edited here).

## 6. References

- `specs/06` §2 (RBAC matrix and rules; lines 140–142)
- `specs/12` §1 D-34…D-37, D-43, D-52…D-54; §7 ADR index
- `docs/contracts/openapi.yaml` — `Mode` and `RegionId` parameters, path notes
- ADR-0004 (LIVE/REPLAY isolation), ADR-0013 §7 (export), ADR-0014
  (notifications/shortlist), ADR-0015 §2.1 (scope expansion, amended by D-53)
