/**
 * Case queue filter state and translation into the server query (T1-15c).
 *
 * The draft is what the operator is editing; `applied` is what the last
 * request used. Keeping them separate is what stops an unapplied filter from
 * looking like the data on screen.
 */

import type {
  CaseQueueQuery,
  CaseQueueSort,
  Mode,
  OpportunityStatus,
} from '@/lib/api';
import { dateTimeLocalToIso } from './format';

export interface QueueFilterDraft {
  status: OpportunityStatus | 'ALL';
  ownerId: string;
  priorityMin: string;
  priorityMax: string;
  createdAfter: string;
  createdBefore: string;
  sort: CaseQueueSort;
}

export const EMPTY_QUEUE_FILTERS: QueueFilterDraft = {
  status: 'ALL',
  ownerId: '',
  priorityMin: '',
  priorityMax: '',
  createdAfter: '',
  createdBefore: '',
  sort: 'priority_desc',
};

export const CASE_STATUS_OPTIONS: ReadonlyArray<{
  value: OpportunityStatus;
  label: string;
}> = [
  { value: 'OPEN', label: 'Open' },
  { value: 'IN_PROGRESS', label: 'In progress' },
  { value: 'IN_TRANSPORT', label: 'In transport' },
  { value: 'FAILED', label: 'Failed (terminal)' },
  { value: 'CLOSED', label: 'Closed (terminal)' },
];

export const QUEUE_SORT_OPTIONS: ReadonlyArray<{
  value: CaseQueueSort;
  label: string;
}> = [
  { value: 'priority_desc', label: 'Priority (high first), then age' },
  { value: 'created_desc', label: 'Newest created first' },
  { value: 'age_desc', label: 'Oldest created first' },
];

function parsedNumber(value: string): number | undefined {
  const trimmed = value.trim();
  if (!trimmed) return undefined;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : undefined;
}

/** Translate the applied draft into explicit API parameters. */
export function queueQueryFromDraft(
  draft: QueueFilterDraft,
  mode: Mode,
): CaseQueueQuery {
  const priorityMin = parsedNumber(draft.priorityMin);
  const priorityMax = parsedNumber(draft.priorityMax);
  const createdAfter = dateTimeLocalToIso(draft.createdAfter);
  const createdBefore = dateTimeLocalToIso(draft.createdBefore);
  return {
    mode,
    sort: draft.sort,
    ...(draft.status !== 'ALL' ? { status: draft.status } : {}),
    ...(draft.ownerId.trim() ? { owner_id: draft.ownerId.trim() } : {}),
    ...(priorityMin !== undefined ? { priority_min: priorityMin } : {}),
    ...(priorityMax !== undefined ? { priority_max: priorityMax } : {}),
    ...(createdAfter ? { created_after: createdAfter } : {}),
    ...(createdBefore ? { created_before: createdBefore } : {}),
  };
}

/** True when any criterion that can exclude rows is set (sort does not). */
export function hasFilterCriteria(draft: QueueFilterDraft): boolean {
  return (
    draft.status !== 'ALL' ||
    draft.ownerId.trim().length > 0 ||
    draft.priorityMin.trim().length > 0 ||
    draft.priorityMax.trim().length > 0 ||
    draft.createdAfter.trim().length > 0 ||
    draft.createdBefore.trim().length > 0
  );
}

export function draftsEqual(a: QueueFilterDraft, b: QueueFilterDraft): boolean {
  return (
    a.status === b.status &&
    a.ownerId === b.ownerId &&
    a.priorityMin === b.priorityMin &&
    a.priorityMax === b.priorityMax &&
    a.createdAfter === b.createdAfter &&
    a.createdBefore === b.createdBefore &&
    a.sort === b.sort
  );
}

export function sortLabel(sort: CaseQueueSort): string {
  return QUEUE_SORT_OPTIONS.find((option) => option.value === sort)?.label ?? sort;
}

/** Short, explicit description of the filter set used by the shown rows. */
export function describeAppliedFilters(draft: QueueFilterDraft): string[] {
  const priority: string[] = [];
  if (draft.priorityMin.trim()) priority.push(`≥ ${draft.priorityMin.trim()}`);
  if (draft.priorityMax.trim()) priority.push(`≤ ${draft.priorityMax.trim()}`);
  return [
    draft.status === 'ALL' ? 'Status: all' : `Status: ${draft.status}`,
    draft.ownerId.trim() ? `Owner: ${draft.ownerId.trim()}` : 'Owner: any',
    priority.length > 0 ? `Priority: ${priority.join(' and ')}` : 'Priority: any',
    draft.createdAfter.trim()
      ? `Created after: ${draft.createdAfter.trim()} (local)`
      : 'Created after: any',
    draft.createdBefore.trim()
      ? `Created before: ${draft.createdBefore.trim()} (local)`
      : 'Created before: any',
    `Order: ${sortLabel(draft.sort)}`,
  ];
}
