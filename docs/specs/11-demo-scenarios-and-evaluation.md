# 11 — Demo Scenarios, Seed Data and Evaluation

**Status:** approved at G1 (2026-12-06); v0.2 and v0.3 owner-directed amendments, G2 re-acceptance pending · **Version:** 0.3 · **Date:** 2026-12-09

> **v0.2 amendment (2026-12-07):** seed sizing grows to the order ledger (D-06, D-67), every region carries a seeded open `REPLAY` case, and the presentation flow starts from the read-only Global tab (D-60). The S1/S2 replay scenarios, their clocks and the evaluation design are unchanged.
>
> **v0.3 amendment (2026-12-09):** the order ledger becomes one global per-species stockpile (D-89/D-90), and the S1/S2 fixtures use the five-state case lifecycle with `IN_TRANSPORT` confirmation (D-91/D-98). The clocks and evaluation design are unchanged.

## 1. Seed dataset

Sizing: **5 regions, 30 monitoring points, 30 timber species, 15 contractors, one global stockpile row per stocked species with a movement ledger, 8 `LIVE` cases (2 `CLOSED`, 2 `IN_TRANSPORT`, 2 `IN_PROGRESS`, 2 `OPEN`) spread across regions, monitoring points and species, and ≥1 open `REPLAY` case per region.** All contractor and contact data is fictional. The seed prints a per-region coverage report and a test asserts the floors in `03`/`04` P1-16 (D-67, D-92).

### 1.1 Regions

| Code | Name (display, `D-80`) | Operational coverage | Points |
|---|---|---|---|
| `SAM-AMZ` | Amazon | Brazil, Peru, Colombia, Bolivia | 6 |
| `LAT-GULF` | Gulf | Mexico (Gulf/Pacific south), Guatemala, Belize, Honduras | 6 |
| `IND-WGH` | India | India | 6 |
| `CHN-YUN` | China | China (Yunnan/Guangxi) | 6 |
| `SEA-ISL` | SE Asia | Indonesia, Malaysia, Thailand, Vietnam | 6 |

No Europe or US operational regions. Geometries are broad operational approximations, not legal boundaries.

### 1.2 Monitoring points (30)

| Region | Point | Lat | Lon |
|---|---|---|---|
| SAM-AMZ | Manaus | -3.10 | -60.02 |
| SAM-AMZ | Belém | -1.46 | -48.50 |
| SAM-AMZ | Iquitos | -3.75 | -73.25 |
| SAM-AMZ | Pucallpa | -8.38 | -74.55 |
| SAM-AMZ | Leticia | -4.21 | -69.94 |
| SAM-AMZ | Porto Velho | -8.76 | -63.90 |
| LAT-GULF | Villahermosa | 17.99 | -92.93 |
| LAT-GULF | Campeche | 19.84 | -90.53 |
| LAT-GULF | Chetumal | 18.50 | -88.30 |
| LAT-GULF | Coatzacoalcos | 18.13 | -94.45 |
| LAT-GULF | Tapachula | 14.90 | -92.26 |
| LAT-GULF | Flores | 16.93 | -89.89 |
| IND-WGH | Kochi | 9.93 | 76.27 |
| IND-WGH | Mangaluru | 12.91 | 74.86 |
| IND-WGH | Panaji | 15.49 | 73.83 |
| IND-WGH | Pune | 18.52 | 73.86 |
| IND-WGH | Bhopal | 23.26 | 77.41 |
| IND-WGH | Guwahati | 26.14 | 91.74 |
| CHN-YUN | Kunming | 25.04 | 102.72 |
| CHN-YUN | Jinghong | 22.01 | 100.80 |
| CHN-YUN | Nanning | 22.82 | 108.32 |
| CHN-YUN | Guilin | 25.27 | 110.29 |
| CHN-YUN | Wuzhou | 23.48 | 111.28 |
| CHN-YUN | Haikou | 20.04 | 110.20 |
| SEA-ISL | Jakarta | -6.21 | 106.85 |
| SEA-ISL | Pontianak | -0.03 | 109.33 |
| SEA-ISL | Kuching | 1.55 | 110.34 |
| SEA-ISL | Kota Kinabalu | 5.98 | 116.07 |
| SEA-ISL | Bangkok | 13.76 | 100.50 |
| SEA-ISL | Ho Chi Minh City | 10.82 | 106.63 |

