import type { BadgeTone } from '@/components/ui/Badge';

const HAZARD_CLASS_LABELS: Record<string, string> = {
  WIND_STORM: 'Wind storm',
  HEAVY_RAIN: 'Heavy rain',
  FLOOD: 'Flood',
  WILDFIRE: 'Wildfire',
  DROUGHT: 'Drought',
  CYCLONE: 'Cyclone',
  LANDSLIDE: 'Landslide',
  OTHER: 'Other',
  UNKNOWN: 'UNKNOWN',
};

const WMO_WEATHER_LABELS: Record<number, string> = {
  0: 'Clear sky',
  1: 'Mainly clear',
  2: 'Partly cloudy',
  3: 'Overcast',
  45: 'Fog',
  48: 'Depositing rime fog',
  51: 'Light drizzle',
  53: 'Moderate drizzle',
  55: 'Dense drizzle',
  56: 'Light freezing drizzle',
  57: 'Dense freezing drizzle',
  61: 'Slight rain',
  63: 'Moderate rain',
  65: 'Heavy rain',
  66: 'Light freezing rain',
  67: 'Heavy freezing rain',
  71: 'Slight snowfall',
  73: 'Moderate snowfall',
  75: 'Heavy snowfall',
  77: 'Snow grains',
  80: 'Slight rain showers',
  81: 'Moderate rain showers',
  82: 'Violent rain showers',
  85: 'Slight snow showers',
  86: 'Heavy snow showers',
  95: 'Thunderstorm',
  96: 'Thunderstorm with slight hail',
  99: 'Thunderstorm with heavy hail',
};

function sentenceCaseEnum(raw: string): string {
  const cleaned = raw.trim().replace(/_+/g, ' ').replace(/\s+/g, ' ');
  if (!cleaned) return 'UNKNOWN';
  const lower = cleaned.toLowerCase();
  return lower.charAt(0).toUpperCase() + lower.slice(1);
}

/** Map an alert impact tier to a semantic badge tone. */
export function impactTierTone(tier: string | null | undefined): BadgeTone {
  switch ((tier ?? '').trim().toUpperCase()) {
    case 'IMPACTFUL':
      return 'danger';
    case 'ADVISORY':
      return 'neutral';
    case 'UNKNOWN':
    default:
      return 'warning';
  }
}

/** Format a hazard class enum into an operator-readable label, keeping UNKNOWN honest. */
export function humanizeHazardClass(value: string | null | undefined): string {
  if (value == null) return 'UNKNOWN';
  const trimmed = value.trim();
  if (!trimmed) return 'UNKNOWN';
  const upper = trimmed.toUpperCase();
  if (upper in HAZARD_CLASS_LABELS) {
    return HAZARD_CLASS_LABELS[upper]!;
  }
  return sentenceCaseEnum(trimmed);
}

/** Format an arbitrary SCREAMING_SNAKE enum into sentence case, preserving UNKNOWN. */
export function humanizeEnum(value: string | null | undefined): string {
  if (value == null) return 'UNKNOWN';
  const trimmed = value.trim();
  if (!trimmed || trimmed.toUpperCase() === 'UNKNOWN') return 'UNKNOWN';
  return sentenceCaseEnum(trimmed);
}

/** Join provider and source strings, deduplicating case-insensitively or falling back to UNKNOWN. */
export function formatProviderSource(
  provider?: string | null,
  source?: string | null,
): string {
  const seen = new Set<string>();
  const parts: string[] = [];
  for (const raw of [provider, source]) {
    const trimmed = raw?.trim();
    if (!trimmed) continue;
    const key = trimmed.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    parts.push(trimmed);
  }
  return parts.length > 0 ? parts.join(' · ') : 'UNKNOWN';
}

/** Return a concise WMO weather interpretation label for standard codes, or null if null/unmapped. */
export function wmoWeatherLabel(code: number | null | undefined): string | null {
  if (code == null || !Number.isFinite(code)) return null;
  return WMO_WEATHER_LABELS[code] ?? null;
}

interface ZonedParts {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
  second: number;
}

function zonedDateParts(date: Date, timeZone: string): ZonedParts {
  const formatter = new Intl.DateTimeFormat('en-CA', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  });
  const parts = formatter.formatToParts(date);
  const byType = new Map<string, string>();
  for (const part of parts) {
    if (part.type !== 'literal') byType.set(part.type, part.value);
  }
  const rawHour = Number(byType.get('hour'));
  return {
    year: Number(byType.get('year')),
    month: Number(byType.get('month')),
    day: Number(byType.get('day')),
    hour: rawHour === 24 ? 0 : rawHour,
    minute: Number(byType.get('minute')),
    second: Number(byType.get('second')),
  };
}

function pad2(value: number): string {
  return String(value).padStart(2, '0');
}

function formatInputString(
  parts: Pick<ZonedParts, 'year' | 'month' | 'day' | 'hour' | 'minute'>,
): string {
  return `${String(parts.year).padStart(4, '0')}-${pad2(parts.month)}-${pad2(parts.day)}T${pad2(parts.hour)}:${pad2(parts.minute)}`;
}

/**
 * Format a UTC/ISO timestamp as `YYYY-MM-DDTHH:mm` in the region's IANA timeZone
 * for `<input type="datetime-local">`, falling back to browser local time if
 * `timeZone` is invalid.
 */
export function isoToRegionLocalInput(
  iso: string | null | undefined,
  timeZone: string,
): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';

  try {
    return formatInputString(zonedDateParts(date, timeZone));
  } catch {
    return formatInputString({
      year: date.getFullYear(),
      month: date.getMonth() + 1,
      day: date.getDate(),
      hour: date.getHours(),
      minute: date.getMinutes(),
    });
  }
}

const LOCAL_INPUT_RE =
  /^\s*(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?\s*$/;

/**
 * Parse a `YYYY-MM-DDTHH:mm` wall-clock value interpreted in the region's IANA
 * `timeZone` into a UTC ISO string using iterative offset refinement for DST
 * accuracy, falling back to browser local time if `timeZone` is invalid.
 */
export function regionLocalInputToIso(
  localValue: string,
  timeZone: string,
): string | null {
  const match = LOCAL_INPUT_RE.exec(localValue);
  if (!match) return null;

  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = match[6] ? Number(match[6]) : 0;

  if (
    month < 1 ||
    month > 12 ||
    day < 1 ||
    day > 31 ||
    hour < 0 ||
    hour > 23 ||
    minute < 0 ||
    minute > 59 ||
    second < 0 ||
    second > 59
  ) {
    return null;
  }

  const targetUtcMs = Date.UTC(year, month - 1, day, hour, minute, second, 0);
  const check = new Date(targetUtcMs);
  if (
    check.getUTCFullYear() !== year ||
    check.getUTCMonth() + 1 !== month ||
    check.getUTCDate() !== day
  ) {
    return null;
  }

  try {
    let guess = targetUtcMs;
    for (let i = 0; i < 3; i += 1) {
      const observed = zonedDateParts(new Date(guess), timeZone);
      const observedUtcMs = Date.UTC(
        observed.year,
        observed.month - 1,
        observed.day,
        observed.hour,
        observed.minute,
        observed.second,
        0,
      );
      const diff = targetUtcMs - observedUtcMs;
      if (diff === 0) break;
      guess += diff;
    }
    const resolved = new Date(guess);
    return Number.isNaN(resolved.getTime()) ? null : resolved.toISOString();
  } catch {
    const localDate = new Date(year, month - 1, day, hour, minute, second, 0);
    return Number.isNaN(localDate.getTime()) ? null : localDate.toISOString();
  }
}
