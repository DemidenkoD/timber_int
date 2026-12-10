# 03 — Financial and Cost Analysis

**Status:** academic pack for Phase 1 (T1-22, AC-21, D-25) · **Date:** 2026-12-07
**Scope:** Phase 1 (deterministic platform) only. Phase 2 Gemini is discussed at
exposure level in §1.4 and is otherwise out of scope.
**Evidence base:** `docs/teczka/`, `docs/specs/01`, `06`, `07`, `11`, `12`
(D-14/D-15/D-21/D-38), `docs/architecture/decisions/0008`, and the measured
resource figures in `docs/plans/phase-1-g2-evidence.md` §4.

Every figure carries one label:

| Label | Meaning |
|---|---|
| **[M]** | Measured in this project (evidence path or test run named). |
| **[P]** | Published by a provider, a project decision/spec, or the Teczka card. |
| **[A]** | Assumption made for this analysis and listed in §1.6. |

No currency conversion is performed. Effort is stated in person-weeks and
person-hours; cash cost is stated only where a price was actually verified.
Where no price was verified the entry says **unquoted**, not a guess.

## 1. Cost model

### 1.1 Development effort (Phase 1)

Phase 1 is built with a multi-agent SDD workflow (D-01, D-12, D-32). Effort is
estimated bottom-up from the task board rather than from calendar time, because
up to six coding subagents run concurrently and compress calendar duration far
more than person-effort.

| Workstream | Basis | Person-days | Person-weeks |
|---|---|---|---|
| Implementation (backend, frontend, integration, QA tasks) | 64 board rows × 1.5 pd **[A-01]** | 96 | 19.2 |
| Specifications, architecture, ADRs, contracts | 3 pw **[A-02]** | 15 | 3.0 |
| QA harness, E2E, replay fixtures, G2 evidence | 3 pw **[A-02]** | 15 | 3.0 |
| Review, coordination, rework | 2 pw **[A-02]** | 10 | 2.0 |
| **Total** | | **136** | **27.2** |

Planning range: **22–32 person-weeks**. The concurrency ceiling (6 coding
subagents, D-32) is a scheduling constraint, not an effort discount; it changes
how many calendar weeks 27 person-weeks occupy, and that calendar figure is
deliberately not claimed here. The 64-row count is **[M]** from
`docs/plans/phase-1-tasks.md`; the 1.5 pd average is the dominant uncertainty,
hence the range.

### 1.2 Runtime and hosting

The host ceiling is fixed at 2 vCPU / 4 GB RAM / 20 GB disk (D-14, NFR-09). The
local Compose demo must meet the same ceiling so it stays portable (D-15).

| Resource | Measured | Budget / ceiling | Remaining |
|---|---|---|---|
| Stack idle memory | 1.04 GiB mean / 1.08 GiB max **[M]** | 1.5 GB idle (NFR-09) | ≈ 0.34 GB below the idle cap |
| Stack peak memory | 1.02 GiB mean / 1.12 GiB max **[M]** | 2.5 GB peak (NFR-09) | ≈ 1.30 GB unused of the stack budget |
| Host memory after peak | — | 4 GiB nominal | ≈ 2.9 GiB for OS/page cache **[M]** |
| CPU at peak | 1.49 cores **[M]** | 2 vCPU, Compose quotas sum to 2.00 **[P]** | ≈ 0.5 core spare |
| Stack disk | ~2.7 GB (1.54 GB images + 1.1 GB pgdata) **[M]** | 20 GB | ≈ 17.3 GB free (86%) |

Unit note: the evidence pack reports GiB while AC-18 is worded in GB. 1.12 GiB
≈ 1.20 GB, so peak stack use is about **48% of the 2.5 GB peak budget** and
leaves the required ≥1 GB OS reserve intact. Memory, not CPU, is the binding
constraint (ADR-0008). Headroom is large enough that a 2× ingestion change is a
measurement question, not an automatic capacity purchase (§3.1).

### 1.3 Provider cost and free-tier limits

All Phase 1 providers are free/open (NFR-08, C-03). The constraint column names
the limit that actually binds, not the largest published number.