### 1.3 Timber species (30)

CITES/conservation status is **informational, dated and must be verified** against Species+/CITES and national law. It is not legal advice.

| # | Scientific name | Common name | Region(s) | CITES (verify) |
|---|---|---|---|---|
| 1 | *Swietenia macrophylla* | Big-leaf mahogany | SAM-AMZ, LAT-GULF | II |
| 2 | *Swietenia mahagoni* | Cuban mahogany | LAT-GULF | II |
| 3 | *Cedrela odorata* | Spanish cedar | SAM-AMZ, LAT-GULF | II |
| 4 | *Cedrela fissilis* | Cedro | SAM-AMZ | II |
| 5 | *Dalbergia nigra* | Brazilian rosewood | SAM-AMZ | I |
| 6 | *Dalbergia retusa* | Cocobolo | LAT-GULF | II |
| 7 | *Dalbergia stevensonii* | Honduras rosewood | LAT-GULF | II |
| 8 | *Dalbergia odorifera* | Huanghuali | CHN-YUN | II |
| 9 | *Dalbergia cochinchinensis* | Siamese rosewood | SEA-ISL | II |
| 10 | *Dalbergia oliveri* | Burmese rosewood | SEA-ISL | II |
| 11 | *Dalbergia latifolia* | Indian rosewood | IND-WGH | II |
| 12 | *Pterocarpus santalinus* | Red sandalwood | IND-WGH | II |
| 13 | *Pterocarpus indicus* | Narra | SEA-ISL | Not listed (verify) |
| 14 | *Aquilaria malaccensis* | Agarwood | SEA-ISL | II |
| 15 | *Gyrinops spp.* | Agarwood | SEA-ISL | II |
| 16 | *Gonystylus spp.* | Ramin | SEA-ISL | II |
| 17 | *Tectona grandis* | Teak | IND-WGH, SEA-ISL | Not listed |
| 18 | *Intsia bijuga* | Merbau | SEA-ISL | Not listed |
| 19 | *Shorea spp.* | Meranti / Balau | SEA-ISL | Not listed (verify) |
| 20 | *Dipterocarpus spp.* | Keruing | SEA-ISL | Not listed (verify) |
| 21 | *Santalum album* | Indian sandalwood | IND-WGH | Not listed (verify) |
| 22 | *Diospyros ebenum* | Ceylon ebony | IND-WGH | Not listed (verify) |
| 23 | *Phoebe zhennan* | Nanmu | CHN-YUN | Not listed (protected in China) |
| 24 | *Cinnamomum camphora* | Camphor | CHN-YUN | Not listed |
| 25 | *Toona sinensis* | Chinese mahogany | CHN-YUN | Not listed |
| 26 | *Hevea brasiliensis* | Rubberwood | SAM-AMZ, SEA-ISL | Not listed |
| 27 | *Ochroma pyramidale* | Balsa | SAM-AMZ, LAT-GULF | Not listed |
| 28 | *Hymenaea courbaril* | Jatoba | SAM-AMZ | Not listed |
| 29 | *Handroanthus spp.* | Ipe | SAM-AMZ | Not listed |
| 30 | *Bertholletia excelsa* | Brazil nut | SAM-AMZ | Not listed |

### 1.4 Contractors (15, fictional)

| # | Name | Country | Languages | Status | Capabilities | Restricted-material qualification |
|---|---|---|---|---|---|---|
| 1 | VerdeOrigen Ltda | Brazil | pt-BR | APPROVED | salvage, transport, milling | No |
| 2 | Andes Timber Collective | Peru | es-PE | APPROVED | salvage, storage | No |
| 3 | Selva Legal S.A.S. | Colombia | es-CO | PENDING | salvage, export docs | No |
| 4 | Maderas del Golfo | Mexico | es-MX | APPROVED | salvage, transport | No |
| 5 | Belize Hardwood Partners | Belize | en-BZ | APPROVED | salvage, milling, export docs | **Yes** |
| 6 | Cedro Maya S.A. | Guatemala | es-GT | APPROVED | salvage, storage | No |
| 7 | Western Ghats Woodworks | India | en-IN | APPROVED | salvage, milling | No |
| 8 | Malabar Salvage Co. | India | ml-IN, en-IN | APPROVED | salvage, transport | No |
| 9 | Deccan Timber Associates | India | hi-IN, en-IN | SUSPENDED | salvage | No |
| 10 | Yunnan Fine Woods | China | zh-CN | APPROVED | salvage, milling | No |
| 11 | Guangxi Hardwood Guild | China | zh-CN | APPROVED | salvage, storage | No |
| 12 | Pearl River Reclaimed Timber | China | zh-CN, en | PENDING | salvage | No |
| 13 | Nusantara Salvage | Indonesia | id-ID | APPROVED | salvage, transport | No |
| 14 | Malaya Timber Recovery | Malaysia | ms-MY, en | APPROVED | salvage, milling, export docs | **Yes** |
| 15 | Mekong Wood Collective | Thailand / Vietnam | th-TH, vi-VN, en | APPROVED | salvage, storage | No |

