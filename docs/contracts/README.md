# Contracts — `docs/contracts/`

Published by the **spec/contract lane** (D-33). Implementation tasks conform to
these files; when code and contract disagree, the contract is frozen and
re-briefed, not silently edited by the implementation lane.

| File | What it is |
|---|---|
| `openapi.yaml` | The HTTP contract for the Phase 1 API (and the Phase 2 endpoints that already exist). Single source for paths, operations, schemas and RBAC text. |
| `weather-forecast.schema.json` | Normalized forecast row produced by the weather adapter. |
| `weather-warning.schema.json` | Normalized official warning. |
| `ai-briefing.schema.json`, `ai-draft.schema.json` | Phase 2 advisory payload schemas (not active in Phase 1). |
| `warnings-point-events.md` | Point-warning storage, region assignment and quick-open semantics (ADR-0018). |

## Current version

**`openapi.yaml` 0.3.0** — frozen 2026-12-09 by T1-66. Design record:
`docs/architecture/decisions/ADR-0020-stockpile-five-state-and-change-log.md`.
Decisions D-89…D-99 in `docs/specs/12-assumptions-and-open-decisions.md`.

| Number | Value |
|---|---|
| OpenAPI version | `3.1.0` |
| Paths | **67** |
| Operations | **77** |
| Component schemas | **197** |
| Referenced component parameters | 7 |
| Path parameters | every `{param}` declared (verified) |

A path/operation/schema count is a *contract* number, not a test count. It is
asserted by the script below, not by reading the file.

## What changed in 0.3.0 (D-89…D-99)

### Removed — no deprecated aliases (D-93)

| Removed path | Removed operations |
|---|---|
| `/regions/{region_id}/demands` | `GET` |
| `/demands` | `POST` |
| `/demands/{demand_id}` | `GET`, `PATCH` |
| `/overview/orders` | `GET` |

Removed schemas: `DemandCreate`, `DemandListResponse`, `DemandOut`,
`DemandStatus`, `DemandUpdate`, `OrderScope`, `OrderPeriod`,
`OrderProgressState`, `OverviewOrderRow`, `OverviewOrdersResponse`,
`VolumeTotals`, `OverviewPeriodTotals`, `ImpactMatchingOrder`,
`WorkspaceOrder`, `CaseWarning` (and `Case.over_target` /
`Case.warnings[]` / `SpeciesLine.over_target`, because v0.3 has no per-line
order target). Removed fields: `demand_id` on `ManualCaseCreate`,
`SpeciesLine`, `SpeciesLineCreate`, `SpeciesLineInput`;
`demand_ids` on `CaseDetail`; `PROCUREMENT_DEMAND` on
`NotificationEntityType`, `PriorityComponentInput.source_entity_type` and the
priority `SourceEntityType`; `DEMAND_PRIORITY` on the priority component key;
`overview.kpis.open_orders` / `orders_without_progress`.

### Added

| Path | Operation | Roles |
|---|---|---|
| `/stockpiles` | `GET` | any authenticated role (mode-scoped) |
| `/regions/{region_id}/stockpiles` | `GET` | any role with region access (desired-only) |
| `/stockpiles/{stockpile_id}` | `PATCH` `desired_m3` | ADMIN, MANAGER |
| `/stockpiles/{stockpile_id}/movements` | `POST`, `GET` | ADMIN, MANAGER |
| `/changes` | `GET` | ADMIN, MANAGER, global |

New schemas: `StockpileSpecies`, `StockpileRow`, `StockpileListResponse`,
`RegionStockpileRow`, `RegionStockpileListResponse`, `StockpileDesiredUpdate`,
`StockMovement`, `StockMovementCreate`, `StockMovementListResponse`,
`StockTotals`, `PointRef`, `AuditActor`, `ChangeEntity`, `ChangeRow`,
`ChangeListResponse`, `WorkspaceStock`, `ImpactMatchingStock`.

### Changed in place

- Five case statuses: `OPEN`, `IN_PROGRESS`, `IN_TRANSPORT`, `FAILED`,
  `CLOSED`. `FAILED` and `CLOSED` are terminal.
- `Case` / `CaseDetail` / `WorkspaceCase` gain nullable `point`; `CaseDetail`
  gains `confirmation_reference` and `confirmed_at`.
- `TransitionRequest` gains `confirmation_reference` / `confirmed_at`.
- `GET /regions/{region_id}/cases` takes repeated `status`
  (`?status=FAILED&status=CLOSED`).
- `/overview/overview` returns the global `stock` block instead of period
  order totals; `/overview/regions` returns `stockpile_species_with_gap`
  instead of regional order volumes.
