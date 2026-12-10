# 01 — Business Context and Alternatives

**Status:** approved at G1 (2026-12-06) · **Version:** 0.1 · **Date:** 2026-12-06

> **v0.2 amendment (2026-12-07):** the product is framed as an acquisition tracker — global portfolio reporting, an endless order ledger and multi-species cases — with weather demoted to trigger and evidence (D-60…D-69). The business context, alternatives and objectives are unchanged.

## 1. Problem

A fictional company supplies high-end interiors and craftsmanship — **musical instruments** (tonewood), **luxury furniture**, yachts, mansions and premium properties (Teczka A1). Its central acquisition department (Supply Chain, 8–10 specialists led by a Procurement Director, Teczka A4/A6) sources uncommon exotic timber through local contractors. Storms and other severe natural events can make lawful reclaimed or salvaged timber available, but a weather event is only an **investigation lead**. It does not prove that timber exists, that it is recoverable, or that it may be legally acquired (Teczka A3).

The core **value hypothesis** (Teczka A2/B1) is that accurately interpreting forecasts and current severe events in target regions increases acquired timber volume in m³ over a 24-month horizon without worsening supply timeliness, unit procurement cost / profitability, or regulatory compliance. Today staff monitor weather, species information, regulations and contractors independently. The process is fragmented, inconsistent, time-consuming and hard to scale. The company wants to centralise regional intelligence and automate routine deterministic work while keeping human accountability for sourcing and compliance.

## 2. Objectives

| ID | Objective | Measure |
|---|---|---|
| OBJ-01 | Centralise regional weather, timber, demand and contractor intelligence. | All five regions reachable through the persistent region tabs; one region scoped at a time; one case record per opportunity. |
| OBJ-02 | Reduce manual monitoring of forecasts and warnings (Teczka C3 M3: -80% effort h/lead target; A5 volume ~8–10 worthwhile leads/month). | Scheduled ingestion; staff only review high-signal exceptions and cases (Teczka C4 precision-over-volume trade-off). |
| OBJ-03 | Give staff a 72-hour outlook, official warnings where available, and a regional map (Teczka C3 M5: ≥ +48h advance lead time target). | Map with now/+24/+48/+72h; source and freshness visible; `lead_time_hours` recorded. |
| OBJ-04 | Identify, prioritise and track potential lawful sourcing cases with human accountability (Teczka C3 M1 +20% volume, M4 lead conversion, M2 unit cost guard). | Case lifecycle, evidence checklist, manager approval, audit, structured closure/evaluation export. |
| OBJ-05 | Measure the incremental value of AI over an already functional deterministic platform. | Phase 1 vs Phase 2 comparison on the same seeded scenario; M1–M5 evaluation crosswalk (`docs/specs/11` §5). |
| OBJ-06 | Deliver a working live student demo with real weather and safe, curated data. | Live mode + replay mode; no real personal data. |

## 3. Three comparison states

| State | Description | Role in the project |
|---|---|---|
| **AS-IS** | Staff independently check weather, species references and contractors (Teczka A5 steps 1–4 manual); decisions are manual and poorly recorded. | Baseline for the academic process analysis and Teczka Section D (*Baseline i alternatywa bez AI*). |
| **TO-BE A / Phase 1** | Deterministic digital platform: ingestion, rules, map, catalogue, CRM, demands, cases, compliance, audit, replay. Automates Teczka A5 steps 1–2 deterministically (zero AI). | Credible alternative to adopting AI (Teczka Section D). Must be independently useful. |
| **TO-BE B / Phase 2** | The same platform plus optional, advisory Gemini assistance (regional briefings `P2-01` and outreach drafts `P2-03`). | Hypothesis: reduces reading/drafting effort without changing accountability. |

Phase 2 must not replace, weaken or bypass Phase 1. The expected AI benefit is a hypothesis, not a predetermined conclusion.

## 4. Alternatives considered

