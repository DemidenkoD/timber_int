# 08 — UI and Workflows

**Status:** approved at G1 (2026-12-06); v0.2 and v0.3 owner-directed amendments, G2 re-acceptance pending · **Version:** 0.3 · **Date:** 2026-12-09

> **v0.2 amendment (2026-12-07, owner-directed):** the UI is refocused on weather alerts, orders and acquisition cases. Decisions D-60…D-67 are owner-locked; acceptance is AC-24…AC-28. This is a draft delta to an approved baseline and **G2 re-acceptance is pending**.
>
> **v0.3 amendment (2026-12-09, owner-directed):** Orders becomes the global stockpile (§4.8), the case lifecycle has five states (§4.5), the map gains a case-point source and an off-by-default historical layer (§4.3), and the Cases/Stockpile footers gain ADMIN/MANAGER change-log panels (§4.11) (D-89…D-98).

## 1. Design principles

- Desktop-first, responsive down to tablet; map has a list/table alternative.
- English UI. Contractor languages are data, not UI locales.
- Every data surface shows **source**, **freshness** and **mode** (`LIVE`/`REPLAY`).
- AI is visibly optional: `AI OFF` / `AI ON` is a first-class comparison control, separate from `LIVE` / `REPLAY`.
- No invented data. Loading, empty, error, partial, stale and unknown states are designed, not afterthoughts.
- **Progressive disclosure (`D-79`).** Long explanations live behind a small `?` popover beside the heading they explain. State is never hidden: `UNKNOWN`/`STALE`/`PARTIAL`/`FAILED` labels, counts, failure messages, coverage gaps, permission reasons, scope and mode labels, attribution and live-region lines stay permanently visible. Explanations that merely repeat a neighbour are deleted rather than duplicated.
- Consequential actions require confirmation and show success only after persistence.

## 2. Navigation

```text
Destination switcher (top bar): Global | Amazon | Gulf | India | China | SE Asia   (D-80: one short word; codes stay canonical)
  Global (reporting; the stockpile is the one writer)
    ├─ Overview
    ├─ Regions
    ├─ Cases
    ├─ Stockpile
    ├─ Contractors
    └─ Users (admin only)
  Region (each)
    └─ Workspace (map) | Alerts | Stockpile | Cases | Contractors | Timber catalogue
Administration (global)
  ├─ Regions & points
  ├─ Rules & thresholds
  ├─ Integrations & jobs
  ├─ Users & roles
  ├─ Audit
  └─ AI settings (Phase 2)
AI briefings (Phase 2, contextual)
```

**Global is a destination in the same switcher as the regions** (`D-73`, owner 2026-12-07): it is the first entry of one persistent switcher, not a separate chrome band above it. Selecting Global opens the reporting sections; selecting a region scopes the workspace. The band layout `T1-37` shipped is superseded; the reporting semantics (read-only, `GET` only, scope-intersected, every row region-attributed) are unchanged. Global's sections are local navigation inside the global panel, not a second switcher, and every action started there deep-links into the region surface that owns it, except the two documented writers: the admin-only **Users** screen (`§4.9`, `D-65`, mounted at both `/global/users` and `/admin/users`) and the **Stockpile** screen, whose `desired_m3` edits and movements are ADMIN/MANAGER-global (`§4.8`, `D-89`/`D-90`). Overview, Regions and the global Cases list stay read-only.

The **destination switcher is persistent chrome**. Selecting a region sets the active region and scopes the whole operational workspace (workspace map, stockpile, cases, contractors, alerts, catalogue presence) to that region. Only regions the user may access are shown. The active region is deep-linkable, restored on return and shown in the header; the default is the last used region or the first permitted one. Region sub-navigation is Workspace (map) / Alerts / Stockpile / Cases / Contractors / Timber catalogue. The **region landing is the Workspace**, and the pre-refocus Dashboard screen is removed (`D-74`): its counts, work queue and activity already exist in the Workspace, Alerts and the global Overview, so nothing loses a home.

There is **no standalone weather destination**. Weather is evidence, not a place: it appears in alert detail (§4.4), case trigger evidence (§4.5) and, optionally, as an opt-in map layer (§4.3). The region-scoped timber catalogue also stays a region surface rather than a global destination.