- `/regions/{id}/workspace` returns `stock` (species + `desired_m3`) instead of
  `orders`; the alert impact block returns `matching_stock` instead of
  `matching_orders`.
- Export buckets become `ACQUIRED`, `CLOSED_WITHOUT_ACQUISITION`, `FAILED`,
  `IN_PROGRESS`; the CSV row columns are unchanged.
- The priority component is `STOCK_GAP` (weight `stock_gap`, default `0.250`)
  and `formula_version` is `priority-v2`.
- `SpeciesLinesUpdate.lines` is capped at `maxItems: 20` (OD-19 closed).
- `over_target` / `CaseWarning` are removed: there is no per-line order target
  to exceed.

**Unchanged:** auth, regions, points, forecast, warnings, species,
contractors, cases (other operations), catalogue, shortlist, audit,
integrations, map tiles, replay, admin, notifications, the export row shape,
LIVE/REPLAY wording, `UNKNOWN` / `STALE` / `PARTIAL` semantics and the
403/404/409/422 conventions.

## Stockpile semantics (read before touching the code)

- One row per `(mode, species_id)`. No region, no period, never deleted.
- `in_stock_m3` = acquired volume on `CLOSED` case species lines **plus** the
  signed sum of movement quantities (a negative `PRODUCTION_USE` reduces stock).
  `on_the_road_m3` = expected on `IN_TRANSPORT`. `potential_m3` =
  expected on `OPEN` + `IN_PROGRESS`.
- `to_acquire_m3 = desired_m3 − in_stock_m3 − on_the_road_m3`. **Negative is a
  surplus**: shown, summed and never clamped. Stock itself is never negative.
- Region readers get `desired_m3` and species identity only. There is no
  regional stock quantity.
- Movements are append-only, signed and non-zero. `PRODUCTION_USE` is negative;
  `CORRECTION` reverses exactly one production use and is itself not reversible.
  The floor is enforced under `SELECT … FOR UPDATE`; the boundary is inclusive
  (`0.000` succeeds) and a crossing movement is `409 INSUFFICIENT_STOCK`.
- Audit actions: `stock.desired_updated`, `stock.consumed`, `stock.corrected`,
  always in the movement/update transaction.

## Authorization at a glance

| Surface | ADMIN | MANAGER | SPECIALIST |
|---|---|---|---|
| `GET /stockpiles`, `GET /regions/{id}/stockpiles` | read | read | read |
| `PATCH /stockpiles/{id}`, movements | write | write | **403** |
| `GET /changes` | all rows | all rows (global) | **403** |
| `GET /admin/audit` | all rows | in-scope rows | own-case rows (D-52, unchanged) |
| Operational case/alert reads | role + region scope | role + region scope | role + region scope |

`/changes` and `/admin/audit` are deliberately different: the change log is a
global ADMIN/MANAGER stream with auth/session events excluded, while the audit
inspection endpoint keeps the narrower D-52 matrix.

## Conventions the contract enforces

- **LIVE/REPLAY.** `mode` defaults to `LIVE`; a REPLAY read never returns LIVE
  rows and vice versa (C-04). Reference data with no namespace column ignores
  `mode`. A REPLAY write without a scenario clock is `409 REPLAY_DISABLED`.
- **Region scoping.** Operational reads are `/regions/{region_id}/...` (D-17,
  D-34). Global exceptions: notifications (D-36), admin catalogue (D-37),
  export (D-43), `/overview/*` (D-60), `/stockpiles` and `/changes` (D-89/D-94).
- **`UNKNOWN` is a state, not a zero.** `success_rate: null`, a null case
  point, `unattributed_*`, `score_state: UNKNOWN`, an empty `regions_included`
  and a failed feed are all explicit. No screen may read absence as an
  all-clear (C-09).
- **Errors.** `403` for an existing resource outside role/region scope,
  `404` for unknown or other-mode ids (D-54), `409` for state conflicts
  (`ILLEGAL_TRANSITION`, `TERMINAL_CASE`, `STALE_VERSION`,
  `COMPLIANCE_INCOMPLETE`, `COMPLIANCE_CLOSED`, `INSUFFICIENT_STOCK`, …),
  `422` for shape/validation failures. Error bodies are the uniform `Problem`
  schema.
- **Pagination.** `limit` / `offset` with `count` (rows in this page) and
  `next_offset` (null on the last page). `count` is never a total.

## Verification

Run from the repository root. It fails loudly on a dangling `$ref`, a duplicate
YAML key/path, an undeclared path parameter, a duplicate `operationId`, or a
count drift.

