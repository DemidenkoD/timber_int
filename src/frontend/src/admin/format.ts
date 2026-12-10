/**
 * Formatting helpers for the admin read surfaces (T1-17b).
 *
 * Everything here is pure and deterministic: timestamps are rendered in UTC
 * with an explicit `UTC` suffix so a value can never be mistaken for local
 * time, and unknown values stay `—` instead of becoming `0`.
 */

import { ApiError } from '@/lib/api';

/** Pretty-print an audit payload as JSON text (never HTML). */
export function serializeJson(value: unknown): string {
  if (value === undefined) return 'null';
  try {
    const serialized = JSON.stringify(value, null, 2);
    return serialized === undefined ? String(value) : serialized;
  } catch {
    return String(value);
  }
}

/** `2026-12-06 20:26:00 UTC`, or `—` when the value is missing/invalid. */
export function formatUtcInstant(value: string | null | undefined): string {
  if (!value) return '—';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return '—';
  const iso = parsed.toISOString();
  return `${iso.slice(0, 10)} ${iso.slice(11, 19)} UTC`;
}

/** A plain table cell: trim strings, keep explicit zeros, null becomes `—`. */
export function formatCell(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'number') {
    return Number.isFinite(value) ? String(value) : '—';
  }
  const text = value.trim();
  return text.length > 0 ? text : '—';
}

/** A numeric measurement with fixed precision; nulls stay `—` (never 0). */
export function formatQuantity(
  value: number | null | undefined,
  maximumFractionDigits = 3,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return '—';
  }
  return new Intl.NumberFormat('en-US', {
    maximumFractionDigits,
    minimumFractionDigits: 0,
  }).format(value);
}

/** Join a list cell (`weather_codes`, `all_of_rule_ids`); empty becomes `—`. */
export function formatList(values: ReadonlyArray<string | number> | null | undefined): string {
  if (!values || values.length === 0) return '—';
  return values.join(', ');
}

/**
 * `datetime-local` value → ISO UTC instant. The browser interprets the input
 * in local time, and `toISOString` normalises it to UTC for the API.
 */
export function dateTimeLocalToIso(value: string): string | undefined {
  if (!value) return undefined;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return undefined;
  return parsed.toISOString();
}

/**
 * `date` value → ISO UTC instant at 00:00:00Z. The export `from` bound is
 * inclusive and `to` is exclusive, so a `to` date excludes that calendar day.
 */
export function dateInputToIso(value: string): string | undefined {
  if (!value) return undefined;
  const parsed = new Date(`${value}T00:00:00.000Z`);
  if (Number.isNaN(parsed.getTime())) return undefined;
  return parsed.toISOString();
}

/** `cases-<from>-<to>.csv`, or `cases-export.csv` when no dates are set. */
export function csvExportFilename(from: string, to: string): string {
  const parts = [from, to].filter((part) => part.length > 0);
  return parts.length > 0 ? `cases-${parts.join('-')}.csv` : 'cases-export.csv';
}

/** Shared control styling so every admin form control matches the shell. */
export const ADMIN_INPUT_CLASS =
  'mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 shadow-sm focus-visible:border-brand-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600';
export const ADMIN_LABEL_CLASS = 'text-xs font-medium text-slate-700';

export interface ErrorDescription {
  message: string;
  requestId?: string;
  status?: number;
}

/** Normalise an API failure for the state components without leaking a stack. */
export function describeError(error: unknown): ErrorDescription {
  if (error instanceof ApiError) {
    return {
      message: error.message,
      requestId: error.requestId,
      status: error.status,
    };
  }
  if (error instanceof Error && error.message) {
    return { message: error.message };
  }
  return { message: 'The request could not be completed.' };
}
