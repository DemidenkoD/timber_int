/**
 * Typed client for the read-only global reporting family (`/overview/*`, T1-33).
 *
 * Frozen v0.3 contract (`docs/contracts/openapi.yaml`):
 *   GET /overview/overview   — KPIs + the global stockpile block
 *   GET /overview/regions    — per-region activity (as_of, never a period)
 *   GET /overview/cases      — thin rows grouped by derived outcome
 *   GET /overview/contractors[/{id}] — derived acquisition history
 *
 * The stockpile block is global and point-in-time: it is never attributed to a
 * region, and the region rows carry only a count of species whose global
 * `to_acquire_m3` is greater than zero. The v0.2 order ledger and its
 * period/scope totals are gone (D-93).
 *
 * `src/lib/api.ts` is shared and read-only, and its `request` helper is not
 * exported. This module therefore reuses the v0.2 `lib/jsonRequest.ts` helper
 * (which itself reuses only the exported base URL, access-token accessor and
 * error type from `lib/api.ts`). No second session store is created, and the
 * browser never contacts a provider: every call is same-origin, credentialed
 * and GET-only.
 */

import type { Mode, OpportunityStatus } from '@/lib/api';
import type { StockTotals } from '@/lib/apiStockpile';
import { requestJson } from '@/lib/jsonRequest';

export type { Mode, OpportunityStatus, StockTotals };

// ---------------------------------------------------------------------------
// Contract vocabulary
// ---------------------------------------------------------------------------

/**
 * Month/quarter/year selector value. v0.3 `/overview/*` is no longer
 * period-scoped (the stock block is point-in-time); the alias survives only for
 * the separate Global → Regions page that still passes its selector until that
 * screen is migrated. New code must not introduce a period filter.
 */
export type OrderPeriod = 'MONTH' | 'QUARTER' | 'YEAR';

/** Legacy v0.2 ledger progress state, retained only by that compatibility path. */
export type OrderProgressState = 'KNOWN' | 'UNKNOWN';

export type ApprovalStatus = 'APPROVED' | 'PENDING' | 'SUSPENDED' | 'REJECTED';

/** Derived read-model group (D-64/D-91); never a status value. */
export type CaseOutcome = 'ONGOING' | 'SUCCESS' | 'FAILED';

/** Query spelling of the derived outcome group (D-64). */
export type OutcomeGroup = 'ongoing' | 'success' | 'failed';

export interface ReportingScope {
  /** Region UUIDs, ordered by region code. Codes come from `GET /regions`. */
  regions_included: string[];
  /** D-60: true only for ADMIN/MANAGER with all regions; false for a union. */
  scope_complete: boolean;
  /** Fixed server text (C-01). Rendered verbatim, never rewritten. */
  coverage_note: string;
}

// ---------------------------------------------------------------------------
// Overview envelope (v0.3)
// ---------------------------------------------------------------------------

export interface OverviewKpis {
  regions_included: number;
  open_cases: number;
  awaiting_approval: number;
  closed_cases: number;
  successful_cases: number;
  failed_cases: number;
  impactful_alerts: number;
  advisory_alerts: number;
  context_events: number;
  /** Count of global stockpile rows whose `to_acquire_m3 > 0`, never a quantity. */
  stock_species_with_gap: number;
}

export interface OverviewResponse {
  generated_at: string;
  mode: Mode;
  scope: ReportingScope;
  kpis: OverviewKpis;
  /** Global, point-in-time stock roll-up. Never attributed to a region. */
  stock: StockTotals;
}

export interface OverviewRegionRow {
  region_id: string;
  region_code: string;
  region_name: string;
  open_cases: number;
  closed_cases: number;
  successful_cases: number;
  failed_cases: number;
  /** Null when the region has no closed case; never 0% or 100%. */
  success_rate: number | null;
  impactful_alerts: number;
  advisory_alerts: number;
  /**
   * Species present in this region whose GLOBAL stockpile gap is positive.
   * A count of species with a positive global stock gap, never a regional
   * stock quantity (D-89).
   */
  stockpile_species_with_gap: number;
  last_activity_at: string | null;
  /**
   * @deprecated v0.2 regional ledger fields. A v0.3 server never sends them;
   * they are kept optional so the separate Global → Regions page keeps
   * compiling until it is migrated off the retired selector.
   */
  open_orders?: number;
  /** @deprecated See `open_orders`. */
  orders?: VolumeTotals;
}

