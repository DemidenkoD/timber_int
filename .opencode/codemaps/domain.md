# Domain map

Source of truth: `docs/specs/00-constitution.md` then
`docs/specs/03-domain-model-and-business-rules.md`. ADR-0020 is binding for the
v0.3 stockpile and five-state changes. This map is a pointer, not a second spec.

## Mode namespace

Every mutable business record carries `mode` (`LIVE` or `REPLAY`). Every query,
join, mutation, audit and notification is mode-scoped. LIVE and REPLAY rows
never mix; a REPLAY reset never deletes or mutates a LIVE row.

## Core entities

| Entity | Table / module | Notes |
|---|---|---|
| `Region`, `MonitoringPoint` | `models/reference.py` | Broad operational geometry; point forecasts, not a continuous field |
| `TimberSpecies`, `SpeciesDistribution`, `RegulatoryRestriction` | `models/reference.py` | Public/broad resolution; no commercial or legal claim |
| `Contractor`, `ContractorRegion`, `ContractorCapability` | `models/contractors.py` | Approval status, capabilities, coverage |
| `AcquisitionOpportunity` | `models/cases.py` | Case header: region, status, priority, owner, closure/confirmation fields, acquired volume/effort |
| `CaseSpeciesLine` | `models/cases.py` | One species per case; nullable expected/acquired m³; unit is exactly `m³`; unique `(opportunity_id, species_id)` |
| `ComplianceReview` | `models/cases.py` | Checklist version, items JSONB, PENDING/PASSED/BLOCKED/REJECTED |
| `Communication`, `CaseNote`, `Document` | `models/cases.py` | Contractor contact evidence, append-only notes, evidence metadata |
| `SpeciesStockpile` | `models/stockpile.py` | One row per `(mode, species)`; only `desired_m3` is stored |
| `StockpileMovement` | `models/stockpile.py` | Append-only signed m³; `PRODUCTION_USE` negative, `CORRECTION` positive and exact reversal |
| `AuditLog` | `models/system.py` | Append-only; every consequential action |
| `Notification`, `User`, `AuthSession` | `models/system.py` | In-app notifications, operator accounts, sessions |
| `Warning`, `WeatherForecast`, `IngestionRun` | `models/weather.py` | Provider provenance, validity, ingestion run, mode |
| `RuleThreshold` | `models/rules.py` | Hazard class/tier, metric/comparator/threshold |

## Five-state lifecycle (`app/cases/status.py`)

Exactly five statuses, in lifecycle order:

```text
OPEN -> IN_PROGRESS -> IN_TRANSPORT -> CLOSED
                 \-> FAILED
```

- `FAILED` and `CLOSED` are terminal. A terminal case accepts no transition,
  award, line edit or compliance write.
- `OPEN -> IN_PROGRESS`: SPECIALIST or MANAGER; owner assignment plus at least
  one logged contractor `Communication`.
- `IN_PROGRESS -> IN_TRANSPORT`: MANAGER only, not the case owner; mandatory
  reason and confirmation fields (`confirmation_reference`, `confirmed_at`);
  the latest v1 compliance review group must be PASSED with every core item
  VALID.
- `IN_PROGRESS -> FAILED`: SPECIALIST or MANAGER; mandatory closure reason.
- `IN_TRANSPORT -> CLOSED`: MANAGER; mandatory reason, acquired volume > 0,
  effort hours, and the sum of species-line acquired volumes must match.
- Derived outcome is read-only: `ONGOING` for the three non-terminal states;
  `SUCCESS` for `CLOSED` with positive acquired volume; `FAILED` for `FAILED`
  and for a legacy `CLOSED` with null/zero acquired volume (D-99).

The matrix and guards live only in `app/workflow/matrix.py`; the checklist in
`app/workflow/checklist.py`. Do not copy the status sets or re-implement the
gate.

## Stockpile derivation (`app/stockpile/derivation.py`)

For one mode and species:

```text
in_stock_m3      = sum(CLOSED case species-line acquired volumes)
                 + single-species manual-close fallback
                 + sum(signed stockpile movements)
on_the_road_m3   = sum(IN_TRANSPORT line expected volumes)
potential_m3     = sum(OPEN + IN_PROGRESS line expected volumes)
to_acquire_m3    = desired_m3 - in_stock_m3 - on_the_road_m3
```

- `to_acquire_m3` may be negative (surplus) and is never clamped.
- `potential_m3` is never subtracted from the gap.
- No derived quantity is stored (C-08); every read re-derives from facts.
- A `CLOSED` case with an acquired volume but no attributable species line is
  counted and summed as unattributed, never guessed into a row.
- Region readers see species + `desired_m3` only; global readers see all four
  derived quantities.

Movement rules (`app/stockpile/service.py`):

- ADMIN or MANAGER only, global.
- `PRODUCTION_USE` must be negative and has no `reversal_of_id`.
- `CORRECTION` must be positive, exactly reverses one earlier
  `PRODUCTION_USE` in the same stockpile and mode, and may be used once.
- The write locks the stockpile row, derives in-stock inside the lock, and
  rejects a negative result with `409 INSUFFICIENT_STOCK`.
- Movement + audit are one transaction; append-only history is readable newest
  first.

## Change log (`GET /changes`, D-94)

Global ADMIN/MANAGER read of stored audit events. `auth.*` events are excluded
before paging; LIVE/REPLAY are separate. This is not `/admin/audit`: a
SPECIALIST may read `/admin/audit` but is `403` here. The client panels live in
`src/frontend/src/changes/`.

## RBAC

- `ADMIN`: administration, catalogue/users/thresholds, global reads.
- `MANAGER`: global stock and case operations, change log, region scope as
  configured; may not approve as the case owner on the transport edge.
- `SPECIALIST`: region-scoped operational work, case creation/progress,
  compliance input; no stock movement or global change log.
- Server-side authorization on every mutation. Client role checks only shape
  the UI. Direct-API negative tests are required.

## Contract

`docs/contracts/openapi.yaml` v0.3.0 is frozen. Key families: `/auth`,
`/regions/*`, `/regions/{id}/workspace`, `/regions/{id}/cases`,
`/cases/{id}/*`, `/stockpiles*`, `/changes`, `/overview/*`, `/admin/*`,
`/notifications`, `/replay/reset`, `/export/cases`, `/map-tiles/*`. The
stockpile block replaced the old order/demand block; `/demands` and
`/overview/orders` are gone.

## Decisions to read before changing behaviour

- `docs/architecture/decisions/ADR-0020-stockpile-five-state-and-change-log.md`
  (D-89..D-100).
- `docs/specs/12-assumptions-and-open-decisions.md` D-89..D-101.
- `docs/specs/11-demo-scenarios-and-evaluation.md` for the seed basis.
- `docs/specs/10-acceptance-and-traceability.md` for the AC that must pass.
