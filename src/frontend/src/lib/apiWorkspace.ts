/**
 * Typed client for the v0.2 alert-first workspace (ADR-0019 §3, §8).
 *
 * Contract:
 *   GET /regions/{region_id}/workspace?window=&tier=&as_of=&mode=
 *   GET /regions/{region_id}/alerts/{alert_id}?mode=
 *
 * Every nullable field is `| null` exactly as the frozen contract publishes it;
 * `null` is a value (UNKNOWN), never a missing field to be guessed.
 */

import type { Mode, PointRef } from '@/lib/api';
import { requestJson } from '@/lib/jsonRequest';

export type WorkspaceWindow = 'now' | 'next_24h' | 'next_72h' | 'all';
export type WorkspaceTier = 'IMPACTFUL' | 'ALL';
export type WarningStatus = 'ACTIVE' | 'UPDATED' | 'CANCELLED' | 'EXPIRED';
export type AlertKind = 'INTERNAL' | 'OFFICIAL';
export type AlertHazardClass =
  | 'WIND'
  | 'STORM'
  | 'FLOOD'
  | 'PRECIP'
  | 'OTHER'
  | 'UNKNOWN';
export type AlertImpactTier = 'IMPACTFUL' | 'ADVISORY' | 'UNKNOWN';
export type ClassificationSource =
  | 'RULE_THRESHOLD'
  | 'EVENT_TYPE_MAP'
  | 'UNCLASSIFIED';
export type CaseOutcome = 'ONGOING' | 'SUCCESS' | 'FAILED';
export type OrderScope = 'REGIONAL' | 'GLOBAL';
export type OrderPeriod = 'MONTH' | 'QUARTER' | 'YEAR';
export type OrderProgressState = 'KNOWN' | 'UNKNOWN';
export type Susceptibility = 'LOW' | 'MEDIUM' | 'HIGH' | 'UNKNOWN';
export type GeometryType =
  | 'Polygon'
  | 'MultiPolygon'
  | 'GeometryCollection'
  | 'Point';

export interface RegionRefOut {
  id: string;
  code: string;
  name: string;
}

export interface SpeciesRef {
  id: string;
  scientific_name: string;
  common_names: string[];
  cites_appendix: string | null;
}

export interface WorkspaceAlert {
  id: string;
  alert_kind: AlertKind;
  hazard_class: AlertHazardClass;
  impact_tier: AlertImpactTier;
  classification_source: ClassificationSource;
  provider: string;
  alert_type: string;
  headline: string;
  severity: string | null;
  status: WarningStatus;
  valid_from: string;
  valid_to: string | null;
  geometry_type: GeometryType | null;
  region_id: string | null;
  linked_case_id: string | null;
}

export interface WorkspaceCase {
  id: string;
  /** Internal dedup identity; kept for detail/tooltip only (D-81). */
  case_key: string;
  /** D-81 short display reference, e.g. `AMZ-MAH-0001`. */
  reference: string;
  title: string;
  status: string;
  outcome: CaseOutcome;
  priority_score: number;
  owner_id: string | null;
  acquired_volume_m3: number | null;
  region_id: string;
  /**
   * D-95 representative point, or `null` when UNKNOWN (frozen v0.3
   * `WorkspaceCase.point`). Optional here because older captures and the v0.2
   * backend omit it; `MapPage` prefers the fuller case-list read and uses this
   * field only when that read failed.
   */
  point?: PointRef | null;
}

export interface WorkspaceOrder {
  demand_id: string;
  species: SpeciesRef;
  scope: OrderScope;
  period: OrderPeriod;
  period_start: string;
  target_quantity: number;
  unit: string;
  remaining: number | null;
  progress_state: OrderProgressState;
  region_id: string | null;
}

export interface WorkspaceHidden {
  advisory_count: number;
  context_count: number;
  unknown_count: number;
}

export interface WorkspaceWindows {
  active_now: number;
  next_24h: number;
  next_72h: number;
  all: number;
}

export type WorkspaceFeedState =
  | 'OK'
  | 'STALE'
  | 'PARTIAL'
  | 'FAILED'
  | 'NO_DATA'
  | 'UNKNOWN';

export interface WorkspaceFeedFreshness {
  provider: string;
  kind: 'FORECAST' | 'WARNINGS' | 'MAP';
  state: WorkspaceFeedState;
  last_success_at: string | null;
  stale_after_minutes: number;
  note: string;
}

export interface WorkspaceFreshness {
  generated_at: string;
  providers: WorkspaceFeedFreshness[];
}

