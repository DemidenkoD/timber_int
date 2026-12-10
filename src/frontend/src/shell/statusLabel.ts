import type { BadgeTone } from '@/components/ui/Badge';

/**
 * The one frontend vocabulary for the five-state case lifecycle (D-91).
 *
 * `FAILED` and `CLOSED` are terminal; `IN_TRANSPORT` means the acquisition is
 * confirmed and awaiting the recorded close. "Returned for evidence" is a
 * checklist state, never a case status.
 */
export const CASE_STATUS_VALUES = [
  'OPEN',
  'IN_PROGRESS',
  'IN_TRANSPORT',
  'FAILED',
  'CLOSED',
] as const;

export type CaseStatusValue = (typeof CASE_STATUS_VALUES)[number];

const STATUS_LABELS: Record<CaseStatusValue, string> = {
  OPEN: 'Open',
  IN_PROGRESS: 'In progress',
  IN_TRANSPORT: 'In transport',
  FAILED: 'Failed',
  CLOSED: 'Closed',
};

/** Status is always shown as text as well as a tone, never colour-only. */
const STATUS_TONES: Record<CaseStatusValue, BadgeTone> = {
  OPEN: 'neutral',
  IN_PROGRESS: 'info',
  IN_TRANSPORT: 'warning',
  FAILED: 'danger',
  CLOSED: 'success',
};

/** Human label for an OpportunityStatus, with a safe fallback for new values. */
export function statusLabel(status: string): string {
  return (
    STATUS_LABELS[status as CaseStatusValue] ??
    status
      .toLowerCase()
      .split('_')
      .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
      .join(' ')
  );
}

export function statusTone(status: string): BadgeTone {
  return STATUS_TONES[status as CaseStatusValue] ?? 'neutral';
}

export const CASE_OUTCOME_VALUES = ['ONGOING', 'SUCCESS', 'FAILED'] as const;

export type CaseOutcomeValue = (typeof CASE_OUTCOME_VALUES)[number];

const OUTCOME_LABELS: Record<CaseOutcomeValue, string> = {
  ONGOING: 'Ongoing',
  SUCCESS: 'Success',
  FAILED: 'Failed',
};

const OUTCOME_TONES: Record<CaseOutcomeValue, BadgeTone> = {
  ONGOING: 'info',
  SUCCESS: 'success',
  FAILED: 'danger',
};

export function outcomeLabel(outcome: string): string {
  return (
    OUTCOME_LABELS[outcome as CaseOutcomeValue] ??
    statusLabel(outcome)
  );
}

export function outcomeTone(outcome: string): BadgeTone {
  return OUTCOME_TONES[outcome as CaseOutcomeValue] ?? 'neutral';
}
