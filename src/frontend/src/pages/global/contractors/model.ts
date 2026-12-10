/**
 * Pure helpers for the Global Contractors screen (T1-38, specs/08 §4.6, D-64).
 *
 * Acquisition history is derived only from a contractor's awarded, closed
 * cases. Every figure carries its case count as the denominator; a contractor
 * with no closed awarded case is UNKNOWN, never 0 or "n/a". The figure is
 * context only — it never changes approval, eligibility or shortlist rank.
 */

import type {
  ApprovalStatus,
  OverviewContractorRow,
} from '@/lib/apiGlobal';
import { formatVolume } from '@/pages/global/overview/model';

export const APPROVAL_OPTIONS: ReadonlyArray<{
  value: ApprovalStatus;
  label: string;
}> = [
  { value: 'APPROVED', label: 'Approved' },
  { value: 'PENDING', label: 'Pending' },
  { value: 'SUSPENDED', label: 'Suspended' },
  { value: 'REJECTED', label: 'Rejected' },
];

export function approvalFromSearch(search: string): ApprovalStatus | '' {
  const raw = new URLSearchParams(search).get('approval_status')?.toUpperCase();
  return APPROVAL_OPTIONS.find((option) => option.value === raw)?.value ?? '';
}

export function approvalTone(
  status: ApprovalStatus,
): 'success' | 'warning' | 'danger' | 'neutral' {
  switch (status) {
    case 'APPROVED':
      return 'success';
    case 'PENDING':
      return 'warning';
    case 'REJECTED':
      return 'danger';
    case 'SUSPENDED':
    default:
      return 'neutral';
  }
}

export function coverageText(row: OverviewContractorRow): string {
  const regions = row.coverage_regions ?? [];
  if (regions.length === 0) return 'No coverage region';
  return regions.map((region) => region.code).join(', ');
}

export interface RateDisplay {
  known: boolean;
  text: string;
  /** Closed cases, the explicit denominator. */
  denominator: number;
}

/**
 * Success rate with its denominator. `closed_cases === 0` means no history, not
 * a zero rate; a null rate is likewise UNKNOWN rather than 0%.
 */
export function successRateDisplay(row: OverviewContractorRow): RateDisplay {
  const denominator = row.closed_cases;
  if (denominator <= 0 || row.success_rate === null) {
    return { known: false, text: 'UNKNOWN', denominator };
  }
  return {
    known: true,
    text: `${Math.round(row.success_rate * 100)}% (${row.successful_cases}/${denominator})`,
    denominator,
  };
}

export function acquiredVolumeText(row: OverviewContractorRow): string {
  if (row.closed_cases <= 0 || row.acquired_volume_m3_total === null) {
    return 'UNKNOWN';
  }
  return formatVolume(row.acquired_volume_m3_total);
}

export function historyCountText(row: OverviewContractorRow): string {
  return row.closed_cases === 1 ? '1 closed case' : `${row.closed_cases} closed cases`;
}

export function contractorDetailHref(contractorId: string, mode: string): string {
  const suffix = mode === 'REPLAY' ? '&mode=REPLAY' : '';
  return `/global/contractors?contractor=${encodeURIComponent(contractorId)}${suffix}`;
}
