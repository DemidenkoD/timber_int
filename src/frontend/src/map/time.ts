import type { MapTimeValue } from '@/lib/api';

export interface MapTimeOption {
  value: MapTimeValue;
  label: string;
  hours: number;
}

export const MAP_TIME_OPTIONS: ReadonlyArray<MapTimeOption> = [
  { value: 'now', label: 'NOW', hours: 0 },
  { value: '+24h', label: '+24h', hours: 24 },
  { value: '+48h', label: '+48h', hours: 48 },
  { value: '+72h', label: '+72h', hours: 72 },
];

const VALUES = new Set<MapTimeValue>(MAP_TIME_OPTIONS.map((option) => option.value));

/** Read the `at` query parameter, defaulting to NOW for absent/invalid values. */
export function parseMapTime(raw: string | null): MapTimeValue {
  if (raw && VALUES.has(raw as MapTimeValue)) return raw as MapTimeValue;
  return 'now';
}

export function mapTimeLabel(value: MapTimeValue): string {
  return MAP_TIME_OPTIONS.find((option) => option.value === value)?.label ?? 'NOW';
}

export function mapTimeHours(value: MapTimeValue): number {
  return MAP_TIME_OPTIONS.find((option) => option.value === value)?.hours ?? 0;
}

/** Reference instant anchored to the selected horizon. */
export function referenceInstant(value: MapTimeValue, now = Date.now()): Date {
  return new Date(now + mapTimeHours(value) * 60 * 60 * 1000);
}

export function formatUtc(date: Date): string {
  return `${date.toISOString().slice(0, 16).replace('T', ' ')} UTC`;
}

/** Local time in the region's IANA timezone (fallback UTC). */
export function formatLocal(date: Date, timeZone: string | undefined): string {
  try {
    return new Intl.DateTimeFormat('en-GB', {
      timeZone: timeZone || 'UTC',
      dateStyle: 'short',
      timeStyle: 'short',
    }).format(date);
  } catch {
    return `${date.toISOString().slice(0, 16).replace('T', ' ')} UTC`;
  }
}

export function timeZoneNote(timeZone: string | undefined): string {
  return timeZone ? timeZone : 'UTC (region timezone not supplied)';
}