Phase 2 adds contextual panels inside existing screens; it does not create a separate replacement workflow.

## 3. Global chrome

- Top bar: company mark, **one destination switcher** whose first entry is Global and whose remaining entries are the permitted regions, active-region search, mode badges (`LIVE`/`REPLAY`, `AI OFF`/`AI ON`), notifications, user menu.
- Global destination semantics: read-only reporting across the caller's permitted regions, deep-linkable, and always labelled with its scope. Its links carry the target region with them, so a global row opens the region surface it belongs to rather than a mixed-region detail.
- Partial scope: a `SPECIALIST` sees the union of permitted regions and a persistent **“Partial view — n of m regions”** label next to the global title, plus the envelope `coverage_note` verbatim. `ADMIN` and `MANAGER` see all regions; a partial union is never rendered as a global total.
- Destination switcher: one entry per permitted region plus Global, keyboard accessible (`tablist`/`tab` semantics, arrows/Home/End), selected state visible by text and shape, deep-linkable route, and never shows regions outside the user's scope.
- Left navigation with counts for active alerts, my cases, approvals, scoped to the active region.
- Persistent **Integration health check** line stays **one line** (`D-82`): the label, exactly one aggregate badge and a `?` popover. The badge reads `Actual` when every provider is fresh; otherwise it reads the aggregate state **and the providers that are not healthy** (e.g. `PARTIAL · overlay`, `ERROR · warnings`). The popover holds the per-provider state, coverage note and last ingestion for the active region, the failure/`not an all-clear` clauses, and the link to health. A degraded provider, a non-empty `regionFailure` message and the aggregate state word are always readable **without** opening the popover, and no page shows a second freshness label beside it. On the global tab it collapses to the worst state across the permitted regions and names the regions it covers.
- No per-point weather chrome: no point popup, no forecast sparkline and no weather controls in the shell. Weather is opt-in map context (§4.3) or evidence in alert/case detail.
- Footer attribution: weather, map, warnings and botanical sources.

## 4. Screens

### 4.1 Login

- Username/password (D-24), generic error state, rate-limit message; no field reveals whether an account exists.
- No role selector in production; seeded credentials documented privately for the demo.

### 4.2 Overview and workspace landing

**Global Overview** (global destination, read-only):

- Period selector: **month / quarter / year**, defaulting to the current month; it applies to the case and alert figures on the screen. The stockpile block is point-in-time current state and is labelled as such rather than period-filtered.
- Global stockpile block in m³ (`03` §BR-12, D-89): desired, in stock, on the road, potential and to acquire, one row per species. The four derived figures are separate series — `potential` and `in stock` are never added together into one "progress" number — a missing figure is `UNKNOWN`, not zero, and a negative `to_acquire` is shown as **Surplus**, never clamped.
- Region activity table: region, open cases, cases closed as success or failed, species with a global `to_acquire > 0` (context only, explicitly global), alerts by impact tier, last ingestion. Sortable; `UNKNOWN` and empty regions are explicit. The **Global → Regions** destination renders the same table on its own page with its own period selector; it adds no new data and no mutation (D-60).
- Scope comes from the server envelope: `scope{regions_included, scope_complete, coverage_note}`. A specialist sees the partial-scope label of §3; an empty permitted scope is an explicit empty state, never an all-clear.
- Drill-through only: a region row opens that region's workspace; a count opens the matching filtered list. No mutation is offered anywhere in the global tab.
- No stock figure is attributed to a region: the stockpile block is global, and regional and global figures are never summed or split (§4.8, D-89).

**Workspace landing** (per active region, `D-74`). There is no separate region Dashboard
screen; the persistent switcher lands a region on its Workspace:

- Header: active region name/code and scope note, plus the freshest feed age.
- Acquisition bar: acquisition-window selector (`Active now` / `Next 24h` / `Next 72h` / `All`), the server lens
  counts (impactful shown, advisory/context/unknown hidden) with a `show all` control, the reference time in UTC
  and local, and the create-case action (`§4.3`).
- Map first: the workspace opens with the map at full width and most of the viewport, followed by a compact
  legend strip, then the impact-lensed alert list, then the open-case list (§4.3, `D-78`). The lists are
  stacked, never side by side, so their lengths cannot read as a misaligned two-column board. The list
  alternative carries the same records.
