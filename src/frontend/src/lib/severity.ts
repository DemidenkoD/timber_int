import type { BadgeTone } from '@/components/ui/Badge';

export type SeverityClass = 'EXTREME' | 'HIGH' | 'MEDIUM' | 'LOW' | 'UNKNOWN';

export const SEVERITY_ORDER: readonly SeverityClass[] = [
  'EXTREME',
  'HIGH',
  'MEDIUM',
  'LOW',
  'UNKNOWN',
];

export const SEVERITY_RANK: Record<SeverityClass, number> = {
  EXTREME: 0,
  HIGH: 1,
  MEDIUM: 2,
  LOW: 3,
  UNKNOWN: 4,
};

export interface SeverityTierMeta {
  label: string;
  leadHint: string;
  badgeTone: BadgeTone;
  rowAccent: string;
  headerClass: string;
}

export const SEVERITY_TIER_META: Record<SeverityClass, SeverityTierMeta> = {
  EXTREME: {
    label: 'Extreme',
    leadHint: 'Priority lead',
    badgeTone: 'danger',
    rowAccent: 'border-l-4 border-l-red-600',
    headerClass: 'bg-red-50/90 text-red-950 border-y border-red-200',
  },
  HIGH: {
    label: 'High',
    leadHint: 'Strong lead',
    badgeTone: 'warning',
    rowAccent: 'border-l-4 border-l-amber-500',
    headerClass: 'bg-amber-50/90 text-amber-950 border-y border-amber-200',
  },
  MEDIUM: {
    label: 'Medium',
    leadHint: 'Monitor',
    badgeTone: 'info',
    rowAccent: 'border-l-4 border-l-sky-500',
    headerClass: 'bg-sky-50/75 text-sky-950 border-y border-sky-200',
  },
  LOW: {
    label: 'Low',
    leadHint: 'Watch',
    badgeTone: 'neutral',
    rowAccent: 'border-l-4 border-l-teal-500',
    headerClass: 'bg-slate-50 text-slate-800 border-y border-slate-200',
  },
  UNKNOWN: {
    label: 'Unknown',
    leadHint: 'Severity UNKNOWN',
    badgeTone: 'neutral',
    rowAccent: 'border-l-4 border-l-slate-300',
    headerClass: 'bg-slate-100/80 text-slate-700 border-y border-slate-200',
  },
};

export function classifySeverity(raw: string | null | undefined): SeverityClass {
  const value = (raw ?? '').trim().toUpperCase();
  if (['EXTREME', 'RED', 'EMERGENCY'].includes(value)) return 'EXTREME';
  if (['HIGH', 'SEVERE', 'ORANGE'].includes(value)) return 'HIGH';
  if (['MEDIUM', 'MODERATE', 'YELLOW'].includes(value)) return 'MEDIUM';
  if (['LOW', 'MINOR', 'GREEN'].includes(value)) return 'LOW';
  return 'UNKNOWN';
}

function parseTimestamp(value: string | null | undefined): number {
  if (!value) return 0;
  const ms = Date.parse(value);
  return Number.isNaN(ms) ? 0 : ms;
}

export interface SeveritySortable {
  severity?: string | null;
  severityClass?: SeverityClass;
  valid_from?: string | null;
  fetched_at?: string | null;
  fetchedAt?: string;
}

/**
 * Deterministic ordering: highest severity tier first (EXTREME -> HIGH ->
 * MEDIUM -> LOW -> UNKNOWN), then most recent timestamp first. UNKNOWN is
 * kept last without being relabelled as low severity.
 */
export function compareSeverityDesc(
  left: SeveritySortable,
  right: SeveritySortable,
): number {
  const leftTier = left.severityClass ?? classifySeverity(left.severity);
  const rightTier = right.severityClass ?? classifySeverity(right.severity);
  const rankDiff = SEVERITY_RANK[leftTier] - SEVERITY_RANK[rightTier];
  if (rankDiff !== 0) return rankDiff;

  const leftTime = Math.max(
    parseTimestamp(left.valid_from),
    parseTimestamp(left.fetched_at ?? left.fetchedAt),
  );
  const rightTime = Math.max(
    parseTimestamp(right.valid_from),
    parseTimestamp(right.fetched_at ?? right.fetchedAt),
  );
  return rightTime - leftTime;
}

export interface SeverityGroup<T> {
  tier: SeverityClass;
  items: T[];
}

export function groupBySeverity<T extends SeveritySortable>(
  items: readonly T[],
): SeverityGroup<T>[] {
  const buckets: Record<SeverityClass, T[]> = {
    EXTREME: [],
    HIGH: [],
    MEDIUM: [],
    LOW: [],
    UNKNOWN: [],
  };
  const sorted = [...items].sort(compareSeverityDesc);
  for (const item of sorted) {
    const tier = item.severityClass ?? classifySeverity(item.severity);
    buckets[tier].push(item);
  }
  return SEVERITY_ORDER.map((tier) => ({ tier, items: buckets[tier] })).filter(
    (group) => group.items.length > 0,
  );
}
