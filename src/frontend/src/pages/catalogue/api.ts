/**
 * Page-local API client for the timber catalogue (T1-10).
 *
 * Frozen contract paths (`docs/contracts/openapi.yaml`):
 *   GET  /regions/{region_id}/species
 *   GET  /regions/{region_id}/species/{species_id}
 *   POST /admin/species/import
 *
 * `src/lib/api.ts` is owned by another task, so this module only reuses its
 * exported base URL, access-token accessor and error type.
 */

import { API_BASE_URL, ApiError, getAccessToken } from '@/lib/api';

export type Mode = 'LIVE' | 'REPLAY';
export type PresenceStatus =
  | 'NATIVE'
  | 'INTRODUCED'
  | 'CULTIVATED'
  | 'UNCERTAIN'
  | 'UNKNOWN';
export type CitesAppendix = 'I' | 'II' | 'III';
export type ApplicabilityStatus =
  | 'APPLIES'
  | 'POSSIBLY_APPLIES'
  | 'UNKNOWN'
  | 'NOT_APPLICABLE';

export interface SourceRef {
  source: string;
  source_url: string | null;
  accessed_at: string | null;
  note: string | null;
}

export interface RegulatoryReference {
  id: string;
  jurisdiction: string;
  restriction_type: string;
  scope: string | null;
  source_url: string | null;
  source_date: string | null;
  reviewed_at: string | null;
  applicability_status: ApplicabilityStatus;
}

export interface Presence {
  scope: 'ACTIVE_REGION';
  region_id: string;
  region_code: string;
  region_name: string;
  status: PresenceStatus;
  recorded: boolean;
  source: string | null;
  source_url: string | null;
  accessed_at: string | null;
  source_note: string | null;
  last_reviewed_at: string | null;
  note: string;
}

/** Catalogue presence is never derived from supply or legal eligibility. */
export interface Supply {
  status: 'NOT_ASSESSED';
  note: string;
}

export interface LegalEligibility {
  status: 'NOT_ASSESSED';
  note: string;
}

export interface SpeciesSummary {
  id: string;
  scientific_name: string;
  common_names: string[];
  family: string | null;
  description: string | null;
  uses: string[];
  cites_appendix: CitesAppendix | null;
  conservation_status: string | null;
  conservation_sources: SourceRef[];
  last_reviewed_at: string | null;
  presence: Presence;
  supply: Supply;
  legal_eligibility: LegalEligibility;
  regulatory_references: RegulatoryReference[];
}

export interface SpeciesDetail extends SpeciesSummary {
  created_at: string;
  updated_at: string;
}

export interface CatalogueListResponse {
  mode: Mode;
  region: { id: string; code: string; name: string };
  notice: string;
  total: number;
  page: number;
  page_size: number;
  count: number;
  items: SpeciesSummary[];
}

export interface CatalogueDetailResponse {
  mode: Mode;
  region: { id: string; code: string; name: string };
  notice: string;
  species: SpeciesDetail;
}

export interface CatalogueFilters {
  q?: string;
  cites_appendix?: CitesAppendix | '';
  conservation_status?: string;
  use?: string;
  presence_status?: PresenceStatus | '';
  page?: number;
  page_size?: number;
}

export interface ImportRowResult {
  row: number;
  scientific_name: string | null;
  status: 'ACCEPTED' | 'REJECTED';
  reason: string | null;
  action: 'CREATE' | 'UPDATE' | 'UNCHANGED' | null;
}

export interface ImportSummary {
  rows: number;
  accepted: number;
  rejected: number;
  created: number;
  updated: number;
  unchanged: number;
}

export interface ImportReport {
  dry_run: boolean;
  format: 'JSON' | 'CSV';
  region_codes: string[];
  summary: ImportSummary;
  rows: ImportRowResult[];
}

export interface ImportRequest {
  format: 'JSON' | 'CSV';
  dry_run: boolean;
  rows?: Record<string, unknown>[];
  csv?: string;
}

interface ProblemBody {
  code?: string;
  message?: string;
  request_id?: string;
}

function messageFor(status: number, body: ProblemBody, fallback: string): string {
  if (body.message) return body.message;
  if (status === 401) return 'Your session is not valid. Sign in again.';
  if (status === 403) return 'This region or action is outside your assigned scope.';
  if (status === 404) return 'The requested catalogue record was not found.';
  if (status === 422) return 'The request was rejected by catalogue validation.';
  return fallback;
}

async function requestJson<T>(
  path: string,
  options: { method?: 'GET' | 'POST'; body?: unknown; signal?: AbortSignal },
  fallbackMessage: string,
): Promise<T> {
  const token = getAccessToken();
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: options.method ?? 'GET',
      credentials: 'include',
      headers: {
        Accept: 'application/json',
        ...(options.body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      ...(options.body !== undefined ? { body: JSON.stringify(options.body) } : {}),
      ...(options.signal ? { signal: options.signal } : {}),
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError({
      status: 0,
      code: 'network_error',
      message: fallbackMessage,
      requestId: '-',
    });
  }

  const requestId = response.headers.get('x-request-id') ?? '-';
  if (!response.ok) {
    let body: ProblemBody = {};
    try {
      body = (await response.json()) as ProblemBody;
    } catch {
      body = {};
    }
    throw new ApiError({
      status: response.status,
      code: body.code ?? `http_${response.status}`,
      message: messageFor(response.status, body, fallbackMessage),
      requestId: body.request_id ?? requestId,
    });
  }

  return (await response.json()) as T;
}

export function fetchRegionSpecies(
  regionId: string,
  filters: CatalogueFilters,
  signal?: AbortSignal,
): Promise<CatalogueListResponse> {
  const params = new URLSearchParams({ mode: 'LIVE' });
  if (filters.q?.trim()) params.set('q', filters.q.trim());
  if (filters.cites_appendix) params.set('cites_appendix', filters.cites_appendix);
  if (filters.conservation_status?.trim()) {
    params.set('conservation_status', filters.conservation_status.trim());
  }
  if (filters.use?.trim()) params.set('use', filters.use.trim());
  if (filters.presence_status) params.set('presence_status', filters.presence_status);
  if (filters.page) params.set('page', String(filters.page));
  if (filters.page_size) params.set('page_size', String(filters.page_size));

  return requestJson<CatalogueListResponse>(
    `/regions/${regionId}/species?${params.toString()}`,
    { signal },
    'The catalogue service could not be reached.',
  );
}

export function fetchSpeciesDetail(
  regionId: string,
  speciesId: string,
  signal?: AbortSignal,
): Promise<CatalogueDetailResponse> {
  return requestJson<CatalogueDetailResponse>(
    `/regions/${regionId}/species/${speciesId}?mode=LIVE`,
    { signal },
    'The catalogue service could not be reached.',
  );
}

export function runCatalogueImport(payload: ImportRequest): Promise<ImportReport> {
  return requestJson<ImportReport>(
    '/admin/species/import',
    { method: 'POST', body: payload },
    'The catalogue import service could not be reached.',
  );
}