```bash
python3 - <<'PY'
import re, sys, yaml
from yaml.constructor import ConstructorError

class DupLoader(yaml.SafeLoader):
    pass

def no_duplicates(loader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ConstructorError("duplicate key", key_node.start_mark, key,
                                   key_node.start_mark)
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping

DupLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, no_duplicates)

doc = yaml.load(open("docs/contracts/openapi.yaml"), Loader=DupLoader)
errors = []

if doc["info"]["version"] != "0.3.0":
    errors.append("info.version is not 0.3.0")

paths = doc["paths"]
ops = [(p, m) for p, item in paths.items() for m in item
       if m in ("get", "post", "put", "patch", "delete", "head", "options")]
schemas = doc["components"]["schemas"]
if len(paths) != 67:
    errors.append(f"paths {len(paths)} != 67")
if len(ops) != 77:
    errors.append(f"operations {len(ops)} != 77")
if len(schemas) != 197:
    errors.append(f"schemas {len(schemas)} != 197")

# every $ref resolves
refs = set()

def walk(node):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "$ref" and isinstance(v, str):
                refs.add(v)
            walk(v)
    elif isinstance(node, list):
        for v in node:
            walk(v)

walk(doc)
for ref in refs:
    if not ref.startswith("#/"):
        errors.append(f"external ref {ref}")
        continue
    cur = doc
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not (isinstance(cur, dict) and part in cur):
            errors.append(f"dangling ref {ref}")
            break
        cur = cur[part]

# every path parameter is declared on every operation
for path, item in paths.items():
    for method, op in item.items():
        if method not in ("get", "post", "put", "patch", "delete"):
            continue
        declared = set()
        for prm in op.get("parameters", []) or []:
            if "$ref" in prm:
                prm = doc["components"]["parameters"][prm["$ref"].split("/")[-1]]
            if prm.get("in") == "path":
                declared.add(prm["name"])
        missing = set(re.findall(r"\{([^}]+)\}", path)) - declared
        if missing:
            errors.append(f"{path} {method} undeclared {sorted(missing)}")

# operationId uniqueness (the contract publishes none; the check stays so a
# future addition cannot silently collide)
ids = [op["operationId"] for _, item in paths.items() for m, op in item.items()
       if m in ("get", "post", "put", "patch", "delete") and "operationId" in op]
if len(ids) != len(set(ids)):
    errors.append("duplicate operationId")

print(f"{len(paths)} paths / {len(ops)} operations / {len(schemas)} schemas "
      f"/ {len(refs)} refs")
if errors:
    print("\n".join(errors))
    sys.exit(1)
print("contract OK")
PY
```

Expected output:

```
67 paths / 77 operations / 197 schemas / 205 refs
contract OK
```

## Known limitations (stated, not hidden)

- The contract publishes **no `operationId`** (as in v0.2.0). The duplicate
  check is therefore vacuous until a later wave adds stable ids.
- `POST /stockpiles/{id}/movements` has **no idempotency key**. A blind retry
  of a request whose response was lost can record a second movement; the UI
  must disable the control while a request is in flight and never auto-retry.
- `PATCH /stockpiles/{id}` has **no optimistic-concurrency token**. It is
  last-write-wins, and the audit row preserves both values.
- A closed case whose acquired volume cannot be attributed to a species line is
  counted in `StockTotals.unattributed_*` instead of being guessed into a
  species.
- Stockpile `potential_m3` is not a reservation: correlation reads
  `to_acquire_m3 > 0`, so two trigger groups can each open a case against the
  same gap.
- Regional stock quantities do not exist by design (D-89); do not add a
  `region_id` to the stockpile or a per-region stock total to a payload.

## Ownership and change control

- `docs/contracts/` is owned by the spec/contract lane (D-33). A dependent
  implementation task conforms to it; a disagreement is resolved by freezing
  the contract first.
- A breaking change bumps `info.version` (minor for the v0.x series) and adds a
  row to the change log below.
- Do not add a deprecated alias for a removed operation: D-93 requires one
  order concept.
- Provider limits and library facts come from `context7` or the provider's own
  documentation, never from memory (R-05).

## Change log

| Version | Date | Change |
|---|---|---|
| 0.1.0 | 2026-12-06 | Initial Phase 1 contract. |
| 0.2.0 | 2026-12-07 | v0.2 refocus: overview family, alert impact, order ledger, multi-species cases, user permissions (ADR-0019). 66 paths / 76 operations / 195 schemas. |
| 0.3.0 | 2026-12-09 | v0.3: demand/order ledger removed; global species stockpile + movements; five-state lifecycle with confirmation and case points; ADMIN/MANAGER change log; stock-gap priority component; failed bucket export (ADR-0020). 67 paths / 77 operations / 197 schemas. |