- Counts: the workspace lens states impactful alerts, hidden counts and open cases for the selected window; the
  region Cases list carries the awaiting-approval and owner filters (`§4.5`). No screen re-derives a count the
  server publishes.
- Recent activity: the case histories and the administration audit screen (`§4.9`); v0.2 keeps no separate
  region activity feed, and the absence of a feed is stated rather than implied.
- Empty state: “No active alerts in the selected region” with freshness timestamp, not “all clear”.

### 4.3 Workspace (map)

- MapLibre GL JS with OpenFreeMap Liberty style, rendered at the **top of the workspace, full width and most of the viewport height** (`D-78`). It is not the whole screen — the header, the legend strip and the alert/case lists remain — but it is the dominant evidence surface. It fits the active region by default (camera fit only, no boundary is drawn) and switching regions updates the map, layers and popup without a full-page reload (`D-75`).
- **Default drawing set (`D-75`, owner 2026-12-07): weather-alarm zones and case points.** Official warning areas are drawn as zones from provider geometry; internal alerts are drawn as **approximate zones** around the sampled location the rule evaluated, explicitly labelled as an approximation and never as an observed extent; cases are drawn as **points**. Nothing else is drawn by default.
- **Removed layers (`D-75`):** region geometry/limits, monitoring points, species presence and contractor coverage are **not offered** — the region polygon is used only to fit the camera and is never drawn, and removing the sampled points removes the temptation to read a continuous field from them. The remaining opt-in layer is the OWM weather raster overlay (context only, never an alert). Any future layer needs an owner-approved ADR because it re-introduces area geometry the workspace deliberately dropped.
- **Acquisition-window selector** in the map toolbar: `Active now` / `Next 24h` / `Next 72h` / `All` (D-66), anchored to the selected reference time and applied to the alerts and cases shown. Reference time is displayed in UTC and local. There is **no forecast-horizon time selector** in the workspace (`D-78`): the map reads the current server horizon, and the alert-first page does not ask the operator to choose a forecast time. The `/forecast?at=` API is unchanged.
- Alert popup: summary/type, hazard class, derived impact tier, validity, source, freshness and mode; for an internal alert the rule and threshold version it recorded; **candidate species** (region presence ∩ global stockpile `to_acquire_m3 > 0` ∩ susceptible to that hazard class); **the stockpile gap** per species (`to_acquire_m3`) and whether an ongoing case already covers part of it; the linked case, with “Open case” when one exists (D-89).
- “Create case” is available from the top of the workspace and from the alert popup: one or more species lines, each with an optional volume. There is no per-line order reference and no over-order warning (§4.5, D-63). The action requires `CASE_OPEN` (D-65).
- Ongoing cases (`OPEN`, `IN_PROGRESS`, `IN_TRANSPORT`) are drawn and selectable, and their popup links to the full case page. A case marker sits on the case's representative `point` when the payload carries one; when `point` is `NULL` it falls back to the region centroid with an explicit, labelled offset and the popup states `LOCATION UNKNOWN — centroid fallback`, never a guessed coordinate (D-95).
- **Historical layer (D-96):** a separate `FAILED` + `CLOSED` case layer, **off by default**, loaded only when the operator toggles it on. It is visually distinct (hollow marker, muted tone) and textually labelled `Historical — failed / closed` with its own count and state; failure to load reads `FAILED`/`UNKNOWN`, never an empty all-clear, and toggling it never changes the active-case counts. The list alternative follows the same toggle and shows the same historical records.
- No point popup, no point measurements, no monitoring-point markers and no per-point weather chrome. Selecting a hazard zone or case point opens its popup; the case point links to the case page.
- Legend always visible as a **compact strip directly under the canvas**; color + icon + text (not color alone). Each label shows its layer's current state and count, and hovering or keyboard-focusing a label opens a small popup with the full description and the layer's honest state note (`D-78`). Long explanatory prose about zones vs points lives in those popups, not in permanent blocks under the map; attribution stays permanently visible.
- List alternative: sortable table of the same records for accessibility, following the same active/historical toggle and never showing a historical record as active (or the reverse).
- Warning areas: provider geometry if available. A warning that is only a `Point` is drawn as a small, labelled **zone ring** around that point, never as an unbounded area and never as a fabricated polygon. A warning with no usable geometry stays a labelled region-level marker (`AREA UNKNOWN`); co-located `AREA UNKNOWN` warnings are drawn as **one** counted marker per workspace at the documented region fallback anchor (`D-100`), not as an offset ring of overlapping dots. The count is the number of grouped warning records, the list alternative still lists every warning, and no polygon, extent or per-warning coordinate is invented. Internal alert zones are drawn the same way, with the approximation stated in the popup and the legend.
- Map must not imply radar or a continuous field from sampled points. Overlay events are context only and never presented as an impactful alert (D-61).
- Hiding the weather layers changes presentation only: weather ingestion, forecast reads and warning ingestion are unchanged and keep running (D-66).

