/**
 * Page-local API client for the contractor directory (T1-11).
 *
 * `src/lib/api.ts` is owned by another task, so this module only reuses its
 * exported base URL, access-token accessor and error type. Requests are same
 * origin and never reach a provider directly.
 */

import { API_BASE_URL, ApiError, getAccessToken } from '@/lib/api';

export type ApprovalStatus = 'APPROVED' | 'PENDING' | 'SUSPENDED' | 'REJECTED';
export type CoverageLevel = 'PRIMARY' | 'SECONDARY';
export type ContactChannel = 'EMAIL' | 'PHONE' | 'SMS' | 'MEETING' | 'OTHER';
export type ContactDirection = 'INBOUND' | 'OUTBOUND';

export interface Capability {
  capability: string;
  verified: boolean;
  verified_at: string | null;
  evidence_ref: string | null;
}

export interface Qualification {
  type: string;
  verified: boolean;
  verified_at: string | null;
  evidence_ref: string | null;
}

export interface Coverage {
  region_id: string;
  region_code: string;
  region_name: string;
  coverage_level: CoverageLevel;
}

export interface ContactDetails {
  email?: string | null;
  phone?: string | null;
  website?: string | null;
  address?: string | null;
}

export interface ContactEntry {
  id: string;
  channel: ContactChannel;
  direction: ContactDirection;
  occurred_at: string;
  summary: string;
  body: string | null;
  recorded_by: string | null;
  recorded_at: string;
  untrusted: boolean;
}

export interface ContractorSummary {
  id: string;
  name: string;
  legal_name: string | null;
  country: string;
  languages: string[];
  approval_status: ApprovalStatus;
  fictional: boolean;
  coverage_level: CoverageLevel | null;
  capabilities: Capability[];
  contacts_count: number;
  updated_at: string;
}

export interface ContractorDetail extends ContractorSummary {
  coverage: Coverage[];
  qualifications: Qualification[];
  notes: string | null;
  contact_details: ContactDetails | null;
  cooperation_history: Record<string, unknown>;
  contacts: ContactEntry[];
  created_at: string;
}

export interface ContractorListResponse {
  region: { id: string; code: string; name: string };
  count: number;
  items: ContractorSummary[];
}

export interface ContractorFilters {
  status?: ApprovalStatus | '';
  capability?: string;
  language?: string;
  q?: string;
}

interface ProblemBody {
  code?: string;
  message?: string;
  request_id?: string;
}

function messageFor(status: number, body: ProblemBody): string {
  if (body.message) return body.message;
  if (status === 401) return 'Your session is not valid. Sign in again.';
  if (status === 403) return 'This region is outside your assigned scope.';
  if (status === 404) return 'The selected record was not found.';
  return 'The contractor service could not be reached.';
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const token = getAccessToken();
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: 'GET',
      credentials: 'include',
      headers: {
        Accept: 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      ...(signal ? { signal } : {}),
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError({
      status: 0,
      code: 'network_error',
      message: 'The contractor service could not be reached.',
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
      message: messageFor(response.status, body),
      requestId: body.request_id ?? requestId,
    });
  }

  return (await response.json()) as T;
}

export function fetchRegionContractors(
  regionId: string,
  filters: ContractorFilters,
  signal?: AbortSignal,
): Promise<ContractorListResponse> {
  const params = new URLSearchParams();
  if (filters.status) params.set('status', filters.status);
  if (filters.capability?.trim()) params.set('capability', filters.capability.trim());
  if (filters.language?.trim()) params.set('language', filters.language.trim());
  if (filters.q?.trim()) params.set('q', filters.q.trim());
  const suffix = params.size > 0 ? `?${params.toString()}` : '';
  return getJson<ContractorListResponse>(
    `/regions/${regionId}/contractors${suffix}`,
    signal,
  );
}

export function fetchContractor(
  contractorId: string,
  signal?: AbortSignal,
): Promise<ContractorDetail> {
  return getJson<ContractorDetail>(`/contractors/${contractorId}`, signal);
}
