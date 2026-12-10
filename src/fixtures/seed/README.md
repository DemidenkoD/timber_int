# LIVE seed dataset (T1-03)

Source of truth for the deterministic demo dataset in `docs/specs/11` §1.
Loaded by `app.seed`; the loader never calls the network. Domain rows only: the
single operator account is seeded separately by `app.auth.seed` (T1-04), and
`load` invokes it when `ADMIN_PASSWORD` is configured.

## Contents

| File | Rows | Purpose |
|---|---|---|
| `manifest.json` | — | Mode, id namespace, reviewed date and expected counts |
| `regions.json` | 5 | Broad operational `MULTIPOLYGON` approximations, SRID 4326 |
| `monitoring_points.json` | 30 | Six representative points per region |
| `timber_species.json` | 30 | Catalogue entries with dated, informational CITES/conservation references |
| `species_distributions.json` | 38 | Region-level presence only (no occurrence coordinates) plus the D-67 habitat/susceptibility/salvage profile |
| `regulatory_restrictions.json` | 16 | CITES Appendix I/II rows plus one Chinese national protection row |
| `contractors.json` | 15 | Fictional contractors, three per region; one restricted-material-qualified `APPROVED`/`SALVAGE` contractor per region |
| `demands.json` | 13 | Twelve `ACTIVE` and one `PAUSED` ledger row (D-23); each states `scope`, `period` and `period_start`, including one `GLOBAL` row |

Every file has `"mode": "LIVE"`. Replay fixtures belong in `src/fixtures/replay`
(T1-19) and must never reuse these ids.

## Deterministic identifiers

IDs are `uuid5(SEED_NAMESPACE, "LIVE:<kind>:<natural key>")` using the fixed
namespace in `app.seed.ids`. Natural keys are region code, region+point name,
scientific name, species+region, contractor name, and so on. This makes
`python -m app.seed load` idempotent and lets `reset` delete exactly the seeded
rows without touching unrelated LIVE data.

## Command line

```bash
cd src/backend
python -m app.seed load          # idempotent upsert in one transaction
python -m app.seed load --reset  # reset then load, same transaction
python -m app.seed reset         # remove only deterministically seeded rows
```

If `app.auth.seed.seed_admin` is importable and `ADMIN_PASSWORD` is configured,
`load` also seeds the operator from T1-04. Otherwise it logs a skip. The
deterministic domain data commits independently of the operator seed.

`reset` deletes only deterministic seed rows. Once weather, warnings, alerts or
cases reference those regions, every FK is `ON DELETE RESTRICT`, so `reset`
fails safely and rolls back instead of cascading. Reset on a fresh demo database,
or drop the volume (`./app.sh reset`), before re-seeding.

## Data rules and assumptions

- **Regions:** operational approximations only, not legal boundaries. No Europe
  or US operational region exists.
- **Species profiles (D-67/D-69):** every distribution carries `habitat`,
  `hazard_susceptibility` and `salvage_suitability`. The susceptibility object
  is keyed only by `WIND`/`STORM`/`FLOOD`/`PRECIP`/`FIRE` with
  `LOW`/`MEDIUM`/`HIGH` values; a present key makes the species a candidate and
  a missing key would be `UNKNOWN`. These are demo-curated broad reference
  notes, never an ecological, commercial or legal claim.
- **Species:** CITES and conservation fields are informational, dated
  (`2026-12-01` review, `2026-12-06` source access) and marked "verify". They
  are not legal advice. Distribution is region-level presence, never
  commercial availability or specimen coordinates.
- **Regulatory restrictions:** seeded for the 15 CITES-listed species in
  `docs/specs/11` §1.3 plus *Phoebe zhennan* (national protection in China).
  Unknown or absent restrictions must remain explicit in the application; the
  seed does not imply eligibility.
- **Contractors:** all fictional (`fictional = true`). Contractors 3
  (`PENDING`), 9 (`SUSPENDED`) and 12 (`PENDING`) stay non-eligible so the
  shortlist negative paths remain testable. Contractors 5 and 14 hold the
  restricted-material qualification for the additional authorised review path.
- **Demand priorities:** `HIGH = 5`, `MEDIUM = 3`, `LOW = 1`, matching the
  bounded 1..5 model constraint. Demand #4 is seeded with `IND-WGH` as its
  primary region; `secondary_region_codes: ["SEA-ISL"]` records the descriptive
  second region until a multi-region demand model is approved (A-11).