| Provider | Use | Free-tier constraint | Load imposed by this design | Failure mode if exceeded |
|---|---|---|---|---|
| **Open-Meteo** | Primary forecast, 72 h | 600/min, 5,000/h, 10,000/day, 300,000/month; free tier is **non-commercial**; CC BY 4.0 **[P]** (pricing page, accessed 2026-12-07) | 5 regional batches × 24 cycles ≈ 120 calls/day ≈ 3,600/month, ~1.2% of the monthly cap **[A-03]** | 429/timeout → backoff, keep last-good, mark `STALE`/`PARTIAL`, skip cycle. No paid endpoint. |
| **OWM Weather Maps 1.0** | Raster overlay | 60 calls/min, 1,000,000/month; tiles update ~3 h **[P]** (specs/07; not re-verified) | Server proxy with ≥3 h cache; 2 default layers. Cold-cache burst is bounded by 60/min; monthly use is cache-dependent, order 10³–10⁴ tiles **[A-04]** | 429 → serve cached tile, else hide overlay with a status note; basemap and list view remain. |
| **National CAP feeds** (INMET, SMN, CMA/WMO, NDMA, MET Malaysia) | Official warnings | No published call quota; Malaysia 4 req/min; China volume high and must be deduped **[P]** | 6 feeds × 96 cycles/day ≈ 576 requests/day; Malaysia ≈ 0.07 req/min **[A-05]** | Backoff, `FAILED`/`STALE`, last-good retained; labelled fixtures cover gaps, never an all-clear. |
| **GDACS** | Disaster overlay | No published call quota; ≤100 records/request **[P]** | 96 requests/day **[A-05]** | Backoff; overlay marked stale; excluded from automatic correlation. |
| **OpenFreeMap** | Basemap | Public instance: no published view/request limit; offline caps 3,000 tiles / 50 MB / 4 parallel; attribution required **[P]** (site, accessed 2026-12-07) | Online basemap only; no offline download **[P]** | Basemap unavailable → map degrades, list/table alternative remains; no paid tile fallback. |
| **Gemini** | Phase 2 only | See §1.4 | 0 in Phase 1 **[M]** `make ai-scan` | AI off; Phase 1 continues. |

Attribution (Open-Meteo CC BY 4.0, OpenWeather, OpenFreeMap/OpenStreetMap,
issuing warning authorities) is a licence condition. Removing it is a
compliance failure, not a cost saving.

### 1.4 Phase 2 Gemini free-tier exposure (out of Phase 1 scope)

Phase 2 is advisory only and remains behind Gate G2. Google does not publish
per-model RPM/RPD/TPM for text models; the values in `docs/specs/09` are
owner-observed and project-specific **[P]**, to be confirmed in AI Studio
(D-27). The cost exposure is therefore **operational, not monetary**: quota is
consumed per briefing/draft, the gateway falls back across the configured model
pool, and project-wide exhaustion stops AI while Phase 1 continues. There is no
paid fallback, no billing and no key rotation (NFR-08, specs/09). Any paid path
would require owner approval and an ADR. Phase 2 effort and quota headroom are
not estimated here.

### 1.5 Manual work displaced and break-even

Teczka gives the process shape but no measured baseline: all five C3 metrics are
status `Z`. The figures below are an **illustrative estimate**, not a measurement.

| Manual cost bucket | Derivation | Hours/month |
|---|---|---|
| Scheduled feed monitoring (A5 steps 1–2) | 9 specialists × 2 h/week **[A-06]** | 78 |
| Initial triage per worthwhile lead | 9 leads/month (Teczka A5) × 2 h **[A-07]** | 18 |
| False-positive verification | 2 cases/month **[A-08]** × 6 h/case **[P]** (Teczka B2.1) | 12 |
| **Baseline total** | | **108** |

At the M3 target of −80% **[P]** (a target, not a measurement), 21.6 h/month of
handling remains. Adding 6.5 h/month of system operation **[A-09]** gives
**28.1 h/month remaining**, so the **net saving is 108 − 28.1 ≈ 80 h/month**.

Break-even uses the build estimate from §1.1: **1,080 person-hours ÷ 80 h/month
≈ 13.5 months**. Sensitivity of the payback to the (unmeasured) saving:

| Net saving | Payback on 1,080 build-hours |
|---|---|
| 40 h/month | ~27 months |
| 80 h/month | ~13.5 months |
| 120 h/month | ~9 months |

This is a payback in **hours**, deliberately. Converting to currency requires a
loaded hourly rate supplied by Finance as an explicit assumption; none is
asserted here. The Teczka M3 target is a goal, not evidence that the saving
occurs, and M1/M4 (volume and conversion) are excluded from the payback because
they cannot be valued without real procurement data (D-40).

### 1.6 Assumption register

| ID | Assumption | Value | Basis | Sensitivity |
|---|---|---|---|---|
| A-01 | Average effort per board row | 1.5 person-days | Derived from 64 rows incl. tests/review | ±0.5 pd changes total by ±6.4 pw |
| A-02 | Non-implementation workstreams | 8 person-weeks total | Spec/QA/review experience | ±3 pw changes total by ±3 pw |
| A-03 | Forecast batching | 5 calls/cycle, hourly | 5 regions × 6 points, batched | Per-point batching → 720 calls/day, still <8% of daily cap |
| A-04 | OWM tile volume | 10³–10⁴/month | 2 layers, ≥3 h cache, demo traffic | 10× traffic still below 1M/month |
| A-05 | Warning/GDACS cycles | 96/day per feed | 15-min cadence (D-22) | Doubling cadence → 192/day, still trivial |
| A-06 | Monitoring effort | 2 h/week × 9 specialists | Teczka A6 headcount; hours unmeasured | 1 h/week halves the largest bucket |
| A-07 | Triage effort | 2 h/lead × 9 leads | Lead volume from Teczka A5 | 4 h/lead adds 18 h/month |
| A-08 | False-positive rate | 2 cases/month | Illustrative; B2.1 cost is published | 1/month removes 6 h |
| A-09 | System operation | 1.5 h/week | Single-operator demo | 3 h/week removes ~half the net saving |
| A-10 | Hosting price | Unquoted | VPS provider/domain deferred (OD-05) | Any price requires a verified quote |

## 2. One-year total cost of ownership

Cash cost is **0** for every line that was actually verified. The staging VPS
subscription is the only recurring cash line and stays **unquoted** until OD-05
is decided. Effort is shown separately so hours are never silently converted
into money.

| Line (year 1) | Local demo (D-15) | Staging VPS (D-21) | What would break the free tier → response |
|---|---|---|---|
| Compute / host | Existing workstation; no incremental verified cash cost **[A]** | 2 vCPU / 4 GB / 20 GB; price unquoted (OD-05) | Need > 4 GB / 2 vCPU → reduce features or move staging; no silent upgrade |
| Disk | 2.7 GB used **[M]** | 2.7 GB of 20 GB **[M]** | 20 GB reached → retention pruning + `pg_dump` rotation; larger disk is a paid, ADR-gated change |
| Weather / map APIs | 0 **[P]** | 0 **[P]** | Quota or licence change → degrade to cache/last-good/fixtures (§3.3) |
| AI (Phase 2) | 0 (not installed) **[M]** | 0 (free tier only) **[P]** | Quota exhausted → AI off, Phase 1 continues |
| Build effort (one-off) | ~27 person-weeks **[A]** | Same artefacts, no rebuild | Scope growth → re-estimate, not an API upgrade |
| Operations | Demo operator only | ~78 person-hours/year **[A-09]** | Ops burden > ~10 h/month → local-only demo |
| Backup / monitoring | None beyond repo | Nightly `pg_dump` + storage snapshot **[P]** | Disk pressure → shorter retention, off-host copy is a paid decision |
| **Verified annual cash** | **0** | **0 verified; subscription unquoted** | Any non-zero cost requires owner approval + ADR (NFR-08) |

## 3. Sensitivity and documented degradation paths

### 3.1 Ingestion frequency doubles

