# ADR-0007 — Warning Sources for Asia and South America

**Status:** accepted (owner, 2026-12-06) · **Date:** 2026-12-06

**Owner confirmation:** accepted 2026-12-06 per D-18 in `docs/specs/12` (resolves OD-01): all six zero-key P0 adapters plus labelled fixtures for coverage gaps; no scraping and no paid warning feed, and the P1/P2 adapters stay stretch.

## Context

The project excludes Europe and the US, so MeteoAlarm and NWS are not applicable. Official warning coverage in Asia and South America is fragmented. Research on 2026-12-06 verified several zero-key national CAP/RSS feeds, but also found stale, unreachable or nonexistent feeds for several countries.

## Decision

Use a **provider-agnostic warning adapter** with a registry of national feeds, plus **GDACS** as a clearly labelled global disaster overlay, plus **replay fixtures** for gaps.

MVP adapters (P0):

- Brazil INMET — GeoJSON `ativos` + RSS/CAP.
- Mexico SMN/CONAGUA — Atom → CAP, polygons, CC BY 4.0.
- China CMA via WMO SWIC mirror — CAP RSS, Chinese only, high volume.
- India NDMA SACHET — CAP index (zero-key); IMD API optional.
- Malaysia MET `data.gov.my` — JSON, 4 req/min, CC BY 4.0.
- GDACS — GeoJSON disaster overlay (not an official met warning).

Stretch (P1): Thailand TMD, Indonesia BMKG, Belize NMS.

Fixtures / `UNKNOWN` (P0, labelled `SYNTHETIC OFFICIAL-GRADE`): Peru, Bolivia, Guatemala, Vietnam, Colombia. They are never presented as live and are not counted as coverage.

Rules:

- Never relabel an internal threshold alert as an official warning.
- Missing geometry → `area_geojson = null`, `PARTIAL`; do not drop.
- Distinguish `OK`, `STALE`, `PARTIAL`, `FAILED`, `UNKNOWN` per feed.
- Poll every 15 min, staggered; respect provider rate limits.
- Preserve source IDs, CAP links, onset/expires, language and attribution.
- No scraping of HTML-only providers.
- OWM One Call alerts are not used (requires a paid subscription).

## Consequences

Positive:

- Real official warnings for all five regions at zero cost (Brazil, Mexico, China, India, Malaysia).
- Transparent coverage gaps instead of false confidence.
- Adapter registry makes adding feeds cheap.
- GDACS adds cyclone/flood context for the demo.

Negative:

- Six P0 adapters across five formats increase integration work.
- China is high-volume and Chinese-only; needs aggregation.
- India's IMD CAP feed is stale; SACHET is disaster-wide, not pure meteorology.
- Peru, Bolivia, Guatemala, Vietnam and Colombia remain gaps covered only by labelled fixtures (D-18).
- Feed availability can change without notice.

Mitigations: generic CAP parser, per-provider mapping config, fixtures, health states, coverage banner, P0/P1 split, adapter tests.

## Alternatives

- MeteoAlarm/NWS: not applicable to the selected regions.
- OWM One Call alerts: paid, coverage gaps, no polygons.
- ReliefWeb: approval, non-commercial, reporting lag; not a warning feed.
- Scraping national HTML pages: fragile and disrespectful of terms; rejected.
- Replay-only warnings: simplest, but loses the live-data credibility the brief wants.
