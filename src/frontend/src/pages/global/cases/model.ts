/**
 * Pure helpers for the Global Cases screen (T1-38, specs/08 §4.5, D-64).
 *
 * The outcome switch is a query on the server-derived `outcome_group`. The UI
 * never maps a raw status to a group itself: `ONGOING` / `SUCCESS` / `FAILED`
 * on a row are rendered exactly as the server returned them.
 */

import type {
  CaseOutcome,
  OutcomeGroup,
  OverviewCaseRow,
} from '@/lib/apiGlobal';
import type { BadgeTone } from '@/components/ui/Badge';

export const OUTCOME_OPTIONS: ReadonlyArray<{
  value: OutcomeGroup;
  label: string;
  outcome: CaseOutcome;
}> = [
  { value: 'ongoing', label: 'Ongoing', outcome: 'ONGOING' },
  { value: 'success', label: 'Success', outcome: 'SUCCESS' },
  { value: 'failed', label: 'Failed', outcome: 'FAILED' },
];

export const DEFAULT_OUTCOME_GROUP: OutcomeGroup = 'ongoing';

export function outcomeFromSearch(search: string): OutcomeGroup {
  const raw = new URLSearchParams(search).get('outcome_group')?.toLowerCase();
  return (
    OUTCOME_OPTIONS.find((option) => option.value === raw)?.value ??
    DEFAULT_OUTCOME_GROUP
  );
}

export function outcomeOption(group: OutcomeGroup) {
  return OUTCOME_OPTIONS.find((option) => option.value === group) ?? OUTCOME_OPTIONS[0]!;
}

export function outcomeTone(outcome: CaseOutcome): BadgeTone {
  if (outcome === 'SUCCESS') return 'success';
  if (outcome === 'FAILED') return 'danger';
  return 'info';
}

const formatter = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 });

export function formatPriority(score: number | null | undefined): string {
  if (score === null || score === undefined || !Number.isFinite(score)) {
    return 'UNKNOWN';
  }
  return formatter.format(score);
}

/** A stable short id for a table cell; the full id stays in the title. */
export function shortId(value: string | null | undefined): string {
  if (!value) return 'UNKNOWN';
  return value.length > 12 ? `${value.slice(0, 8)}…` : value;
}

export function speciesSummary(row: OverviewCaseRow): {
  count: number;
  text: string;
  title: string;
} {
  const ids = row.species_ids ?? [];
  if (ids.length === 0) {
    return { count: 0, text: 'No species line', title: 'The case has no species line.' };
  }
  return {
    count: ids.length,
    text: `${ids.length} line${ids.length === 1 ? '' : 's'}: ${ids
      .map((id) => shortId(id))
      .join(', ')}`,
    title: ids.join('\n'),
  };
}

/**
 * The contract row carries `created_at` and `closed_at` only. The column is
 * therefore labelled "Created / closed"; no `updated_at` is invented.
 */
export function recordTimestampKey(row: OverviewCaseRow): 'closed_at' | 'created_at' {
  return row.closed_at ? 'closed_at' : 'created_at';
}

export interface PageWindow {
  page: number;
  pageSize: number;
  total: number;
  first: number;
  last: number;
  hasPrevious: boolean;
  hasNext: boolean;
}

export function pageWindow(
  page: number,
  pageSize: number,
  total: number,
): PageWindow {
  const safePage = Math.max(1, page);
  const safeSize = Math.max(1, pageSize);
  const first = total === 0 ? 0 : (safePage - 1) * safeSize + 1;
  const last = Math.min(total, safePage * safeSize);
  return {
    page: safePage,
    pageSize: safeSize,
    total,
    first,
    last,
    hasPrevious: safePage > 1,
    hasNext: last < total,
  };
}