### 4.4 Alerts

- Default lens: **IMPACTFUL** alerts in `ACTIVE`/`UPDATED` (D-61). Advisory and context alerts are hidden by default but the hidden count is always visible (“N advisory/context alerts hidden”), with a “show all” control that reveals them in place.
- When the lens hides rows, the overlay/global count stays visible, so an empty regional list is never an all-clear. An alert with no class or tier renders `UNKNOWN` and is counted, never dropped.
- Tabs: Internal alerts / Official warnings, with impact tier and hazard class shown for both.
- Columns: hazard class, impact tier (derived at read), type, region, area, valid from/to, status, source, freshness, linked cases.
- Official warnings use a distinct badge and provider label. Official event types map to a hazard class and impact tier through one documented mapping table; an unmapped or unparseable type stays visible as advisory context with an `UNKNOWN` class and is never dropped or guessed upward (D-61).
- Overlay events (e.g. GDACS) are context only: they carry no impact tier that counts as impactful, never trigger correlation and never feed priority (correlation and priority are unchanged, D-61).
- Detail drawer: source record, raw summary, validity, status history, linked cases, and the weather evidence that produced an internal alert.
- No “acknowledge” action that hides a warning without audit.

### 4.5 Opportunities (cases)

List:

- Segmented switch **Ongoing / Success / Failed**, driven by the derived `outcome` (`ONGOING`, `SUCCESS`, `FAILED`, D-64). The UI renders the server value; it never re-derives it from status. The same list serves the region surface and the global Cases tab, where it is read-only and every row links to the region case page that owns the actions.
- Filters: status (`OPEN`, `IN_PROGRESS`, `IN_TRANSPORT`, `FAILED`, `CLOSED`), owner, priority, species line, award, age, mode (region comes from the persistent tab bar).
- Columns: case reference, region, trigger, species lines, stockpile gap, priority + confidence, status, outcome, awarded contractor (`UNKNOWN` when none), owner, updated.
  The **case** column shows the server-assigned `reference` (`AMZ-MAH-0001`, `D-81`) — the display identity — on
  every surface that names a case. The internal `case_key` is never the primary label and is available in the
  case details. The UI never derives a reference itself: an uncurated species or a case with no species line
  renders the server's `UNK` segment verbatim.
  The **global** Cases table reads the thin `OverviewCaseRow`, which carries no `confidence`, no `updated_at` and no
  species names — only `species_ids`. Those columns are therefore omitted on the global surface rather than filled
  with a placeholder; the row links to the region case page, which owns the full record (OD-20).
  The **region** Cases table reads the full `Case`, but the frozen contract publishes neither `created_at` nor
  `updated_at` on it, so the recency column is omitted there too until OD-15 is resolved — a column of `UNKNOWN`
  would look like missing data rather than a contract gap.
- Bulk actions: none that bypass workflow.

Detail layout:

1. Header: title, **case reference** (`AMZ-MAH-0001`) with the `case_key` in the details, status, outcome, owner, region, priority with component breakdown, confidence, `LIVE`/`REPLAY`, the awarded contractor or `UNKNOWN`, and original provider/rule severity alongside any human severity override badge + audit history (`D-39`).
2. Trigger evidence: source alert(s) (with hazard class and impact tier), official context, weather evidence, stockpile gap at creation, rule explanation, source links, and an audited "Override severity/category" action (requires reason; leaves underlying alert immutable, `D-39`).
3. Species lines: the case's `CaseSpeciesLine` rows (`case_species_lines`) — species, optional `expected_volume_m3`, optional `acquired_volume_m3`; one line per species, no order link. Lines are added or edited only while the case is non-terminal, and a line edit carries the case `version` (stale → `409`); a line's acquired volume is the case's stock contribution (D-89), and lines do not change the case-level compliance checklist.
4. Shortlist: eligible contractors, rank rationale, excluded contractors with reasons.
5. Communication timeline: manual contacts and replies (channel, direction, counterparty, time, summary,
   body). **Case notes** (`CaseNote`) sit in their own adjacent **Case notes** panel — append-only
   commentary (author, timestamp, body), never a claim of contractor contact and never compliance
   evidence; add-only (no edit, no delete) and readable after the case is terminal. Both add-entry forms
   state the difference between a contact and a note (D-76, D-77).
6. Evidence: documents with type, checksum, uploader, timestamp, sensitivity.
7. Compliance checklist: items, status, document link, reviewer note, blocking summary — still one checklist per case, independent of how many species lines it holds.
8. Approval history: decisions, reasons, actors, timestamps.
9. AI panel (Phase 2): briefing, advisory analysis (deferred), draft, generation history.

Actions:

- Allowed transitions only: `OPEN → IN_PROGRESS` (assign owner + logged contractor contact), `IN_PROGRESS → IN_TRANSPORT` (confirmation + compliance), `IN_PROGRESS → FAILED` (reason), `IN_TRANSPORT → CLOSED` (acquired volume). `FAILED` and `CLOSED` are terminal; disabled controls explain why (D-91, D-97).
- The `IN_PROGRESS → IN_TRANSPORT` dialog requires `confirmation_reference` and `confirmed_at` plus a reason, and is blocked with a clear list of missing/expired/unknown items until the compliance review passes; the actor must be a Manager who is not the owner (`forbid_owner`, D-98).
- Manual creation accepts optional `species_lines[]`, each with an optional volume; there is no over-order warning (D-63, D-89).
- The Close dialog (`IN_TRANSPORT → CLOSED`) includes per-line acquired volumes, `acquired_volume_m3` and `effort_hours` for Teczka C3 evaluation (`D-40`). When species lines exist, the **sum of their acquired volumes must equal the case total** on close; the mismatch is shown before confirmation and the close is rejected until they agree (D-63).
- Award: setting or clearing `awarded_contractor_id` is an explicit audited field action (not a transition) while the case is non-terminal; a terminal case rejects it with `409`, and `NULL` renders as `UNKNOWN`, never as “not required” (D-64).
- Case history export keeps its existing shape; species lines do not add or reorder export columns (D-63).

### 4.6 Contractors

- Search/filter: coverage in the active region, capability, language, approval status.
- Acquisition history and performance are **derived** from the contractor's awarded, closed cases: acquired volume, case count, success/failure ratio and average lead time, always shown with the case count as the denominator. No case history renders as `UNKNOWN`, never as zero or “n/a”. The figure is context only: it never changes approval status, eligibility, shortlist rank, priority or a compliance decision.
- Detail: coverage, capabilities, qualifications, the derived history above, cooperation history, contact log, linked and awarded cases.
- Fictional-data badge.
- No automatic outreach button; “Prepare draft” is Phase 2 and still requires human copy/send simulation.

### 4.7 Timber catalogue

- Search/filter: presence in the active region, name, family, CITES appendix, conservation status, use.
- Detail: names, description, uses, broad distribution with provenance, regulatory references with source date, last reviewed.
- Clear separation: catalogue presence ≠ supply ≠ legal eligibility.
- Import: upload CSV/JSON, dry-run report, validation errors, commit.

### 4.8 Global stockpile