Coverage: 3 per region. Contractors 3, 9 and 12 are excluded from shortlists to exercise negative paths.

### 1.5 Global stockpile (one row per species; 13 pre-v0.3 demand rows collapse to these species rows)

The table below is the **v0.3 stockpile basis**. Each species has exactly one global row regardless of how many regions could supply it; `desired` is the only entered figure and the four derived quantities come from the seeded cases and movements (`03` §BR-12). Row numbers stay the demo's reference IDs.

| # | Species | Desired m³ | Region presence | Seeded effect |
|---|---|---|---|---|
| 1 | *Swietenia macrophylla* | 40 | SAM-AMZ | `OPEN` case, gap 40 |
| 2 | *Cedrela odorata* | 25 | LAT-GULF | `IN_PROGRESS` case, gap 25 |
| 3 | *Dalbergia retusa* | 5 | LAT-GULF | `IN_TRANSPORT` expected 5, gap 0 |
| 4 | *Tectona grandis* | 120 | IND-WGH / SEA-ISL | 60 in stock, gap 60 |
| 5 | *Dalbergia latifolia* | 15 | IND-WGH | `IN_PROGRESS` case, gap 15 |
| 6 | *Pterocarpus santalinus* | 2 | IND-WGH | `OPEN` case, gap 2 |
| 7 | *Dalbergia odorifera* | 3 | CHN-YUN | `IN_TRANSPORT` expected 3, gap 0 |
| 8 | *Phoebe zhennan* | 10 | CHN-YUN | `CLOSED` case, 10 in stock, gap 0 |
| 9 | *Intsia bijuga* | 60 | SEA-ISL | `OPEN`/`IN_PROGRESS` pipeline, gap 25 |
| 10 | *Aquilaria malaccensis* | 1 | SEA-ISL | no case, gap 1 |
| 11 | *Cedrela fissilis* | 8 | SAM-AMZ | `CLOSED` case, 8 in stock, gap 0 |

Row #11 replaces the old `PAUSED` row as the negative correlation path: the species is present and the row exists, but `to_acquire_m3 = 0` after the seeded close, so a weather event for it must not create a case (BR-04, D-89). The two `CLOSED` cases behind rows #8 and #11 carry the `LIVE` acquired volumes; the movement ledger seeds at least one consumption so `in_stock` is not simply the sum of closes.

## 2. Replay scenario S1 — “Cyclone Nusantara” (fictional)

**Region:** SEA-ISL (West Kalimantan / Sarawak). **Clock:** fixed start `2027-01-18T00:00:00Z`.

