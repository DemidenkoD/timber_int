/**
 * Region, monitoring-point and forecast reads.
 *
 * Split out of the former `lib/api.ts` monolith (T1-83); re-exported unchanged
 * from `lib/api.ts`.
 */

import type { Mode, RegionRecord } from './contract';
import { request } from './http';

/** GET /regions — regions visible to the caller. */
export function getRegions(mode: Mode = 'LIVE'): Promise<RegionRecord[]> {
  return request<RegionRecord[]>(`/regions?mode=${mode}`);
}

/* ------------------------------------------------------------------------- *
 * Operational reads added for T1-18 (workspace, map, notifications).
 *
 * Every path below is in the frozen contract (`docs/contracts/openapi.yaml`).
 * Shapes the contract leaves as a bare description (`/admin/audit`,
 * `/admin/integrations`, forecast rows) are typed as `unknown` on purpose and
 * normalised defensively in the page adapters, so an unexpected payload can
 * never be rendered as if it were complete data.
 * ------------------------------------------------------------------------- */

/** GET /regions/{region_id} — one region, including operational geometry. */
export function getRegion(
  regionId: string,
  mode: Mode = 'LIVE',
): Promise<RegionRecord> {
  return request<RegionRecord>(
    `/regions/${encodeURIComponent(regionId)}?mode=${mode}`,
  );
}

export type PointFreshness = 'FRESH' | 'STALE' | 'UNKNOWN';

/** GET /regions/{region_id}/points — coordinates and freshness metadata only. */
export interface MonitoringPoint {
  id: string;
  region_id: string;
  name: string;
  lat: number;
  lon: number;
  timezone: string;
  active: boolean;
  provider: string | null;
  last_fetched_at: string | null;
  valid_from: string | null;
  valid_to: string | null;
  freshness: PointFreshness;
  data_state: 'PRESENT' | 'NO_DATA';
}

export function getRegionPoints(
  regionId: string,
  mode: Mode = 'LIVE',
): Promise<MonitoringPoint[]> {
  return request<MonitoringPoint[]>(
    `/regions/${encodeURIComponent(regionId)}/points?mode=${mode}`,
  );
}

/**
 * GET /regions/{region_id}/weather/forecast?at=…
 * The contract publishes the `at` parameter but no row schema yet, so the raw
 * payload is returned and normalised by `src/frontend/src/map/forecast.ts`.
 */
export function getRegionForecast(
  regionId: string,
  at: MapTimeValue,
  mode: Mode = 'LIVE',
): Promise<unknown> {
  return request<unknown>(
    `/regions/${encodeURIComponent(regionId)}/weather/forecast?at=${encodeURIComponent(at)}&mode=${mode}`,
  );
}

export type MapTimeValue = 'now' | '+24h' | '+48h' | '+72h';
