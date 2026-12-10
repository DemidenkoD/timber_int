/**
 * Presentation helpers for the global and region stockpile screens (D-89/D-90).
 *
 * The server owns every derived figure. This module only formats the numbers it
 * receives, classifies a negative `to_acquire_m3` as a surplus, and validates
 * the two editable inputs at the contract's 0.001 m³ precision. A missing value
 * renders `UNKNOWN`, never `0`.
 */

import { ApiError } from '@/lib/api';
import { formatVolume } from '@/pages/global/overview/model';
import type { StockpileRow, StockTotals } from '@/lib/apiStockpile';

export interface StockFailure {
  message: string;
  status?: number;
  code?: string;
  requestId?: string;
}

export function toStockFailure(error: unknown): StockFailure {
  if (error instanceof ApiError) {
    return {
      message: error.message,
      status: error.status,
      code: error.code,
      requestId: error.requestId,
    };
  }
  if (error instanceof Error) return { message: error.message };
  return { message: 'The stockpile service could not be reached.' };
}

export function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

export const MAX_DECIMAL_PLACES = 3;
export const MIN_REASON_LENGTH = 3;
export const MAX_REASON_LENGTH = 500;

/**
 * Format one m³ value. Valid numbers go through the existing global m³
 * formatter; an absent/non-finite value is `UNKNOWN` and is never coerced to
 * zero.
 */
export function formatM3(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return 'UNKNOWN';
  }
  // `formatVolume` already appends ` m³` and uses the shared en-US Intl locale.
  return formatVolume(value);
}

/**
 * A negative `to_acquire_m3` is a surplus. It is shown with its absolute
 * magnitude after the word Surplus, never clamped and never folded into stock.
 */
export function formatToAcquire(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return 'UNKNOWN';
  }
  if (value < 0) return `Surplus ${formatM3(Math.abs(value))}`;
  return formatM3(value);
}

export function toAcquireTitle(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return 'to acquire is UNKNOWN; it is not zero.';
  }
  if (value < 0) {
    return `to_acquire_m3 = ${formatM3(value)}: a surplus shown as computed and never clamped.`;
  }
  return 'to_acquire_m3 = desired − in stock − on the road. Potential is deliberately not subtracted.';
}

/** Round presentation arithmetic to the contract's millesimal precision. */
export function roundM3(value: number): number {
  return Math.round(value * 1000) / 1000;
}

export interface ParsedDecimal {
  ok: true;
  value: number;
}

export interface DecimalProblem {
  ok: false;
  message: string;
}

function decimalProblem(message: string): DecimalProblem {
  return { ok: false, message };
}

/** Parse a non-negative decimal with at most three fraction digits. */
export function parseDesiredM3(raw: string): ParsedDecimal | DecimalProblem {
  const trimmed = raw.trim();
  if (trimmed.length === 0) {
    return decimalProblem('Enter a desired volume in m³.');
  }
  if (trimmed.startsWith('-')) {
    return decimalProblem('Desired volume cannot be negative.');
  }
  if (/^\d+\.\d{4,}$/.test(trimmed)) {
    return decimalProblem('Use at most 3 decimal places (0.001 m³ precision).');
  }
  if (!/^(?:\d+(?:\.\d{0,3})?|\.\d{1,3})$/.test(trimmed)) {
    return decimalProblem('Enter a number of cubic metres, for example 12.5.');
  }
  const value = Number(trimmed);
  if (!Number.isFinite(value) || value < 0) {
    return decimalProblem('Desired volume must be 0 or more.');
  }
  return { ok: true, value: roundM3(value) };
}

/** Parse a strictly positive decimal with at most three fraction digits. */
export function parsePositiveM3(raw: string): ParsedDecimal | DecimalProblem {
  const parsed = parseDesiredM3(raw);
  if (!parsed.ok) return parsed;
  if (parsed.value <= 0) {
    return decimalProblem('Enter a quantity greater than 0 m³.');
  }
  return parsed;
}

export function reasonProblem(raw: string): string | null {
  const length = raw.trim().length;
  if (length < MIN_REASON_LENGTH) {
    return `Enter a reason of at least ${MIN_REASON_LENGTH} characters.`;
  }
  if (length > MAX_REASON_LENGTH) {
    return `Keep the reason to ${MAX_REASON_LENGTH} characters or fewer.`;
  }
  return null;
}

export function noteProblem(raw: string): string | null {
  if (raw.trim().length > MAX_REASON_LENGTH) {
    return `Keep the note to ${MAX_REASON_LENGTH} characters or fewer.`;
  }
  return null;
}

/** True when neither unattributed disclosure figure is non-zero. */
export function hasUnattributedDisclosure(totals: StockTotals): boolean {
  return (
    totals.unattributed_closed_cases > 0 ||
    totals.unattributed_acquired_m3 > 0
  );
}

export function speciesLabel(row: Pick<StockpileRow, 'species'>): string {
  return row.species.common_name
    ? `${row.species.scientific_name} (${row.species.common_name})`
    : row.species.scientific_name;
}