| Element | Fixture |
|---|---|
| Forecast | Pontianak and Kuching: gusts rising to 120 km/h, 180 mm/24h precipitation, severe weather code; 72h window. |
| Internal alert | Two internal alerts sharing the window: `SEA-GUST-01` (gust ≥ 90 km/h) and `SEA-RAIN-01` (24h precip ≥ 100 mm), both severity HIGH; the dashboard unions them, tests assert per rule (ADR-0010). |
| Official-grade warning | `REPLAY-CAP-S1-001`, cyclone warning, severity Severe, area polygon over West Kalimantan/Sarawak, valid 2027-01-18T06:00Z → 2027-01-20T00:00Z. Labelled `SYNTHETIC OFFICIAL-GRADE`. |
| Stockpile gap | #9 *Intsia bijuga*, global desired 60 m³; the confirmed `IN_TRANSPORT` volume of 35 m³ sits on the road, so `to_acquire` is 25 m³. |
| Stock effect | After the close, 35 m³ moves from on the road to in stock and `to_acquire` stays 25 m³ (D-89). |
| Case | “Potential reclaimed merbau — West Kalimantan”, key `SEA-ISL-S1-<dedup hash prefix>` — the v0.3 `case_key` is region + scenario trigger + a 12-character dedup digest; the demand segment is gone (ADR-0020 §3.6). |
| Shortlist | Nusantara Salvage (primary), Malaya Timber Recovery (primary, restricted qualification), Mekong Wood Collective (secondary). |
| Contact | Simulated email to Nusantara Salvage; reply claims 35 m³ available, documents pending. |
| Evidence | Ownership letter `VALID`; salvage permit `MISSING`; origin `VALID`; species ID `VALID`; export permission `UNKNOWN`. |
| First review | Checklist `PENDING` with the salvage permit missing (a checklist state, not a case status). |
| Resolution | Permit uploaded `VALID`; export permission reviewed `VALID`; review passes; manager records the confirmation and moves to `IN_TRANSPORT`; close records the acquired volume and outcome. |
| Warning update | At T+6h the warning is upgraded; at T+30h it is cancelled. Case status and history are preserved. |

### Alternative branches

- **No-gap branch:** raise the seeded in-stock/on-the-road volume to cover desired (`to_acquire <= 0`); no automatic case; manual investigation with reason.
- **Stale-data branch:** fail the Open-Meteo job; show last-good data as stale.
- **Quota branch:** mock primary model 429; fallback succeeds; then exhaust all models.

## 3. Replay scenario S2 — “Madeira flood” (fictional)

**Region:** SAM-AMZ (Amazonas / Rondônia). **Clock:** fixed start `2027-02-08T00:00:00Z`.

| Element | Fixture |
|---|---|
| Forecast | Manaus and Porto Velho: 150 mm/24h precipitation, severe weather code; 72h window. |
| Internal alert | Rule `SAM-RAIN-01` (24h precip ≥ 120 mm) → interval, severity HIGH. |
| Official-grade warning | `REPLAY-CAP-S2-001`, flood warning, severity Severe, area polygon over Amazonas/Rondônia, valid 2027-02-08T12:00Z → 2027-02-11T12:00Z. Labelled `SYNTHETIC OFFICIAL-GRADE`. |
| Stockpile gap | #1 *Swietenia macrophylla*, global desired 40 m³, nothing on the road; `to_acquire` is 40 m³. |
| Stock effect | The `REPLAY` stockpile mirrors the `LIVE` shape so the scenario stays self-contained and resettable. |
| Negative correlation | Row #11 (*Cedrela fissilis*, SAM-AMZ) exists with `to_acquire = 0` and must not produce a case (BR-04, D-89). |
| Case | “Potential reclaimed mahogany — Rio Madeira”, key derived from the region, scenario trigger and mode (no demand segment). |
| Shortlist | VerdeOrigen Ltda (primary), Andes Timber Collective (secondary); Selva Legal S.A.S. excluded `PENDING` with a reason. |
| Contact | Simulated email to VerdeOrigen Ltda; reply claims 18 m³ available, ownership letter pending. |
| Evidence | Ownership letter `UNKNOWN`; salvage permit `VALID`; origin `VALID`; species ID `VALID`; export permission `VALID`. |
| First review | Checklist `PENDING` with the ownership letter `UNKNOWN` (a checklist state, not a case status). |
| Resolution | Letter uploaded `VALID`; review passes; manager confirms `IN_TRANSPORT`; close with acquired volume and outcome. |
| Warning update | Warning **expires naturally** at T+36h without an explicit cancellation; case and history are preserved. |

S2 exists to exercise a second region, natural warning expiry and the `to_acquire = 0` negative path alongside S1's upgrade/cancel path. A reset must return both scenarios to their initial state, including the `REPLAY` stockpile and its movements (ADR-0020).

> **v0.3.1 amendment (2026-12-10, T1-86):** S2 is a **documented manual walkthrough only**. The checked-in replay descriptors are `src/fixtures/replay/s1_storm.json` and `seeded_cases.json`; the old demand-toggle descriptors (`s1_active_demand.json`, `s2_paused_demand.json`) were retired with the demand ledger (D-89/D-102) and no S2 descriptor ships. The reset guarantee above is asserted for the S1 descriptor and the `REPLAY` stockpile in `tests/backend/replay`; the S2 table's figures are demo script, not a fixture contract.

