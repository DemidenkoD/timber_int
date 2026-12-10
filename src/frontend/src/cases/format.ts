/**
 * Pure formatting and failure helpers for the case workflow UI (T1-15c).
 *
 * Timestamps are rendered in explicit UTC so a value can never be mistaken for
 * local time. Missing values stay explicit (`—`, `UNKNOWN`) and are never
 * coerced to zero or an empty string.
 */

import { ApiError } from '@/lib/api';

export const CASE_INPUT_CLASS =
  'mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 shadow-sm focus-visible:border-brand-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 disabled:bg-slate-100 disabled:text-slate-500';
export const CASE_LABEL_CLASS = 'block text-xs font-medium text-slate-700';
export const CASE_HELPER_CLASS = 'mt-1 text-[11px] leading-relaxed text-slate-500';

export interface LoadFailure {
  message: string;
  code: string;
  status?: number;
  requestId?: string;
}

export function toFailure(error: unknown): LoadFailure {
  if (error instanceof ApiError) {
    return {
      message: error.message,
      code: error.code,
      status: error.status,
      requestId: error.requestId,
    };
  }
  if (error instanceof Error && error.message) {
    return { message: error.message, code: 'UNKNOWN' };
  }
  return { message: 'The request could not be completed.', code: 'UNKNOWN' };
}

export function isStaleVersion(error: unknown): boolean {
  return error instanceof ApiError && error.code === 'STALE_VERSION';
}

export function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

/** `2026-12-06 20:26:00 UTC`, or `—` when the value is missing/invalid. */
export function formatUtcInstant(value: string | null | undefined): string {
  if (!value) return '—';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return '—';
  const iso = parsed.toISOString();
  return `${iso.slice(0, 10)} ${iso.slice(11, 19)} UTC`;
}

/** A short identifier for dense tables; the full value stays in `title`. */
export function shortId(value: string | null | undefined): string {
  if (!value) return '—';
  return value.length > 10 ? `${value.slice(0, 8)}…` : value;
}

/** `1.5 MiB`; `—` when the size is missing rather than pretending zero bytes. */
export function formatBytes(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return '—';
  }
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KiB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MiB`;
}

/** Fixed-precision number without inventing a value for null. */
export function formatNumber(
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

/** `datetime-local` value → ISO UTC instant; undefined for an empty/invalid input. */
export function dateTimeLocalToIso(value: string): string | undefined {
  if (!value) return undefined;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return undefined;
  return parsed.toISOString();
}

/** Current local time as a `datetime-local` control value (minute precision). */
export function nowDateTimeLocalValue(): string {
  const now = new Date();
  const pad = (part: number) => String(part).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}`;
}

/** Parse an optional number from a form field; undefined when blank/invalid. */
export function optionalNumber(value: string): number | undefined {
  const trimmed = value.trim();
  if (!trimmed) return undefined;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : undefined;
}

/** Priority score with one decimal; missing stays UNKNOWN. */
export function formatScore(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return 'UNKNOWN';
  }
  return value.toFixed(1);
}

/** Confidence with two decimals; missing stays UNKNOWN. */
export function formatConfidence(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return 'UNKNOWN';
  }
  return value.toFixed(2);
}

/** Human label for an enum-like API value (underscores become spaces). */
export function humanize(value: string): string {
  return value
    .split('_')
    .map((part) => part.charAt(0) + part.slice(1).toLowerCase())
    .join(' ');
}
