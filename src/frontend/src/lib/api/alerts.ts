/**
 * Official warnings and forecast-derived internal alerts (ALERTS-01).
 *
 * Official and internal alerts are separate types on purpose: they render
 * differently and must never be conflated. Missing coverage is `UNKNOWN`/`NO_DATA`,
 * never "no hazard". Split out of the former `lib/api.ts` monolith (T1-83).
 */

import type { GeoJsonGeometry, Mode } from './contract';
import { request } from './http';

export type FeedHealth = 'OK' | 'STALE' | 'PARTIAL' | 'FAILED' | 'UNKNOWN';
export type WarningState = 'ACTIVE' | 'UPDATED' | 'CANCELLED' | 'EXPIRED';
export type WarningStatus = WarningState | string;

/**
 * Presentation form of the derived hazard class (D-61, contract
 * `AlertHazardClass`). `UNKNOWN` means the alert could not be classified: it is
 * rendered and counted, never dropped.
 */
export type AlertHazardClass = 'WIND' | 'STORM' | 'FLOOD' | 'PRECIP' | 'OTHER' | 'UNKNOWN';

/**
 * Presentation form of the derived impact tier (D-61, contract
 * `AlertImpactTier`). `UNKNOWN` is always advisory context (hidden by default,
 * counted), never promoted to `IMPACTFUL`.
 */
export type AlertImpactTier = 'IMPACTFUL' | 'ADVISORY' | 'UNKNOWN';

/** GeoJSON top-level type of a stored `area_geojson` (ADR-0018 §3.2). */
export type WarningGeometryType =
  | 'Polygon'
  | 'MultiPolygon'
  | 'GeometryCollection'
  | 'Point';

export interface OfficialWarning {
  id: string;
  source: string;
  source_record_id: string | null;
  alert_kind: 'OFFICIAL';
  category: string;
  alert_type: string;
  severity: string | null;
  urgency: string | null;
  certainty: string | null;
  headline: string;
  description: string | null;
  area_geojson: GeoJsonGeometry | null;
  /**
   * GeoJSON type of `area_geojson`, `null` iff there is no geometry. Optional
   * in the client so a response from a build that predates ADR-0018 is shown as
   * UNKNOWN rather than crashing; rendering is driven by `area_geojson` itself.
   */
  geometry_type?: WarningGeometryType | null;
  /** Stored region assignment; `null` means unassigned, never "irrelevant". */
  region_id?: string | null;
  /**
   * Derived hazard class for the impact lens (D-61). Required by the contract:
   * the server classifies every row, and an unmapped event type is `UNKNOWN`
   * rather than absent.
   */
  hazard_class: AlertHazardClass;
  /** Derived impact tier for the impact lens (D-61). */
  impact_tier: AlertImpactTier;
  valid_from: string;
  valid_to: string | null;
  fetched_at: string;
  status: WarningStatus;
  mode: string;
  latest_version: number;
  partial: boolean;
  stale: boolean;
  expiry_unknown: boolean;
  state: string;
  attribution: string | null;
}

export interface WarningProviderCoverage {
  provider: string;
  status: FeedHealth;
  national: boolean;
  reason: string | null;
  attribution: string | null;
  last_attempt_at: string | null;
  last_success_at: string | null;
  last_run_status: string | null;
  age_minutes: number | null;
  records_in: number;
  open_warnings: number;
  banner: string;
}

export interface WarningCoverageGap {
  country: string;
  provider: string | null;
  status: FeedHealth;
  reason: string;
  banner: string;
}

/**
 * Global overlay population (ADR-0018 §4.2, contract §3.2). The counts stay
 * populated when `include_overlay=false`; `events` is then empty. `events`
 * holds only unassigned, placed overlay rows that are absent from `warnings`.
 */
export interface WarningOverlay {
  provider: string;
  total: number;
  assigned_this_region: number;
  unassigned_placed: number;
  unassigned_unplaced: number;
  events: OfficialWarning[];
  events_truncated: boolean;
  note: string;
}

export interface RegionWarningsResponse {
  region_id: string;
  region_code: string;
  mode: string;
  generated_at: string;
  coverage_state: FeedHealth;
  coverage_banner: string;
  coverage: WarningProviderCoverage[];
  gaps: WarningCoverageGap[];
  stale_after_minutes: number;
  warnings: OfficialWarning[];
  /**
   * Contract says always present. Typed optional so a response without it is
   * rendered as overlay UNKNOWN — never as "zero global events".
   */
  overlay?: WarningOverlay | null;
}

export function getRegionWarnings(
  regionId: string,
  mode: Mode = 'LIVE',
): Promise<RegionWarningsResponse> {
  return request<RegionWarningsResponse>(
    `/regions/${encodeURIComponent(regionId)}/warnings?mode=${mode}`,
  );
}

/* ---------------------------- internal alerts ---------------------------- */

/**
 * One forecast-derived internal rule alert (ALERTS-01). Every field is stored
 * provenance copied from the `weather_alerts` row; nothing is inferred. In
 * particular `valid_to: null` means the expiry is UNKNOWN (C-09), never a
 * guessed instant or a duration.
 */
export interface InternalAlert {
  id: string;
  alert_type: string;
  severity: string | null;
  urgency: string | null;
  certainty: string | null;
  status: WarningStatus;
  headline: string;
  description: string | null;
  point_id: string;
  point_name: string;
  rule_id: string;
  threshold_id: string;
  threshold_version: number;
  rule_facts: Record<string, unknown>;
  /** Derived hazard class for the impact lens (D-61, contract-required). */
  hazard_class: AlertHazardClass;
  /** Derived impact tier for the impact lens (D-61, contract-required). */
  impact_tier: AlertImpactTier;
  valid_from: string;
  valid_to: string | null;
  fetched_at: string;
  provider: string;
  source_record_id: string | null;
  ingestion_run_id: string;
}

export interface RegionAlertsResponse {
  region_id: string;
  region_code: string;
  mode: Mode;
  generated_at: string;
  count: number;
  items: InternalAlert[];
}

/**
 * GET /regions/{region_id}/alerts?status=ACTIVE&status=UPDATED&mode=LIVE
 *
 * `status` is repeatable; an empty/omitted array means all statuses, matching
 * the server. The response has no freshness/coverage field, so callers must
 * show `generated_at`/`fetched_at` and never synthesise a feed state.
 */
export function getRegionAlerts(
  regionId: string,
  options: { status?: string[]; since?: string } = {},
  mode: Mode = 'LIVE',
): Promise<RegionAlertsResponse> {
  const params = new URLSearchParams();
  for (const status of options.status ?? []) {
    params.append('status', status);
  }
  if (options.since) params.set('since', options.since);
  params.set('mode', mode);
  return request<RegionAlertsResponse>(
    `/regions/${encodeURIComponent(regionId)}/alerts?${params.toString()}`,
  );
}
