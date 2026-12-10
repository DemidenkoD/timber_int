/**
 * Map overlay manifest and forecast-provider health reads.
 *
 * The tile template points at the same-origin proxy; the browser never receives
 * an OpenWeatherMap key. Split out of the former `lib/api.ts` monolith (T1-83).
 */

import { request } from './http';

/* ------------------------- map overlay / health -------------------------- */

export interface OwmTileHealth {
  provider: string;
  product: string;
  state: 'OK' | 'STALE' | 'FAILED' | 'UNKNOWN';
  configured: boolean;
  layers: string[];
  tile_size: number;
  min_zoom: number;
  max_zoom: number;
  attribution: string;
  attribution_url: string;
  cache_ttl_seconds: number;
  last_success_at: string | null;
  last_error_at: string | null;
  last_error_class: string | null;
  last_status_code: number | null;
  generated_at: string;
}

export interface OwmManifest {
  provider: string;
  product: string;
  layers: string[];
  tile_url_template: string;
  tile_size: number;
  min_zoom: number;
  max_zoom: number;
  attribution: string;
  attribution_url: string;
  cache_ttl_seconds: number;
  health: OwmTileHealth;
}

/** GET /map-tiles/owm — layer allow-list and proxied tile template. */
export function getOwmManifest(): Promise<OwmManifest> {
  return request<OwmManifest>('/map-tiles/owm');
}

export interface OpenMeteoHealth {
  provider: string;
  state: 'OK' | 'DEGRADED' | 'FAILED' | 'NO_DATA';
  mode: string;
  configured_interval_minutes: number;
  stale_after_minutes: number;
  last_run: {
    id: string;
    mode: string;
    status: string;
    started_at: string;
    finished_at: string | null;
    records_in: number;
    records_upserted: number;
    error_code: string | null;
    error_detail: string | null;
  } | null;
  freshness: Array<{
    mode: string;
    newest_fetched_at: string | null;
    newest_valid_from: string | null;
    row_count: number;
    age_minutes: number | null;
    stale: boolean;
  }>;
  generated_at: string;
  attribution: string;
}

/** GET /integrations/open-meteo/health (T1-06). */
export function getOpenMeteoHealth(): Promise<OpenMeteoHealth> {
  return request<OpenMeteoHealth>('/integrations/open-meteo/health');
}