- One table, global, one row per `(mode, species)` in m³: species, desired, in stock, on the road, potential, to acquire. There is no region column, scope, period or row status: stock is a global plan, never attributed to a region and never split or summed per region (D-89, `03` §BR-12).
- In stock = acquired volume on `CLOSED` cases minus movements (`D-90`); on the road = expected volume on `IN_TRANSPORT` cases; potential = expected volume on `OPEN` + `IN_PROGRESS` cases; to acquire = desired − in stock − on the road. All four are derived at read time and never editable. `potential` is deliberately not subtracted, and a negative to acquire is shown as **Surplus** with its signed figure, never clamped.
- Desired is editable in place by `ADMIN` and `MANAGER` on the global surface; a `SPECIALIST` sees the same rows read-only. Every edit is audited and carries no version token — last write wins by design (ADR-0020). The control is hidden for a specialist, but the server gate is the authorization.
- **Use stock:** a `MANAGER` or `ADMIN` opens the row detail and records a consumption movement (negative quantity, reason) to simulate wood used in production. The dialog shows the resulting in-stock figure before confirmation; a movement that would go below zero is refused `409` with the available volume and the UI does not offer a blind retry. A mistake is corrected by one reversing `CORRECTION` movement with a reason; no movement is edited or deleted (D-90).
- Row detail: movement history (actor, time, quantity, reason, reversal link) for `ADMIN`/`MANAGER`. A specialist sees the row quantities only, never the history.
- Region pages show the full global list with species identity and `desired_m3` only, read-only, and the page states that the plan is global. No stock quantity is attributed to a region.
- The previous Orders screen and its per-region/global split are removed; old order URLs redirect to the stockpile with the mode preserved. There is no create/delete row action and no period, priority, intended-use or status field (D-89).
- Replay: stockpile rows are seeded, movements belong to the scenario and reset with it (ADR-0020); there is no ad-hoc create affordance outside the scenario reset.

### 4.9 Administration

Administration is global. Its Users screen is the same admin surface as the global **Users** tab (one screen, two entry points); everything else here is platform configuration.

- Regions & points: map editor or form-based CRUD; active flag.
- Rules & thresholds: per-region wind/gust/precipitation/weather-code thresholds, version history, test preview.
- Integrations & jobs: provider status, last run, records, errors, manual refresh, schedule.
- Users: the admin surface of the global Users tab (D-65). Create an account with username, display name, roles, region scope and an admin-supplied initial password; edit display name, roles, region scope, permissions and active state; deactivate instead of delete. A new account starts **read-only** (`permissions = []`), and the only grant v0.2 offers is `CASE_OPEN` (open cases); granting it never widens region scope. There is no delete action, every write is audited, and the initial password is never echoed back, logged or audited.
- Audit: filter by actor/type/entity/date; export. This is the admin audit screen (`GET /admin/audit`) and keeps its existing role scope; the global change log is the separate read family behind the Cases and Stockpile footers (`§4.11`, D-94).
- AI settings: enable/disable, model pool ordered by tier, cooldowns, usage, last error, free-tier confirmation.

### 4.10 AI panels (Phase 2)

- **Regional briefing**: generate/refresh, cached badge with date, model, latency, evidence references, uncertainties, recommended actions, disclaimer.
- **Communication draft**: channel, language, tone; editable text; copy; simulate send; no real transport.
- **Generation history**: feature, model, prompt/schema version, status, tokens, latency, human disposition.
- **Unavailable state**: “AI unavailable — free-tier quota exhausted or disabled. Phase 1 remains available.” Never fabricate output.

### 4.11 Comparison mode

- `AI OFF` / `AI ON` toggle for the demo (admin-controlled).
- `LIVE` / `REPLAY` toggle independent of AI.
- Recorded/synthetic AI output is labelled `RECORDED` and never mixed with live generation.
- A comparison banner shows which baseline is active.

### 4.11 Change-log panels

- A **Change log** button sits in the footer of the Cases section and in the footer of the Stockpile section. Each opens one scrollable panel (side sheet) for that section; close returns focus to the button, and the panel is keyboard-operable with no nested scrolling trap.
- One combined log per section: the Cases panel is filtered to case entities (case creation, transitions, field changes, species lines, award, notes, communications, evidence and compliance actions); the Stockpile panel is filtered to stockpile entities (desired edits, movements and reversals). A filter may widen the panel to other audited domain changes, but there is no per-row action anywhere in the panel.
- One row per change: actor, timestamp (UTC + local), action, entity reference and before→after values, rendered from the server payload. The UI never reconstructs history from current state and never merges two events into one row.
- `ADMIN` and `MANAGER` only, global scope. A `SPECIALIST` does not see the button, and a direct fetch is `403` before any row is resolved; hiding the button is convenience, the server is the authorization (D-94).
- Read-only: no edit, delete, retry or "export as truth". Authentication/session events (`auth.*`) are excluded here and stay in Administration → Audit (`§4.9`); audited user-management changes remain in the domain stream (D-94).
- Empty state: "No changes recorded" with mode and scope stated, never an all-clear.

