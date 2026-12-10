/**
 * Pure model for the Alerts screen: filter parsing, row-derived labels and the
 * selected-alarm union. Extracted from `pages/AlertsPage.tsx` without behaviour
 * change (T1-82) so the presentation components stay small and testable.
 */

import type {
  AlertImpactTier,
  InternalAlert,
  OfficialWarning,
  RegionAlertsResponse,
  RegionWarningsResponse,
} from '@/lib/api';
import type { Loadable } from '@/lib/loadable';
import { formatPointLocation } from '@/map/features';
import type { FeedState } from '@/shell/feedStatus';

export const STATUS_ORDER = ['ACTIVE', 'UPDATED', 'CANCELLED', 'EXPIRED'] as const;
export const DEFAULT_STATUSES = ['ACTIVE', 'UPDATED'];
const ALL_STATUSES: readonly string[] = STATUS_ORDER;

export type RegionAlertRow = InternalAlert | OfficialWarning;

export type SelectedAlertItem =
  | { kind: 'internal'; alert: InternalAlert }
  | { kind: 'warning'; warning: OfficialWarning }
  | { kind: 'overlay'; event: OfficialWarning };

export type HiddenCountsState =
  | { kind: 'loading' }
  | { kind: 'unavailable' }
  | {
      kind: 'ready';
      advisory: number;
      context: number;
      unknown: number;
    };

export function statusesFromParams(params: URLSearchParams): string[] {
  const values = params
    .getAll('status')
    .filter((value) => ALL_STATUSES.includes(value));
  return values.length > 0 ? values : [...DEFAULT_STATUSES];
}

export function coverageTone(
  state: FeedState,
): 'success' | 'warning' | 'danger' | 'neutral' {
  if (state === 'FRESH') return 'success';
  if (state === 'FAILED') return 'danger';
  if (state === 'STALE' || state === 'PARTIAL') return 'warning';
  return 'neutral';
}

export function severityLabel(alert: InternalAlert): string {
  // Raw provider label when present; never a guessed classification.
  return alert.severity ?? 'UNKNOWN';
}

/**
 * A provider `Point` is a location, never an area. It must not be shown as
 * `AREA UNKNOWN`; only a warning with no geometry at all uses that label
 * (ADR-0018 §3.2, contract §4.1).
 */
export function warningPositionLabel(warning: OfficialWarning): string {
  if (!warning.area_geojson) return 'AREA UNKNOWN';
  const point = formatPointLocation(warning.area_geojson);
  if (point) return `Point ${point} · no area drawn`;
  return 'Area geometry';
}

export function matchesSearch(
  query: string,
  parts: ReadonlyArray<string | null | undefined>,
): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return parts.some((part) => (part ?? '').toLowerCase().includes(needle));
}

export function derivedTier(row: RegionAlertRow): AlertImpactTier {
  if (row.impact_tier === 'IMPACTFUL' || row.impact_tier === 'ADVISORY') {
    return row.impact_tier;
  }
  return 'UNKNOWN';
}

export function hazardClassLabel(row: RegionAlertRow): string {
  return row.hazard_class ?? 'UNKNOWN';
}

export function isOverlayRow(row: RegionAlertRow): boolean {
  return 'category' in row && row.category === 'DISASTER_OVERLAY';
}

export function isLiveStatus(row: RegionAlertRow): boolean {
  return row.status === 'ACTIVE' || row.status === 'UPDATED';
}

/** Feed-derived counts for the IMPACTFUL lens. Never a client all-clear. */
export function hiddenCountsFrom(
  alerts: Loadable<RegionAlertsResponse>,
  warnings: Loadable<RegionWarningsResponse>,
): HiddenCountsState {
  if (
    alerts.kind === 'loading' ||
    alerts.kind === 'idle' ||
    warnings.kind === 'loading' ||
    warnings.kind === 'idle'
  ) {
    return { kind: 'loading' };
  }
  if (alerts.kind === 'error' || warnings.kind === 'error') {
    return { kind: 'unavailable' };
  }
  const counts = { advisory: 0, context: 0, unknown: 0 };
  const tally = (row: RegionAlertRow) => {
    if (!isLiveStatus(row)) return;
    if (isOverlayRow(row)) {
      counts.context += 1;
      return;
    }
    const tier = derivedTier(row);
    if (tier === 'ADVISORY') counts.advisory += 1;
    if (tier === 'UNKNOWN') counts.unknown += 1;
  };
  for (const row of alerts.data.items) tally(row);
  for (const row of warnings.data.warnings) tally(row);
  // Unassigned overlay rows live only in the overlay population, never in
  // the list payloads. Count them as context; the label says this is over the
  // loaded rows and the workspace server figure is authoritative.
  counts.context += warnings.data.overlay?.events.length ?? 0;
  return { kind: 'ready', ...counts };
}
