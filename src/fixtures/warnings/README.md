# Warning fixtures — `SYNTHETIC` (plus one recorded live sample)

**Provenance: `SYNTHETIC` / `SYNTHETIC OFFICIAL-GRADE`.** These files mirror the
*shape* of public warning feeds recorded on 2026-12-06. Every value is
hand-authored for the deterministic demo and test suite. They are **not** live
warnings, **not** recorded provider traffic, and must never be presented as
current hazards. No personal data is present.

The one exception is `gdacs_live_points_2026-12-06.json`: it is an **observed**
public GDACS response (`synthetic: false`, label `RECORDED LIVE SAMPLE`), kept
only as a point-assignment regression sample. It is still not a current hazard
surface — it is a dated recording — and the tests pin its fetch provenance.

Every JSON file has a top-level `_fixture` block. Synthetic files use
`synthetic: true`; the recorded sample uses `synthetic: false`:

```json
{
  "_fixture": {
    "source": "provider endpoint / format",
    "mode": "REPLAY",
    "fetched_at": "2026-12-06T00:05:00Z",
    "valid_from": "2026-12-06T00:00:00Z",
    "valid_to": "2026-12-07T00:00:00Z",
    "synthetic": true,
    "label": "SYNTHETIC OFFICIAL-GRADE",
    "notes": "Shape recorded from public API docs; values synthetic. ...",
    "attribution": "issuing authority"
  },
  "payload": "... provider-shaped body ..."
}
```

A recorded sample instead carries `synthetic: false`, a `label` containing
`RECORDED`, `notes` stating that it is an observed response, and the provider
features themselves (`features`/`events`) rather than a `payload` string.

`payload` is the raw provider-shaped body as a string (JSON, XML or HTML). The
tests extract it without touching the network. Files under `persistence/` are
the exception: they carry `records` (normalized `WarningRecord` templates),
not `payload`, and are used only by the warning-persistence tests. `mode` is `REPLAY`, so fixtures
can never be confused with live ingestion (C-04, C-16).

## Files

| File | Shape | Purpose |
|---|---|---|
| `inmet_active.json` | INMET `/avisos/ativos` JSON (`hoje`/`futuro`) | Mapping, polygon, missing geometry, update/expired status |
| `smn_mx_feed.json` | SMN/CONAGUA Atom feed | Feed entries; two link to synthetic CAP documents |
| `smn_mx_cap.json` | CAP 1.2 alert | CAP mapping, polygon, onset/expires |
| `smn_mx_cap_no_expiry.json` | CAP 1.2 alert without `expires` | Missing expiry → `valid_to = null` / `UNKNOWN` |
| `cma_wmo_rss.json` | WMO SWIC CMA CAP RSS | Chinese text preservation, county aggregation, dedupe |
| `ndma_sachet_index.json` | SACHET HTML CAP index | Index parsing, original identifier, missing detail → `PARTIAL` |
| `ndma_sachet_rss.json` | SACHET RSS variant | XML branch of the same adapter |
| `malaysia_met.json` | `data.gov.my` JSON array | Validity mapping, `No Advisory` skipped, missing `valid_to` |
| `gdacs_events.json` | GDACS GeoJSON `FeatureCollection` | Polygon and bbox geometry, overlay label, expired event |
| `gdacs_live_points_2026-12-06.json` | **Recorded live** GDACS GeoJSON 76 `Point` features (`synthetic: false`) | ADR-0018 point-assignment sample: 17 assigned / 59 outside; provenance and measured sets pinned |
| `malformed_partial.json` | Generic CAP RSS | One good item + two malformed items; a bad item must not abort the batch |
| `gap_coverage.json` | Coverage gap marker | Explicit `UNKNOWN`/`STALE` gaps (Peru, Bolivia, Colombia, Guatemala, IMD, Vietnam) |
| `persistence/warning_lifecycle.json` | Normalized `WarningRecord` templates (not a provider payload) | Persistence lifecycle for T1-08 service tests: created / revised / cancelled / expired templates sharing one business key |
| `event_type_map.json` | Normative classification table (not a provider payload) | D-61 event-type → hazard-class/impact-tier map copied from `specs/07` §5.6; loaded by the alert classification resolver, versioned as data |

## Attribution

| Source | Attribution |
|---|---|
| Brazil INMET | INMET — Instituto Nacional de Meteorologia |
| Mexico SMN/CONAGUA | SMN/CONAGUA — Servicio Meteorológico Nacional, CC BY 4.0 |
| China CMA / WMO SWIC | CMA — China Meteorological Administration via WMO SWIC |
| India NDMA SACHET | NDMA SACHET — Government of India |
| Malaysia MET | MET Malaysia / `data.gov.my`, CC BY 4.0 |
| GDACS | GDACS — Global Disaster Alert and Coordination System (overlay only) |

GDACS fixtures are labelled **disaster overlay**, never an official
meteorological warning. Gap fixtures use `SYNTHETIC GAP MARKER` and state that
absence of feed data does not mean absence of hazard.

Do not edit these files for live ingestion. Live payloads are fetched by the
adapters and normalized through the same parser/type path.
