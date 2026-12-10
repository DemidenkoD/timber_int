/**
 * Fixture helper for `CaseRecord.outcome`.
 *
 * The server derives `outcome` on every read (D-91, contract `CaseOutcome`) and
 * the UI renders it verbatim — it never re-derives it from `status`. Test
 * fixtures still have to be internally consistent, so this mirrors the
 * documented rule exactly once instead of hard-coding `ONGOING` in every
 * factory (which made a CLOSED fixture look open to `countOpenCases`).
 */

import type { CaseOutcome, OpportunityStatus } from '@/lib/api';

/** The five-state lifecycle (D-91). */
export const CASE_STATUSES: ReadonlyArray<OpportunityStatus> = [
  'OPEN',
  'IN_PROGRESS',
  'IN_TRANSPORT',
  'FAILED',
  'CLOSED',
];

/**
 * The contract's derivation, for fixtures only (ADR-0020 §3.4).
 *
 * `ONGOING` = OPEN/IN_PROGRESS/IN_TRANSPORT; `SUCCESS` = CLOSED with acquired
 * volume > 0; `FAILED` = FAILED, or CLOSED with 0/null. A legacy CLOSED row with
 * no acquired volume stays CLOSED and derives FAILED (D-99).
 */
export function outcomeFor(
  status: OpportunityStatus,
  acquiredVolumeM3: number | null = null,
): CaseOutcome {
  if (status === 'FAILED') return 'FAILED';
  if (status !== 'CLOSED') return 'ONGOING';
  return acquiredVolumeM3 !== null && acquiredVolumeM3 > 0 ? 'SUCCESS' : 'FAILED';
}