export interface OverviewRegionsResponse {
  generated_at: string;
  mode: Mode;
  scope: ReportingScope;
  as_of: string;
  count: number;
  items: OverviewRegionRow[];
  /** @deprecated v0.2 period echo; a v0.3 server never sends it. */
  period?: OrderPeriod;
  /** @deprecated See `period`. */
  period_start?: string;
  /** @deprecated See `period`. */
  period_end?: string;
}

/** @deprecated v0.2 ledger totals, kept only by the legacy row compatibility. */
export interface VolumeTotals {
  order_count: number;
  m3_order_count: number;
  excluded_non_m3_orders: number;
  target_volume_m3: number | null;
  received_volume_m3: number | null;
  potential_volume_m3: number | null;
  remaining_volume_m3: number | null;
  progress_state: OrderProgressState;
}

// ---------------------------------------------------------------------------
// Global cases / contractors
// ---------------------------------------------------------------------------

export interface SpeciesRef {
  id: string;
  scientific_name: string;
  common_names: string[];
  cites_appendix: string | null;
}

export interface ContractorRef {
  id: string;
  name: string;
}

export interface OverviewCaseRow {
  case_id: string;
  case_key: string;
  /** D-81 short display reference. */
  reference: string;
  title: string;
  region_id: string;
  region_code: string;
  status: OpportunityStatus;
  outcome: CaseOutcome;
  priority_score: number;
  owner_id: string | null;
  created_at: string;
  closed_at: string | null;
  acquired_volume_m3: number | null;
  awarded_contractor: ContractorRef | null;
  species_ids: string[];
}

export interface OverviewCasesResponse {
  generated_at: string;
  mode: Mode;
  scope: ReportingScope;
  outcome_group: OutcomeGroup;
  count: number;
  total: number;
  page: number;
  page_size: number;
  items: OverviewCaseRow[];
}

export interface RegionRefOut {
  id: string;
  code: string;
  name: string;
}

export interface OverviewContractorRow {
  contractor_id: string;
  name: string;
  approval_status: ApprovalStatus;
  coverage_regions: RegionRefOut[];
  closed_cases: number;
  successful_cases: number;
  failed_cases: number;
  success_rate: number | null;
  acquired_volume_m3_total: number | null;
  last_acquisition_at: string | null;
}

export interface OverviewContractorsResponse {
  generated_at: string;
  mode: Mode;
  scope: ReportingScope;
  count: number;
  total: number;
  page: number;
  page_size: number;
  items: OverviewContractorRow[];
}

export interface OverviewContractorRegionRow {
  region_id: string;
  region_code: string;
  closed_cases: number;
  successful_cases: number;
  acquired_volume_m3_total: number | null;
  last_acquisition_at: string | null;
}

export interface OverviewContractorDetailResponse {
  generated_at: string;
  mode: Mode;
  scope: ReportingScope;
  contractor: OverviewContractorRow;
  regions: OverviewContractorRegionRow[];
  recent_cases: OverviewCaseRow[];
  count: number;
  page: number;
  page_size: number;
}

// ---------------------------------------------------------------------------
// Requests
// ---------------------------------------------------------------------------

export interface OverviewCasesQuery {
  mode: Mode;
  /** Server-derived group; the UI never maps a raw status to this itself. */
  outcomeGroup: OutcomeGroup;
  regionId?: string;
  speciesId?: string;
  page?: number;
  pageSize?: number;
}

export interface OverviewContractorsQuery {
  mode: Mode;
  regionId?: string;
  approvalStatus?: ApprovalStatus;
  q?: string;
  /** Generic reporting window (v0.3: no order-period concept). */
  since?: string;
  until?: string;
  page?: number;
  pageSize?: number;
}

export interface OverviewContractorDetailQuery {
  mode: Mode;
  contractorId: string;
  since?: string;
  until?: string;
  regionId?: string;
  page?: number;
  pageSize?: number;
}

function reportParams(
  entries: ReadonlyArray<[string, string | number | undefined]>,
): string {
  const params = new URLSearchParams();
  for (const [key, value] of entries) {
    if (value === undefined || value === '') continue;
    params.set(key, String(value));
  }
  const query = params.toString();
  return query ? `?${query}` : '';
}