## 5. UI state matrix

| State | Treatment |
|---|---|
| Loading | Skeleton; no stale data masquerading as fresh. |
| Empty | Explain scope and freshness; offer next action. |
| Error | Human-readable message, request ID, retry; core navigation remains. |
| Partial | “Partial coverage” badge; list missing regions/providers. |
| Stale | Age badge; last-good timestamp; warning color. |
| Unknown | Explicit `UNKNOWN`; never blank or zero. |
| Replay | Persistent `REPLAY` badge; synthetic data label. |
| Region switch | Show a loading skeleton; never render the previous region's data under the new tab. Filters are preserved only where still valid. |
| No permitted region | Explicit empty state with reason; no data and no tabs. |
| AI disabled | Panels hidden or disabled with reason; Phase 1 intact. |
| AI exhausted | Clear unavailable state; cached briefing if allowed and labelled. |
| Unauthorized | `403` page; no data leakage; link back. |
| Partial scope (global view) | Persistent “Partial view — n of m regions” label plus the envelope `coverage_note`; totals are labelled as a union, never as global. |
| Advisory hidden | Never silent: “N advisory/context alerts hidden” with a “show all” control, and the overlay/global count stays visible. |
| Read-only user (no `CASE_OPEN`) | Create-case controls are disabled with the reason “No CASE_OPEN permission”; every other permitted read and role-scoped action is unaffected. |

## 6. Accessibility

- Keyboard navigation for all actions and map alternatives, including the destination switcher (arrow keys, Home/End, visible focus).
- Visible focus, semantic headings, labels, ARIA for dialogs and live regions.
- Color contrast AA; status conveyed by text/icon, not color alone.
- Map information duplicated in a table/list.
- Reduced-motion support; no essential animation.
- Screen-reader-friendly error and success announcements.

## 7. Content and attribution

- Weather: “Weather data by Open-Meteo.com (CC BY 4.0)”.
- Map: OpenFreeMap/OpenMapTiles/OpenStreetMap attribution as required.
- OWM overlay: “Weather data © OpenWeather” with link, visible on the map.
- Warnings: provider-specific attribution and coverage note.
- Species: POWO/WCVP and Species+ citations with access date where used.
- AI: model ID, generation time, prompt/schema version, evidence references, advisory disclaimer.
- Explanations vs state (`D-79`): panel and header prose that explains *how* something works is reachable from a `?` popover; text that reports *what is true now* (state, counts, failure, coverage, scope, attribution) is never behind it.

## 8. Key flows

### Flow A — Alert to case

`Ingestion → rule alert with hazard class + impact tier → workspace lens (IMPACTFUL, ACTIVE/UPDATED) → alert popup → candidate species ∩ stockpile to_acquire > 0 → Create case (species lines, optional volumes) → OPEN → owner assigned + contractor contact → IN_PROGRESS → shortlist → manual contact → evidence → compliance PASSED → IN_TRANSPORT (confirmation reference) → CLOSED (acquired volume)`.

### Flow B — Approval block

`IN_PROGRESS → evidence upload → compliance review → missing permit → checklist PENDING with missing items (not a case status) → evidence added → review PASSED → manager confirms IN_TRANSPORT (D-98)`.

### Flow C — AI-assisted outreach

`Case detail → AI ON → draft (MID model) → validate → human edits → copy/simulate send → manual communication logged → generation history records disposition`.

### Flow D — AI failure

`AI request → 429 on primary → cooldown → fallback model → success` or `all exhausted → unavailable state → Phase 1 continues`.

### Flow E — Global review to case

`Global Overview (month/quarter/year) → region activity row → region workspace → alert popup → existing case or “Create case” → case detail`. No step in the global tab itself mutates data.

### Flow F — Read-only user

`Login → /auth/me reports permissions = [] → user reads the global and region surfaces → “Create case” is disabled with the reason “No CASE_OPEN permission” → an admin grants CASE_OPEN from the Users tab → the next request succeeds without re-login`.