| Alternative | Description | Why not chosen / status |
|---|---|---|
| A0 — Do nothing | Keep manual monitoring and spreadsheets. | Cheapest, but does not scale, loses provenance and cannot demonstrate a digital operating model. |
| A1 — Buy an off-the-shelf weather-risk or procurement tool | Commercial SaaS with alerts and supplier management. | No suitable free tier; does not model lawful timber sourcing, compliance evidence or the academic AS-IS/TO-BE comparison. |
| A2 — AI-first assistant | A chatbot that monitors weather and drafts sourcing actions. | Fails the “credible alternative to AI” requirement; hard to audit; provider quota and hallucination risk; compliance cannot be delegated. |
| A3 — Deterministic platform only (Phase 1) | Rules, map, CRM, cases, compliance. | **Chosen baseline.** Fully demonstrable without AI; most business value is expected here. |
| A4 — Deterministic platform + optional AI (Phase 2) | Add briefing, advisory analysis and drafting behind a switch. | **Chosen augmentation.** Measured against A3, not against A0. |
| A5 — Model-driven code generation | Generate the app from UML/DSL models. | Rejected for this scale: tooling and model–code sync cost exceed benefit; UML used only for state/ER diagrams. |

## 5. Chosen direction

**A3 now, A4 behind a gate.** The project delivers a modular monolith with a deterministic core, then a removable AI module. The academic analysis compares AS-IS, A3 and A4 on the same facts and scenario.

## 6. Scope

### In scope

- Five operational regions: Amazon Basin, Gulf of Mexico / Mesoamerica (Mexico, Guatemala, Belize, Honduras; excluding the US), India, China (Yunnan/Guangxi), Southeast Asia (Indonesia, Malaysia, Thailand, Vietnam).
- 30 weather monitoring points, 30 timber species (with Honduras, Ziricote *Cordia dodecandra*, and tonewood context documented in `D-38`), 15 fictional contractors, and an order ledger of ~10 rows per region plus the global rows (D-06 amended by D-67).
- Open-Meteo forecast ingestion; OpenWeatherMap map/current overlay; official or official-grade warnings where a free source exists; replay fixtures otherwise.
- Out-of-region difficult edge case documented from Teczka A7: Oregon wildfires / bigleaf maple (*Acer macrophyllum*), kept out of the 5 live operational regions (`D-05`, `D-38`) and handled only as an optional replay / GDACS / NASA EONET stress fixture.
- Timber catalogue with conservation/trade references and demo-curated habitat/susceptibility profile; contractor CRM; the orders ledger; deterministic correlation, priority and shortlist; alert-first workspace; multi-species cases with derived outcome and awarded contractor (including audited human severity override, `D-39`); evidence checklist; manager approval; user administration with default read-only accounts; notifications; audit; replay.
- Phase 2: regional briefing (P2-01), contractor communication drafts (P2-03), plus generation history, quota status, fallback and validation.

### Out of scope

- Real purchase orders, payments, shipping, live ERP integration (Teczka C3 M1/M2 financial/ERP baselines remain external; the demo exports structured evaluation metrics per `D-40`).
- Automated email/SMS/phone calls; telephony.
- Supplier portal.
- Real personal data, real contractor contacts, proprietary documents.
- Exact wild-tree locations or sensitive habitat targeting.
- Paid weather, map or AI services (Teczka A7 notes open and paid weather APIs ~1,000–1,500 events/year as a production vision; the demo strictly enforces free-tier-only feeds per `C-03` and `NFR-08`).
- Multi-agent LLM orchestration, fine-tuning, vector DB or RAG.
- Europe/US live operational regions (explicitly excluded by the owner, `D-05`, `D-38`).

## 7. Success criteria

| ID | Criterion |
|---|---|
| SC-01 | A fresh Phase 1 install works with no AI key and zero LLM calls. |
| SC-02 | The demo shows live weather for the five regions and a deterministic replay scenario end to end. |
| SC-03 | A case cannot be approved with missing mandatory evidence. |
| SC-04 | Every consequential action is attributable to a human and audited. |
| SC-05 | AI-on and AI-off runs use the same baseline; AI adds labelled advisory value only. |
| SC-06 | No paid API is required for the demo. |

## 8. Key assumptions and limitations

- Open-Meteo is free for this educational, non-commercial demo under its terms; this is not a guarantee for commercial deployment.
- Free official warning coverage in Asia/South America is fragmented. The system will label coverage limits and use curated replay fixtures where no reliable feed exists.
- Gemini free-tier limits are project-specific and may change. The model pool is configurable and must be confirmed in AI Studio.
- The demo uses fictional contractors and demands. Regulatory references are informational, dated and not legal advice.
