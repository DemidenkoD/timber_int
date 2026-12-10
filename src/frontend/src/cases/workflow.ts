/**
 * The five-state transition matrix, mirrored only as a UI convenience
 * (specs/03 §6, ADR-0020 §3.1).
 *
 * The server is the authority: it re-checks the current status, role,
 * segregation of duties, version token and guard evidence and rejects a stale
 * or illegal move with `409` / `403` / `422`. This table decides which options
 * to show and which explanatory fields to render; it never approves anything.
 *
 * Edges:
 *   OPEN         -> IN_PROGRESS   (owner + logged contractor contact)
 *   IN_PROGRESS  -> IN_TRANSPORT  (manager, reason, D-98 confirmation, C-05)
 *   IN_PROGRESS  -> FAILED        (specialist/manager, reason)
 *   IN_TRANSPORT -> CLOSED        (manager, reason, volume + effort)
 * FAILED and CLOSED are terminal.
 */

import type { OpportunityStatus, User } from '@/lib/api';

export const TERMINAL_STATUSES: ReadonlySet<string> = new Set([
  'FAILED',
  'CLOSED',
]);

export const ONGOING_STATUSES: ReadonlySet<string> = new Set([
  'OPEN',
  'IN_PROGRESS',
  'IN_TRANSPORT',
]);

/** Compliance evidence submission is open only here (ADR-0020 §3.2). */
export const EVIDENCE_OPEN_STATUSES: ReadonlySet<string> = new Set([
  'OPEN',
  'IN_PROGRESS',
]);

export type TransitionRole = 'SPECIALIST_MANAGER' | 'MANAGER';
export type CloseInputMode = 'REQUIRED_BOTH';

export interface TransitionSpec {
  to: OpportunityStatus;
  label: string;
  role: TransitionRole;
  /** A non-blank reason is required by the matrix row. */
  reasonRequired?: boolean;
  /** `OPEN -> IN_PROGRESS` accepts an optional assignment target. */
  assignment?: boolean;
  /** `IN_PROGRESS -> IN_TRANSPORT` requires the D-98 confirmation fields. */
  confirmation?: boolean;
  /** `IN_TRANSPORT -> CLOSED` metric requirements (volume > 0 + effort). */
  close?: CloseInputMode;
  /** The actor must not be the case owner (transport confirmation only). */
  forbidOwner?: boolean;
  /** Server-side guard shown as a hint; never evaluated in the browser. */
  guard?: string;
}

const TRANSITIONS: Partial<
  Record<OpportunityStatus, readonly TransitionSpec[]>
> = {
  OPEN: [
    {
      to: 'IN_PROGRESS',
      label: 'Assign owner and start work',
      role: 'SPECIALIST_MANAGER',
      assignment: true,
      guard:
        'Server guard: at least one logged communication with a contractor, an owner with region access and the current version.',
    },
  ],
  IN_PROGRESS: [
    {
      to: 'IN_TRANSPORT',
      label: 'Confirm and send to transport',
      role: 'MANAGER',
      reasonRequired: true,
      confirmation: true,
      forbidOwner: true,
      guard:
        'Server guard: the latest checklist v1 review must be PASSED (missing, expired or UNKNOWN core evidence is 409 COMPLIANCE_INCOMPLETE). The acting manager must not be the case owner.',
    },
    {
      to: 'FAILED',
      label: 'Mark failed (terminal)',
      role: 'SPECIALIST_MANAGER',
      reasonRequired: true,
      guard:
        'FAILED is terminal and carries no acquired volume or effort. The reason is recorded in the audit row.',
    },
  ],
  IN_TRANSPORT: [
    {
      to: 'CLOSED',
      label: 'Close with acquired volume',
      role: 'MANAGER',
      reasonRequired: true,
      close: 'REQUIRED_BOTH',
      guard:
        'Server guard: acquired volume > 0 and effort hours are required; when species lines exist, their acquired volumes must sum to the case total. CLOSED is terminal.',
    },
  ],
};

export function transitionsFor(status: OpportunityStatus | string): TransitionSpec[] {
  return [...(TRANSITIONS[status as OpportunityStatus] ?? [])];
}

export function normalizedRoles(user: User | null): Set<string> {
  return new Set(
    (user?.roles ?? []).map((role) => role.trim().toLowerCase()).filter(Boolean),
  );
}

export function hasSpecialistOrManager(user: User | null): boolean {
  const roles = normalizedRoles(user);
  return roles.has('specialist') || roles.has('manager');
}

export function hasManager(user: User | null): boolean {
  return normalizedRoles(user).has('manager');
}

/** Evidence writes allow ADMIN too; the server still enforces region scope. */
export function hasEvidenceRole(user: User | null): boolean {
  const roles = normalizedRoles(user);
  return roles.has('admin') || roles.has('specialist') || roles.has('manager');
}

/**
 * Role convenience only. ADMIN alone holds no operational edge (D-24); a
 * multi-role account that also holds SPECIALIST or MANAGER may act.
 */
export function canRunTransition(user: User | null, spec: TransitionSpec): boolean {
  if (spec.role === 'MANAGER') return hasManager(user);
  return hasSpecialistOrManager(user);
}

/** Why a matrix row is unavailable to this account (convenience copy only). */
export function roleExplanation(spec: TransitionSpec): string {
  if (spec.role === 'MANAGER') {
    return 'Only a MANAGER may perform this transition. ADMIN alone does not imply MANAGER; the server enforces the check, and the transport confirmation also refuses the case owner.';
  }
  return 'Only a SPECIALIST or MANAGER may perform this transition. ADMIN alone does not imply either role; the server enforces the check.';
}