export interface WorkspaceResponse {
  generated_at: string;
  mode: Mode;
  region: RegionRefOut;
  window: WorkspaceWindow;
  as_of: string;
  impactful_alerts: WorkspaceAlert[];
  open_cases: WorkspaceCase[];
  /**
   * D-85: the same definition as the global `OverviewKpis.awaiting_approval` —
   * non-terminal `COMPLIANCE_REVIEW` + `RETURNED_FOR_EVIDENCE`, mode-scoped and
   * not time-filtered. The UI renders this verbatim; it never re-derives it.
   */
  awaiting_approval: number;
  hidden: WorkspaceHidden;
  windows: WorkspaceWindows;
  freshness: WorkspaceFreshness;
  orders: WorkspaceOrder[];
}

export interface AlertWeatherValues {
  temperature_c: number | null;
  wind_speed_kmh: number | null;
  wind_gust_kmh: number | null;
  precipitation_mm: number | null;
  weather_code: number | null;
}

export interface AlertWeatherEvidence {
  provider: string;
  source_record_id: string | null;
  fetched_at: string;
  valid_from: string;
  valid_to: string | null;
  point_id: string;
  point_name: string;
  values: AlertWeatherValues;
  ingestion_run_id: string | null;
}

export interface ImpactCandidateSpecies {
  species_id: string;
  scientific_name: string;
  common_name: string | null;
  common_names: string[];
  presence_status: string;
  susceptibility: Susceptibility;
  active_order_ids: string[];
  region_id: string;
}

export interface ImpactMatchingOrder {
  demand_id: string;
  species_id: string;
  scope: OrderScope;
  region_id: string | null;
  period: OrderPeriod;
  period_start: string;
  target: number;
  received: number | null;
  potential: number | null;
  remaining: number | null;
  unit: string;
  status: string;
  progress_state: OrderProgressState;
}

export interface AlertLinkedCase {
  id: string;
  case_key: string;
  /** D-81 short display reference. */
  reference: string;
  status: string;
  outcome: CaseOutcome;
}

export interface AlertImpact {
  hazard_class: AlertHazardClass;
  impact_tier: AlertImpactTier;
  classification_source: ClassificationSource;
  rule_id: string | null;
  threshold_id: string | null;
  threshold_version: number | null;
  weather_evidence: AlertWeatherEvidence | null;
  candidate_species: ImpactCandidateSpecies[];
  matching_orders: ImpactMatchingOrder[];
  linked_case: AlertLinkedCase | null;
  context_only: boolean;
  presence_known: boolean;
  excluded_unknown_presence: number;
  excluded_unknown_susceptibility: number;
  basis: string[];
  note: string;
}

export interface AlertDetail {
  id: string;
  alert_kind: AlertKind;
  provider: string;
  source: string;
  source_record_id: string | null;
  category: string | null;
  alert_type: string;
  severity: string | null;
  urgency: string | null;
  certainty: string | null;
  headline: string;
  description: string | null;
  area_geojson: Record<string, unknown> | null;
  geometry_type: GeometryType | null;
  region_id: string | null;
  valid_from: string;
  valid_to: string | null;
  fetched_at: string;
  status: WarningStatus;
  mode: Mode;
  latest_version: number | null;
  partial: boolean | null;
  stale: boolean | null;
  expiry_unknown: boolean | null;
  attribution: string | null;
  impact: AlertImpact;
}

export interface AlertDetailResponse {
  generated_at: string;
  mode: Mode;
  region: RegionRefOut;
  alert: AlertDetail;
}

export interface WorkspaceQuery {
  window?: WorkspaceWindow;
  tier?: WorkspaceTier;
  /** Sent only when the user has explicitly picked a reference instant. */
  asOf?: string | null;
  mode?: Mode;
}

/** GET /regions/{region_id}/workspace — the alert-first map projection. */
export function getWorkspace(
  regionId: string,
  query: WorkspaceQuery = {},
): Promise<WorkspaceResponse> {
  const params = new URLSearchParams();
  params.set('mode', query.mode ?? 'LIVE');
  params.set('window', query.window ?? 'now');
  params.set('tier', query.tier ?? 'IMPACTFUL');
  if (query.asOf) params.set('as_of', query.asOf);
  return requestJson<WorkspaceResponse>(
    `/regions/${encodeURIComponent(regionId)}/workspace?${params.toString()}`,
    { fallbackMessage: 'The workspace projection could not be loaded.' },
  );
}

/** GET /regions/{region_id}/alerts/{alert_id} — derived impact and evidence. */
export function getAlertDetail(
  regionId: string,
  alertId: string,
  mode: Mode = 'LIVE',
): Promise<AlertDetailResponse> {
  return requestJson<AlertDetailResponse>(
    `/regions/${encodeURIComponent(regionId)}/alerts/${encodeURIComponent(
      alertId,
    )}?mode=${encodeURIComponent(mode)}`,
    { fallbackMessage: 'The alert detail could not be loaded.' },
  );
}