/** `GET /overview/cases` — one derived outcome group, paged. */
export function overviewCasesPath(query: OverviewCasesQuery): string {
  return `/overview/cases${reportParams([
    ['outcome_group', query.outcomeGroup],
    ['region_id', query.regionId],
    ['species_id', query.speciesId],
    ['page', query.page],
    ['page_size', query.pageSize],
    ['mode', query.mode],
  ])}`;
}

/** `GET /overview/contractors` — derived-only performance rows. */
export function contractorsOverviewPath(query: OverviewContractorsQuery): string {
  return `/overview/contractors${reportParams([
    ['region_id', query.regionId],
    ['approval_status', query.approvalStatus],
    ['q', query.q],
    ['since', query.since],
    ['until', query.until],
    ['page', query.page],
    ['page_size', query.pageSize],
    ['mode', query.mode],
  ])}`;
}

/** `GET /overview/contractors/{contractor_id}` — one contractor's history. */
export function contractorDetailPath(query: OverviewContractorDetailQuery): string {
  return `/overview/contractors/${encodeURIComponent(query.contractorId)}${reportParams([
    ['since', query.since],
    ['until', query.until],
    ['region_id', query.regionId],
    ['page', query.page],
    ['page_size', query.pageSize],
    ['mode', query.mode],
  ])}`;
}

const REPORT_FALLBACK = 'The global reporting service could not be reached.';

export function fetchGlobalCases(
  query: OverviewCasesQuery,
  signal?: AbortSignal,
): Promise<OverviewCasesResponse> {
  return requestJson<OverviewCasesResponse>(overviewCasesPath(query), {
    signal,
    fallbackMessage: REPORT_FALLBACK,
  });
}

export function fetchGlobalContractors(
  query: OverviewContractorsQuery,
  signal?: AbortSignal,
): Promise<OverviewContractorsResponse> {
  return requestJson<OverviewContractorsResponse>(contractorsOverviewPath(query), {
    signal,
    fallbackMessage: REPORT_FALLBACK,
  });
}

export function fetchGlobalContractorDetail(
  query: OverviewContractorDetailQuery,
  signal?: AbortSignal,
): Promise<OverviewContractorDetailResponse> {
  return requestJson<OverviewContractorDetailResponse>(contractorDetailPath(query), {
    signal,
    fallbackMessage: REPORT_FALLBACK,
  });
}

/** `GET /overview/overview` — KPIs plus the global, point-in-time stock block. */
export function overviewPath(mode: Mode): string {
  return `/overview/overview?mode=${mode}`;
}

export interface OverviewRegionsQuery {
  mode: Mode;
  /**
   * @deprecated v0.2 period selector. The v0.3 endpoint takes `as_of` only; the
   * argument is accepted (and sent only when supplied) so the separate
   * Global → Regions page keeps working until its selector is removed.
   */
  period?: OrderPeriod;
  /** @deprecated See `period`. */
  periodStart?: string;
  /** Reference instant instead of a period (`as_of`). */
  asOf?: string;
  regionId?: string;
}

/** `GET /overview/regions` — one point-in-time row per included region. */
export function regionsOverviewPath(query: OverviewRegionsQuery): string {
  const params = new URLSearchParams();
  if (query.period) params.set('period', query.period);
  if (query.periodStart) {
    params.set('period_start', query.periodStart);
  }
  if (query.asOf) params.set('as_of', query.asOf);
  if (query.regionId) params.set('region_id', query.regionId);
  params.set('mode', query.mode);
  return `/overview/regions?${params.toString()}`;
}

export function fetchGlobalOverview(
  mode: Mode,
  signal?: AbortSignal,
): Promise<OverviewResponse> {
  return requestJson<OverviewResponse>(overviewPath(mode), {
    signal,
    fallbackMessage: 'The global reporting service could not be reached.',
  });
}

export function fetchGlobalRegionsOverview(
  query: OverviewRegionsQuery,
  signal?: AbortSignal,
): Promise<OverviewRegionsResponse> {
  return requestJson<OverviewRegionsResponse>(regionsOverviewPath(query), {
    signal,
    fallbackMessage: 'The global reporting service could not be reached.',
  });
}
