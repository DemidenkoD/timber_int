/**
 * Case export: the JSON aggregate and the CSV download.
 *
 * Available to ADMIN and MANAGER only; the server intersects `region_id` with
 * the caller's scope. The CSV path fetches directly because it returns a Blob,
 * while keeping the bearer token in a header and the same 401 hook. Split out
 * of the former `lib/api.ts` monolith (T1-83).
 */

import type { Mode } from './contract';
import { API_BASE_URL, ApiError } from './errors';
import {
  DEFAULT_TIMEOUT_MS,
  appendQueryValue,
  newRequestId,
  parseRetryAfter,
  problemFromBody,
  readBody,
  request,
} from './http';
import { emitUnauthorized, getAccessToken } from './session';
import type { OpportunityStatus } from './cases';

export type ConversionBucket =
  | 'ACQUIRED'
  | 'CLOSED_WITHOUT_ACQUISITION'
  | 'FAILED'
  | 'IN_PROGRESS';

export type LeadTimeBasis =
  | 'TRIGGER_ALERT_FETCHED_AT'
  | 'NO_TRIGGER_ALERT'
  | 'NOT_TERMINAL';

export type SeverityOverrideAction = 'SET' | 'CLEARED';

/**
 * One recorded `case.severity_override_set` / `case.severity_override_cleared`
 * audit row (D-39, D-51). Every value except `action` can be null; nothing is
 * inferred from a missing field (C-16).
 */
export interface SeverityOverrideHistoryEntry {
  level: string | null;
  raw: string | null;
  reason: string | null;
  actor_id: string | null;
  at: string | null;
  action: SeverityOverrideAction;
}

export interface CaseMetricRow {
  case_id: string;
  case_key: string | null;
  /** D-81 short display reference. */
  reference: string;
  region_id: string;
  status: OpportunityStatus;
  conversion_bucket: ConversionBucket;
  created_at: string | null;
  closed_at: string | null;
  lead_time_hours: number | null;
  lead_time_basis: LeadTimeBasis | null;
  acquired_volume_m3: number | null;
  effort_hours: number | null;
  human_severity_override: string | null;
  human_severity_override_raw: string | null;
  /** Always present; `[]` means no override event was recorded. */
  severity_override_history: SeverityOverrideHistoryEntry[];
  mode: Mode;
}

/** All four buckets are always present; zeros are explicit, never omitted. */
export interface CaseMetricBuckets {
  ACQUIRED: number;
  CLOSED_WITHOUT_ACQUISITION: number;
  FAILED: number;
  IN_PROGRESS: number;
}

export interface CaseMetricAggregate {
  cohort_size: number;
  buckets: CaseMetricBuckets;
  closed_cohort_size: number;
  conversion_rate: number | null;
  lead_time_hours_count: number;
  lead_time_hours_mean: number | null;
  acquired_volume_m3_total: number;
  effort_hours_total: number;
}

export interface CaseMetricExport {
  generated_at: string;
  mode: Mode;
  items: CaseMetricRow[];
  aggregate: CaseMetricAggregate;
}

export interface CaseExportQuery {
  region_id?: string;
  from?: string;
  to?: string;
  mode?: Mode;
  format?: 'json' | 'csv';
}

function caseExportSearch(query: CaseExportQuery, format: 'json' | 'csv'): string {
  const params = new URLSearchParams();
  params.set('mode', query.mode ?? 'LIVE');
  params.set('format', format);
  appendQueryValue(params, 'region_id', query.region_id);
  appendQueryValue(params, 'from', query.from);
  appendQueryValue(params, 'to', query.to);
  return params.toString();
}

/**
 * GET /export/cases?format=json — case rows plus the deterministic aggregate.
 * Available to ADMIN and MANAGER only; the server intersects `region_id` with
 * the caller's scope.
 */
export function getCaseExport(
  query: CaseExportQuery = {},
): Promise<CaseMetricExport> {
  return request<CaseMetricExport>(
    `/export/cases?${caseExportSearch(query, 'json')}`,
  );
}

/**
 * GET /export/cases?format=csv — the same endpoint, `text/csv` body.
 *
 * The JSON request helper cannot be reused because it parses the body, so this
 * performs the fetch directly while keeping the bearer token in the header
 * (never in the URL), the same credentials policy and the same 401 hook. The
 * caller owns the returned Blob and revokes any object URL it creates.
 */
export async function downloadCaseExportCsv(
  query: CaseExportQuery = {},
): Promise<Blob> {
  const requestId = newRequestId();
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);

  const headers: Record<string, string> = {
    Accept: 'text/csv',
    'X-Request-ID': requestId,
  };
  const token = getAccessToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  let response: Response;
  try {
    response = await fetch(
      `${API_BASE_URL}/export/cases?${caseExportSearch(query, 'csv')}`,
      {
        method: 'GET',
        headers,
        credentials: 'include',
        signal: controller.signal,
      },
    );
  } catch (error) {
    const aborted =
      error instanceof DOMException && error.name === 'AbortError';
    throw new ApiError({
      status: 0,
      code: aborted ? 'timeout' : 'network_error',
      message: aborted
        ? 'The export did not respond in time.'
        : 'The export service could not be reached. Check your connection and try again.',
      requestId,
    });
  } finally {
    clearTimeout(timeout);
  }

  if (!response.ok) {
    const failure = problemFromBody(
      await readBody(response),
      response.status,
      response.headers.get('x-request-id') ?? requestId,
    );
    if (response.status === 401) emitUnauthorized();
    const retryAfter = parseRetryAfter(response.headers.get('retry-after'));
    throw retryAfter === undefined
      ? failure
      : new ApiError({
          status: failure.status,
          code: failure.code,
          message: failure.message,
          requestId: failure.requestId,
          retryAfterSeconds: retryAfter,
        });
  }

  return response.blob();
}
