/**
 * Pure presentation helpers for the Global Overview (T1-37, v0.3).
 *
 * Everything here is derived from the frozen v0.3 envelope
 * (`OverviewResponse`, `OverviewRegionsResponse`) — no period is re-computed
 * from the browser clock, no stock figure is attributed to a region, and an
 * UNKNOWN is never coerced to zero.
 */

import type {
  OrderPeriod,
  OverviewRegionRow,
} from '@/lib/apiGlobal';

/**
 * @deprecated v0.2 period selector vocabulary. The v0.3 overview/regions
 * envelopes are point-in-time; this remains only for the separate Global →
 * Regions screen until its selector is removed.
 */
export const PERIOD_OPTIONS: ReadonlyArray<{ value: OrderPeriod; label: string }> = [
  { value: 'MONTH', label: 'Month' },
  { value: 'QUARTER', label: 'Quarter' },
  { value: 'YEAR', label: 'Year' },
];

/** @deprecated See `PERIOD_OPTIONS`. */
export const DEFAULT_PERIOD: OrderPeriod = 'MONTH';

/** @deprecated See `PERIOD_OPTIONS`. */
export function periodFromSearch(search: string): OrderPeriod {
  const raw = new URLSearchParams(search).get('period')?.toUpperCase();
  return PERIOD_OPTIONS.find((option) => option.value === raw)?.value ?? DEFAULT_PERIOD;
}

/** @deprecated See `PERIOD_OPTIONS`. */
export function periodLabel(period: OrderPeriod): string {
  return PERIOD_OPTIONS.find((option) => option.value === period)?.label ?? period;
}

const volumeFormatter = new Intl.NumberFormat('en-US', {
  maximumFractionDigits: 3,
});

export const UNKNOWN_DASH = '—';

/** A volume is never rendered as `0` when the server did not supply a number. */
export function formatVolume(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return UNKNOWN_DASH;
  }
  return `${volumeFormatter.format(value)} m³`;
}

export interface ScopeCoverage {
  included: number;
  total: number;
  partial: boolean;
  empty: boolean;
  /** Exact label required by specs/08 §3 and D-60. */
  partialLabel: string;
}

export function scopeCoverage(
  scope: { regions_included: string[]; scope_complete: boolean },
  operationalRegionCount: number,
): ScopeCoverage {
  const included = scope.regions_included.length;
  const total = Math.max(operationalRegionCount, 0);
  return {
    included,
    total,
    partial: !scope.scope_complete,
    empty: included === 0,
    partialLabel: `Partial view — ${included} of ${total} regions`,
  };
}

export interface ScopeRegionLabel {
  id: string;
  code: string;
  known: boolean;
}

/**
 * Resolve the envelope's region UUIDs to codes using the caller's `/regions`
 * directory (the envelope deliberately carries ids only). An id outside the
 * directory is an explicit UNKNOWN, never a blank cell.
 */
export function scopeRegionLabels(
  ids: readonly string[],
  directory: ReadonlyArray<{ id: string; code: string }>,
  permittedCodes: ReadonlySet<string>,
): ScopeRegionLabel[] {
  return ids.map((id) => {
    const record = directory.find((region) => region.id === id);
    if (!record || !permittedCodes.has(record.code)) {
      return { id, code: 'UNKNOWN', known: false };
    }
    return { id, code: record.code, known: true };
  });
}

export interface SuccessRateDisplay {
  known: boolean;
  /** Percentage plus the explicit denominator when one exists. */
  text: string;
  denominator: number;
}

export function successRateDisplay(row: OverviewRegionRow): SuccessRateDisplay {
  const denominator = row.successful_cases + row.failed_cases;
  if (row.success_rate === null || denominator === 0) {
    return { known: false, text: 'UNKNOWN', denominator };
  }
  return {
    known: true,
    text: `${Math.round(row.success_rate * 100)}%`,
    denominator,
  };
}

export type RegionSortKey =
  | 'region'
  | 'open_cases'
  | 'closed_cases'
  | 'successful_cases'
  | 'failed_cases'
  | 'success_rate'
  | 'stockpile_species_with_gap'
  // @deprecated v0.2 ledger sort keys, used only by the compatibility rows of
  // the separate Global → Regions screen.
  | 'target'
  | 'received'
  | 'potential'
  | 'open_orders'
  | 'impactful_alerts'
  | 'advisory_alerts'
  | 'last_activity_at';

export interface RegionSort {
  key: RegionSortKey;
  direction: 'asc' | 'desc';
}

export const DEFAULT_REGION_SORT: RegionSort = { key: 'region', direction: 'asc' };

/** Counts, volumes and timestamps first sort high/newest first; region A→Z. */
function sortsHighFirst(key: RegionSortKey): boolean {
  return key !== 'region';
}

/** First click on a new column: counts high-first, text A→Z; second toggles. */
export function nextRegionSort(current: RegionSort, key: RegionSortKey): RegionSort {
  if (current.key === key) {
    return { key, direction: current.direction === 'asc' ? 'desc' : 'asc' };
  }
  return { key, direction: sortsHighFirst(key) ? 'desc' : 'asc' };
}

function numericValue(
  row: OverviewRegionRow,
  key: RegionSortKey,
): number | null {
  switch (key) {
    case 'open_cases':
      return row.open_cases;
    case 'closed_cases':
      return row.closed_cases;
    case 'successful_cases':
      return row.successful_cases;
    case 'failed_cases':
      return row.failed_cases;
    case 'success_rate':
      return row.success_rate;
    case 'stockpile_species_with_gap':
      return row.stockpile_species_with_gap;
    case 'target':
      return row.orders?.target_volume_m3 ?? null;
    case 'received':
      return row.orders?.received_volume_m3 ?? null;
    case 'potential':
      return row.orders?.potential_volume_m3 ?? null;
    case 'open_orders':
      return row.open_orders ?? null;
    case 'impactful_alerts':
      return row.impactful_alerts;
    case 'advisory_alerts':
      return row.advisory_alerts;
    default:
      return null;
  }
}

function compareNullable(a: number | null, b: number | null, factor: number): number {
  if (a === null && b === null) return 0;
  // UNKNOWN always sorts last, whatever the direction: it is not a low value.
  if (a === null) return 1;
  if (b === null) return -1;
  return (a - b) * factor;
}

/** Stable client-side sort of the (≤ five) region rows. Nulls always last. */
export function sortRegionRows(
  rows: readonly OverviewRegionRow[],
  sort: RegionSort,
): OverviewRegionRow[] {
  const factor = sort.direction === 'asc' ? 1 : -1;
  return [...rows].sort((a, b) => {
    if (sort.key === 'region') {
      return a.region_code.localeCompare(b.region_code) * factor;
    }
    if (sort.key === 'last_activity_at') {
      const aTime = a.last_activity_at ? Date.parse(a.last_activity_at) : null;
      const bTime = b.last_activity_at ? Date.parse(b.last_activity_at) : null;
      const aValid = aTime !== null && Number.isFinite(aTime) ? aTime : null;
      const bValid = bTime !== null && Number.isFinite(bTime) ? bTime : null;
      return compareNullable(aValid, bValid, factor);
    }
    return compareNullable(numericValue(a, sort.key), numericValue(b, sort.key), factor);
  });
}