### 3.1 Teczka Reference Cases (A7 Alignment)

The seeded dataset and scenarios map to the three reference cases in [`../teczka/zjazd-01-kontekst-i-sukces.md`](../teczka/zjazd-01-kontekst-i-sukces.md) (`D-38`) while keeping the base 5-region / 30-point / 30-species / 15-contractor counts intact and growing only the stockpile ledger (D-06, D-67, D-89):

| Teczka A7 Case | Description | Spec & Demo Mapping |
|---|---|---|
| **Typical case** (*Karnataka windstorm*) | Strong windstorm in Karnataka, India where sought timber species potentially occur. | Covered in `IND-WGH` (monitoring point **Mangaluru** in Karnataka + 5 Indian species such as *Dalbergia latifolia*, *Pterocarpus santalinus*, *Tectona grandis*, *Santalum album*, *Diospyros ebenum*). |
| **Model output** (*Cat 4 hurricane in Honduras, Belize, Guatemala → Honduran mahogany, Ziricote*) | Severe hurricane threatening timber stands of Honduran mahogany (*Swietenia macrophylla*) and Ziricote (*Cordia dodecandra*). | Covered in `LAT-GULF` (which includes Guatemala, Belize, and Honduras; *Swietenia macrophylla* is seeded as species #1). Documented catalog/seed extension (`D-38`): add a Honduras monitoring point, Ziricote (*Cordia dodecandra*), and a musical-instrument tonewood stockpile row when expanding past the Phase 1 baseline seed. |
| **Difficult case** (*Oregon wildfires → bigleaf maple*) | Wildfires in Oregon driving intensified logging where bigleaf maple (*Acer macrophyllum*) potentially occurs. | Explicitly **out of live operational regions** (`D-05`, no US/Europe live polling). Documented as an edge-case stress scenario (`D-38`) exercisable only via optional replay fixtures or GDACS / NASA EONET disaster-overlay fixtures, never as a live US region tab. |

## 4. Presentation flow (45–60 minutes)

1. **AS-IS** — show the manual process, pain points and lawful-sourcing responsibility.
2. **Global (reporting)** — the portfolio tab: the global stockpile block in m³, region activity and success, the partial-scope label when the account is scoped. Overview, Regions and global Cases are read-only; the Stockpile screen is the one global writer and is shown separately under step 5.
3. **Region workspace** — open on impactful alerts and open cases; show the hidden advisory/context count and the show-all control; enable a data layer to reveal weather/points and prove it is opt-in; open an alert popup with candidate species and the global stockpile gap; toggle the historical `FAILED`/`CLOSED` layer off and on.
4. **Create and work a case** — multi-species case with optional volumes, shortlist, manual contact, evidence, a missing permit blocks `IN_TRANSPORT`, manager confirmation, close with acquired volume, derived outcome, award contractor; show one `IN_PROGRESS → FAILED` case.
5. **Stockpile and change log** — edit `desired_m3` as a manager, record a consumption movement, show `to_acquire` rising and a surplus never clamped, then open the Cases and Stockpile change-log panels and show the before→after rows; a specialist session sees the read-only region view and no change-log button.
6. **Replay scenario** — switch to `REPLAY`; show the deterministic alert, correlation, case and shortlist with the same impact lens.
7. **Reset and Phase 2** — same scenario, `AI ON`; briefing, draft, human edit/copy; optionally reply extraction (if enabled).
8. **Read-only account** — sign in as an account without `CASE_OPEN`: create-case is disabled with a reason and the API returns `403`; an admin grants the permission and the next request succeeds.
9. **Failure demo** — primary 429 → fallback; then exhaustion; Phase 1 continues.
10. **Evaluation** — measured results vs assumptions, limitations, recommendation.

## 5. Evaluation design

Run the same scenario across AS-IS (manual exercise), Phase 1 and Phase 2 with consistent facts and comparable operators. Avoid causal claims from a tiny sample; acknowledge learning effects and simulated conditions.

### 5.1 Protocol and sample (D-26)

- **Sample:** 12 regional-briefing requests and 10 communication drafts, drawn from the fixed S1/S2 scenarios so every request has known evidence IDs.
- **Operators:** one operator for the academic evaluation, with the learning effect disclosed; the AS-IS manual exercise uses the same operator and facts.
- **Scoring:** a structured Likert rubric (groundedness, correctness of IDs, usefulness of next steps, unsupported claims, edit effort) plus deterministic correctness checks against the seeded evidence.
- **Reporting:** report medians and ranges, separate measured results from assumptions, and document limitations (single operator, simulated providers, fictional data).

| Metric | Measurement |
|---|---|
| Time to identify relevant case | Scenario event availability → first case identification. |
| Active handling time | Reading, triaging, researching, drafting, recording; excludes contractor wait and provider latency. |
| Time to prepare outreach | Case review start → human-approved simulated communication. |
| Relevance | Relevant/irrelevant opportunities and misses vs seeded expected outcome. |
| Evidence completeness | Checklist omissions detected; unresolved mandatory items at decision. |
| AI usefulness/factuality | Human rubric: grounded facts, correct IDs, useful next steps, unsupported claims, edit effort. |
| Operational availability/cost | Ingestion failures, fallback rate, AI latency, quota exhaustion, tokens/calls, paid cost = 0. |
| Human accountability | Consequential decisions human-approved and audited; unauthorized actions = 0. |

Capture raw timings, operator notes and rubric scores. Report medians and ranges, not only averages. Separate measured results from assumptions.

### 5.2 Teczka C3 Metrics Crosswalk & C1/C4 Alignment

All five Teczka C3 metrics carry status **`Z` (no baseline measurement yet)** in [`../teczka/zjazd-02-profil-jakosci-i-metryki.md`](../teczka/zjazd-02-profil-jakosci-i-metryki.md) and are mapped to the platform and academic evaluation as follows (`D-40`):

| Metric | Teczka Target & Horizon | Baseline (`Z`) | Platform / Demo Measurement Path |
|---|---|---|---|
| **M1** Volume growth (`%` m³) | ≥ +20% in 24 months (vs. 4-year quarterly average) | No baseline; requires ERP invoice/warehouse audit | Optional `acquired_volume_m3` on `CLOSED` cases exported via CSV/JSON (`P1-17`); full ERP reconciliation remains external. |
| **M2** Unit acquisition cost (`PLN/m³`) | No increase over 24 months | No baseline; requires finance + SC labor rate | External to demo (`01` §6 out of scope); tracked in academic financial model by *Kontroler finansowy* (`NFR-08` zero paid API cost = 0). |
| **M3** Human effort (`h/lead`) | ≥ -80% in 3 months | No baseline; 2-week AS-IS time log planned | Optional `effort_hours` on cases + academic `Active handling time` timing log. |
| **M4** Lead conversion (`%`) | Maintain or improve vs. manual in 12 months | No baseline; historical lead-to-PO audit | Derivable from terminal case statuses (`CLOSED` with acquired volume vs. `FAILED`) in CSV/JSON export. |
| **M5** Identification lead time (`h`) | ≥ +48h improvement in 6 months (positive = pre-event) | No baseline; AS-IS event vs. lead timestamps | Derived `lead_time_hours` (`closed_at − earliest TRIGGER alert fetched_at`, `03` §2.4 / ADR-0013 §5) in case CSV/JSON export (`P1-17`), leveraging the 72h forecast horizon (`P1-04`). |

Quality attributes (`C1`: accuracy/reliability, explainability, accountability/transparency, resilience, safety) and the precision-over-volume trade-off (`C4`: prioritise high-value leads to protect Supply Chain capacity from the ~6h/case false-positive cost in `B2.1`) are enforced directly by `P1-06`, `P1-10`, `P1-11`, `P1-12`, and `BR-01`–`BR-09`.

## 6. Demo data rules

- Contractors, contacts, replies, documents and stockpile rows are fictional.
- Species and regulatory references are real but broad, dated and marked “verify”; the habitat/hazard-susceptibility/salvage profile is demo-curated and labelled as such (D-67, A-17).
- Every alert carries a derived hazard class and impact tier; an unclassifiable alert is `UNKNOWN` and counted, never dropped. Overlay events stay context only (D-61, D-56).
- No exact sensitive specimen coordinates.
- Replay fixtures are checked in and versioned; the scenario is resettable; each region has at least one open `REPLAY` case (D-67).
- Live data is never mixed with replay data in the same query or screen without an explicit label.
