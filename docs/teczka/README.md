# Teczka — ASAI-EVAL05 AI System Assurance Cards

**Group:** 1 — *System wspierający supply chain*
**Course:** ASAI-EVAL05 · *Ocena jakości, wiarygodności i wartości systemów AI*
**System (1-sentence):** *Asystent AI do analizy wpływu globalnych zdarzeń pogodowych na możliwości pozyskania drewna egzotycznego.*

This directory holds the faithful transcripts of the group's **AI System Assurance Cards**, which serve as the **primary business and course-evaluation source of truth** for the Timber Intelligence Platform.

## Index

| Meeting / Zjazd | Sections | File | Updated |
|---|---|---|---|
| Strona tytułowa & Zjazd 1 | Title page, **A. Kontekst i pytanie decyzyjne** (A1–A7), **B. Sukces i porażka** (B1–B3) | [`zjazd-01-kontekst-i-sukces.md`](zjazd-01-kontekst-i-sukces.md) | 2026-12-06 |
| Zjazd 2 | **C. Profil jakości i metryki** (C1–C4, Kanwa pole 6) | [`zjazd-02-profil-jakosci-i-metryki.md`](zjazd-02-profil-jakosci-i-metryki.md) | 2026-12-06 |

### Upcoming Assurance Card sections (Zjazd 3–10)

- **Zjazd 3:** D. Baseline i alternatywa bez AI (Kanwa 7) · E. Drzewo wartości (Kanwa 3)
- **Zjazd 4:** F. Ekonomia błędu (Kanwa 5)
- **Zjazd 5:** G. Plan oceny (Kanwa 4)
- **Zjazd 6:** H. Plan dowodowy (Kanwa 8)
- **Zjazd 7:** I. Jakość dowodów (Kanwa 8)
- **Zjazd 8:** J. Ekonomia (Kanwa 9)
- **Zjazd 9:** K. Pilotaż i ponowna ocena (Kanwa 10)
- **Zjazd 10:** L. Plan sterowania wdrożeniem (Kanwa 11)

## Reconciliation with technical & demo constraints

The technical specifications in [`../specs/`](../specs/) align with these cards while enforcing non-negotiable engineering invariants ([`00-constitution.md`](../specs/00-constitution.md)) and agreed demo boundaries. Explicit reconciliations are recorded in [`../specs/12-assumptions-and-open-decisions.md`](../specs/12-assumptions-and-open-decisions.md):

- **D-38:** Teczka as primary business/course source of truth; 5 core live regions (`D-05`) and free-tier-only providers (`C-03`, `NFR-08`) preserved for the demo, with A7 Oregon wildfires / bigleaf maple documented as an out-of-region difficult edge case & optional replay/GDACS/EONET stress fixture, and Honduras / Ziricote (*Cordia dodecandra*) / tonewood framing aligned in `LAT-GULF`.
- **D-39:** Audited human severity/category override on `AcquisitionOpportunity` (`A5`), keeping raw `WeatherAlert` provenance immutable (`C-08`, `BR-01`).
- **D-40:** Evaluation and CSV/JSON export alignment (`C3` M1–M5: `lead_time_hours`, conversion outcomes, optional `acquired_volume_m3` and `effort_hours`; live ERP and financial unit-cost `PLN/m³` remain external).