- **Order ledger (D-62):** every row states `scope`, `period` and `period_start`
  explicitly; `period_start` is the first day of the period. One `GLOBAL` row
  has `region_code: null` and is never summed with regional rows. Every region
  has at least two `ACTIVE` m³ rows.
- **Only `ACTIVE` demands correlate (BR-04):** the one `PAUSED` demand
  (*Cedrela fissilis*, 8 m³, `SAM-AMZ`) exists specifically to prove that a
  paused demand never creates a case, including when region and species match.

## Case display codes (D-81, T1-57)

A case's on-screen reference is `<region short code>-<species code>-<number>`,
e.g. `AMZ-MAH-0001`. `regions.short_code` is the stable region segment; the
canonical region `code` stays the API/URL/RBAC key. `timber_species.code` is a
curated 3-letter trade code drawn from the species' first trade/common name.
Where two species would share a code, the second is disambiguated explicitly
(the rationale is in the "basis" column). The same literal mapping is embedded
in migration `0009_case_reference` so the migration is self-contained.

### Region short codes

| Region code | `short_code` | Basis |
|---|---|---|
| `SAM-AMZ` | `AMZ` | Amazon |
| `LAT-GULF` | `GLF` | Gulf of Mexico |
| `IND-WGH` | `IND` | India |
| `CHN-YUN` | `CHN` | China |
| `SEA-ISL` | `SEA` | Southeast Asia |

### Species trade codes

| Scientific name | First trade/common name | Code | Basis / collision resolution |
|---|---|---|---|
| *Swietenia macrophylla* | Big-leaf mahogany | `MAH` | Mahogany; the primary commercial mahogany |
| *Swietenia mahagoni* | Cuban mahogany | `CUB` | `MAH` taken; uses the Cuban trade name |
| *Cedrela odorata* | Spanish cedar | `SPC` | Spanish cedar |
| *Cedrela fissilis* | Cedro | `CEB` | `CED`/`SPC` family clash; uses "Cedro blanco" variant |
| *Dalbergia nigra* | Brazilian rosewood | `RSW` | Rosewood |
| *Dalbergia retusa* | Cocobolo | `COC` | Cocobolo, distinct trade name |
| *Dalbergia stevensonii* | Honduras rosewood | `HRW` | `RSW` taken; Honduras rosewood |
| *Dalbergia odorifera* | Huanghuali | `HUA` | Huanghuali |
| *Dalbergia cochinchinensis* | Siamese rosewood | `SIR` | Siamese rosewood |
| *Dalbergia oliveri* | Burmese rosewood | `BUR` | Burmese rosewood |
| *Dalbergia latifolia* | Indian rosewood | `IRW` | Indian rosewood |
| *Pterocarpus santalinus* | Red sandalwood | `RSA` | Red sandalwood (not rosewood) |
| *Pterocarpus indicus* | Narra | `NAR` | Narra |
| *Aquilaria malaccensis* | Agarwood | `AGR` | Agarwood |
| *Gyrinops spp.* | Agarwood | `GYR` | `AGR` taken; distinguished by genus |
| *Gonystylus spp.* | Ramin | `RAM` | Ramin |
| *Tectona grandis* | Teak | `TEK` | Teak |
| *Intsia bijuga* | Merbau | `MER` | Merbau |
| *Shorea spp.* | Meranti | `MRN` | `MER` taken; Meranti |
| *Dipterocarpus spp.* | Keruing | `KER` | Keruing |
| *Santalum album* | Indian sandalwood | `SAN` | Sandalwood genus |
| *Diospyros ebenum* | Ceylon ebony | `EBY` | Ebony |
| *Phoebe zhennan* | Nanmu | `NAN` | Nanmu |
| *Cinnamomum camphora* | Camphor | `CAM` | Camphor |
| *Toona sinensis* | Chinese mahogany | `CMA` | `MAH` taken; Chinese mahogany |
| *Hevea brasiliensis* | Rubberwood | `RUB` | Rubberwood |
| *Ochroma pyramidale* | Balsa | `BAL` | Balsa |
| *Hymenaea courbaril* | Jatoba | `JAT` | Jatoba |
| *Handroanthus spp.* | Ipe | `IPE` | Ipe |
| *Bertholletia excelsa* | Brazil nut | `BRN` | Brazil nut |

A species created later through the admin API or importer without an explicit
code receives a deterministic derived code (still `^[A-Z]{3}$`) so the column
can stay `NOT NULL`; only the 30 seeded species are curated.