Forecast cadence 60 → 30 min raises Open-Meteo use from ~120 to ~240 calls/day
(~7,200/month, ~2.4% of the 300k cap) and doubles persisted forecast rows. At
30 points × 72 hourly values, one cycle writes 2,160 rows; 48 cycles/day is
~104k rows/day and ~9.3M rows over the 90-day retention window. Quota is not the
constraint; disk growth and ingestion CPU are. Path: measure pgdata and peak RSS
first; stagger regional batches; shorten forecast retention or store 3-hourly
values for older hours; keep warnings at 15 min (Malaysia stays far below
4/min). If measurements breach NFR-09, revert to 60 min rather than buying
capacity.

### 3.2 The VPS is 2 GB instead of 4 GB

Measured peak 1.12 GiB is ~60% of a 2 GB host (≈1.86 GiB), leaving ~0.74 GiB
for the OS — below the ≥1 GB reserve AC-18 requires. `docs/specs/06` §7 already
calls 2 GB a stretch target, not a guarantee. Documented path, in order:
(1) keep the local Compose demo as the primary target (D-15); (2) if staging
must run on 2 GB, cut `shared_buffers` to 128 MB, keep one worker and one
connection pool, disable the OWM overlay and optional GDACS/EONET feeds, and
run replay-only for acceptance; (3) if it still OOMs, staging is not deployed on
2 GB. No claim is made that the stack fits 2 GB.

### 3.3 A provider introduces a paid tier

The response is fixed by NFR-08 and must be a degradation path, never an invented
price or an automatic upgrade:

1. Keep last-good data and label it `STALE`/`PARTIAL`; show `UNKNOWN` where
   coverage is lost (§5 of specs/07).
2. Serve cached OWM tiles or hide the overlay; keep the basemap and list view.
3. Substitute another free/official source, or self-host an open-source
   provider (Open-Meteo server is AGPLv3). Self-hosting adds an always-on
   service and probably breaks the 4 GB budget, so it needs an ADR.
4. Fall back to checked-in replay fixtures and run the demo in replay mode.

A commercial licence (for example Open-Meteo's non-commercial free tier) is an
owner decision with legal and cost consequences. It is not triggered
automatically by this system, and the academic demo remains non-commercial.

## 4. What this analysis does not claim

- **No real procurement prices.** Timber prices, transport, duties and margin
  are not modelled; M1/M2 stay external to the demo (D-40).
- **No legal or compliance valuation.** Permits and CITES references are
  informational, dated and not legal advice.
- **No guaranteed savings.** All C3 metrics are `Z`; the 80% effort reduction is
  a target, and the payback table is arithmetic on an assumption, not a result.
- **No verified hosting price.** OD-05 is open; the VPS line is unquoted.
- **No re-verification of OWM limits.** They are quoted from specs/07; the
  public pricing page is JavaScript-rendered and did not expose the free-plan
  table on 2026-12-07.
- **No Phase 2 cost or quota guarantee.** Gemini limits are project-specific
  and may change (D-27).
- **No currency conversion.** Any PLN/EUR/USD figure would require a stated
  loaded rate and a price source.

## 5. Traceability

| Requirement | How this document satisfies it |
|---|---|
| **AC-21** — financial/cost analysis matching the implemented system, with `Z` assumptions and simulated figures labelled | §1.1 effort from the real board; §1.2 measured runtime; §1.3 provider limits actually enforced by the adapters; §1.5–1.6 label every estimate `[A]` and the M3 target `[P]` |
| **NFR-08** — zero paid AI, free-tier providers, no paid fallback | §1.3–1.4, §2, §3.3; the only permitted response to quota is degradation, and any non-zero cost needs owner approval + ADR |
| **NFR-09 / AC-18** — 2 vCPU / 4 GB / 20 GB, ≥1 GB headroom | §1.2 headroom table and §3.2 2 GB sensitivity |
| **D-14 / D-15 / D-21** — host ceiling and two deployment targets | §1.2, §2, §3.2 |
| **D-25 / D-38** — academic pack, Teczka as business source | §1.5 uses Teczka A5/A6/B2.1/C3; §4 states the limits |

**Sources checked on 2026-12-07:** Open-Meteo pricing page (free-tier limits and
non-commercial licence); OpenFreeMap site (public-instance terms, offline caps,
attribution). All other provider figures are **[P]** from `docs/specs/07` and
were not independently re-fetched.
