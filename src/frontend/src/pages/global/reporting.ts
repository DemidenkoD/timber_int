/**
 * Pure helpers for the global reporting screens (T1-38).
 *
 * Kept in a `.ts` module so the component file stays fast-refresh friendly.
 * Every global screen is a read-only projection of `/overview/*`: it renders
 * the server envelope's `scope`, never sums GLOBAL and REGIONAL rows and never
 * turns a missing figure into zero.
 */

import type { SetURLSearchParams } from 'react-router-dom';
import { ApiError } from '@/lib/api';
import type { ReportingScope } from '@/lib/apiGlobal';
import type { DataStatus } from '@/components/states/data-status';

export interface LoadFailure {
  message: string;
  code: string;
  requestId?: string;
  status?: number;
}

export type Loadable<T> =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'loaded'; data: T }
  | { kind: 'error'; failure: LoadFailure };

export function toFailure(error: unknown): LoadFailure {
  if (error instanceof ApiError) {
    return {
      message: error.message,
      code: error.code,
      requestId: error.requestId,
      status: error.status,
    };
  }
  return {
    message: 'The global reporting service could not be reached.',
    code: 'UNKNOWN',
  };
}

export function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

export function headerStatus(state: Loadable<unknown>): DataStatus {
  if (state.kind === 'loading') return 'LOADING';
  if (state.kind === 'error') return 'ERROR';
  if (state.kind === 'loaded') return 'FRESH';
  return 'UNKNOWN';
}

/**
 * Update the URL query without dropping the current section or `mode`.
 * `undefined` and empty values are removed, so the URL never carries
 * `?outcome_group=undefined`.
 */
export function patchSearchParams(
  current: URLSearchParams,
  setSearchParams: SetURLSearchParams,
  patch: Record<string, string | number | undefined>,
): void {
  const next = new URLSearchParams(current);
  for (const [key, value] of Object.entries(patch)) {
    if (value === undefined || value === '') next.delete(key);
    else next.set(key, String(value));
  }
  setSearchParams(next, { replace: true });
}

/** Parse a positive page number from `?page=`; anything else is page 1. */
export function pageFromSearch(search: string, key = 'page'): number {
  const raw = new URLSearchParams(search).get(key);
  const parsed = raw === null ? Number.NaN : Number.parseInt(raw, 10);
  return Number.isFinite(parsed) && parsed >= 1 ? parsed : 1;
}

export function scopeIsEmpty(scope: ReportingScope | null): boolean {
  return scope !== null && scope.regions_included.length === 0;
}

const LIMITED_SCOPE_RE = /limited to (\d+) of (\d+) operational regions/i;

/**
 * The persistent partial-scope label. The denominator comes from the server's
 * fixed `coverage_note` (the real operational region count), never from a
 * hard-coded seed length, so the badge and the note cannot disagree.
 */
export function partialScopeLabel(scope: ReportingScope): string {
  const match = LIMITED_SCOPE_RE.exec(scope.coverage_note);
  if (match) {
    const included = Number.parseInt(match[1] ?? '', 10);
    const total = Number.parseInt(match[2] ?? '', 10);
    if (Number.isFinite(included) && Number.isFinite(total)) {
      return `Partial view — ${included} of ${total} regions`;
    }
  }
  // A permitted-region union that happens to include every operational region
  // has no "n of m" sentence in the note; the included count is then the total.
  const count = scope.regions_included.length;
  return `Partial view — ${count} of ${count} region${count === 1 ? '' : 's'}`;
}

export function scopeLabel(scope: ReportingScope | null): string | null {
  if (!scope) return null;
  if (scope.regions_included.length === 0) return null;
  return scope.scope_complete ? 'Complete scope' : partialScopeLabel(scope);
}
