/**
 * Admin integrations, thresholds and the deprecated admin aliases.
 *
 * Shapes mirror `app/audit/schemas.py` and `app/rules/schemas.py`. Nothing here
 * contacts a provider and the access token never appears in a URL. Split out of
 * the former `lib/api.ts` monolith (T1-83); re-exported unchanged from
 * `lib/api.ts`.
 */

import { getAudit, type AuditPage } from './audit';
import type { Mode } from './contract';
import { appendQueryValue, request } from './http';

export type ProviderKind = 'FORECAST' | 'MAP' | 'WARNINGS';
export type ProviderStatus = 'OK' | 'DEGRADED' | 'FAILED' | 'UNKNOWN';
export type ProviderFreshness = 'FRESH' | 'STALE' | 'UNKNOWN';

export interface ProviderHealth {
  provider: string;
  kind: ProviderKind;
  status: ProviderStatus;
  last_success_at: string | null;
  last_attempt_at: string | null;
  last_error_code: string | null;
  records_last_run: number | null;
  freshness: ProviderFreshness;
  note: string | null;
}

export interface IntegrationHealth {
  generated_at: string;
  mode: Mode;
  providers: ProviderHealth[];
}

/** GET /admin/integrations — provider telemetry for one namespace. */
export function getIntegrationHealth(
  mode: Mode = 'LIVE',
): Promise<IntegrationHealth> {
  return request<IntegrationHealth>(
    `/admin/integrations?mode=${encodeURIComponent(mode)}`,
  );
}

export type ThresholdMetric =
  | 'WIND_SPEED'
  | 'WIND_GUST'
  | 'PRECIP_ACCUM'
  | 'WEATHER_CODE'
  | 'COMPOUND';
export type ThresholdComparator = 'GTE' | 'LTE' | 'IN';

/**
 * Exact backend enum (`app/rules/thresholds.py`): only NONE and OK exist.
 * The UI renders any unexpected value as UNKNOWN, never as coverage.
 */
export type CoverageState = 'NONE' | 'OK';

export interface ThresholdOut {
  id: string;
  mode: Mode;
  region_id: string;
  rule_id: string;
  version: number;
  metric: ThresholdMetric;
  comparator: ThresholdComparator | null;
  threshold_value: number | null;
  window_hours: number;
  weather_codes: number[];
  all_of_rule_ids: string[];
  severity: string;
  enabled: boolean;
  effective_from: string;
  created_by: string | null;
  created_at: string;
  note: string | null;
}

export interface ThresholdListOut {
  region_id: string;
  mode: Mode;
  as_of: string;
  coverage: CoverageState;
  effective: ThresholdOut[];
  history: ThresholdOut[] | null;
}

export interface ThresholdQuery {
  region_id: string;
  mode?: Mode;
  as_of?: string;
  include_history?: boolean;
}

/** GET /admin/thresholds — effective rules, coverage and optional history. */
export function getThresholds(query: ThresholdQuery): Promise<ThresholdListOut> {
  const params = new URLSearchParams();
  params.set('region_id', query.region_id);
  params.set('mode', query.mode ?? 'LIVE');
  appendQueryValue(params, 'as_of', query.as_of);
  params.set('include_history', query.include_history ? 'true' : 'false');
  return request<ThresholdListOut>(`/admin/thresholds?${params.toString()}`);
}

/**
 * @deprecated Use `getIntegrationHealth`.
 */
export function getAdminIntegrations(): Promise<IntegrationHealth> {
  return getIntegrationHealth();
}

/**
 * @deprecated Use `getAudit`.
 */
export function getAdminAudit(): Promise<AuditPage> {
  return getAudit();
}
