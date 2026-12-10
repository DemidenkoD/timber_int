/**
 * Region contractor coverage and the deterministic case shortlist (ADR-0014).
 *
 * Split out of the former `lib/api.ts` monolith (T1-83); re-exported unchanged
 * from `lib/api.ts`.
 */

import type { Mode } from './contract';
import type { OpportunityStatus } from './cases';
import { request } from './http';

/** GET /regions/{region_id}/contractors — region-level coverage rows. */
export interface ContractorCoverageSummary {
  id: string;
  name: string;
  approval_status: string;
  coverage_level: string | null;
  updated_at?: string | null;
  fictional?: boolean;
  capabilities?: Array<{ capability: string; verified: boolean }>;
}

export function getRegionContractors(
  regionId: string,
  mode: Mode = 'LIVE',
): Promise<{
  region: { id: string; code: string; name: string };
  count: number;
  items: ContractorCoverageSummary[];
}> {
  return request(
    `/regions/${encodeURIComponent(regionId)}/contractors?mode=${mode}`,
  );
}

export type ShortlistReasonCode =
  | 'NOT_APPROVED'
  | 'REQUIRED_CAPABILITY_MISSING'
  | 'REQUIRED_CAPABILITY_UNVERIFIED'
  | 'RESTRICTED_QUALIFICATION_MISSING'
  | 'RESTRICTED_QUALIFICATION_UNVERIFIED'
  | 'ACTIVE_CONFLICT_FLAG';

export interface CooperationSummary {
  engagements: number;
  on_time_deliveries: number;
  disputes: number;
  positive: boolean;
  last_engagement: string | null;
  note: string | null;
}

export interface ShortlistEntry {
  rank: number;
  contractor_id: string;
  name: string;
  legal_name: string | null;
  country: string;
  fictional: boolean;
  languages: string[];
  approval_status: string;
  coverage_level: string;
  capability_match_count: number;
  matched_capabilities: string[];
  unmatched_capabilities: string[];
  language_match: boolean;
  matched_languages: string[];
  cooperation: CooperationSummary;
  workload_open_cases: number;
  reasons: string[];
}

export interface ShortlistExclusion {
  contractor_id: string;
  name: string;
  country: string;
  fictional: boolean;
  approval_status: string;
  coverage_level: string;
  reason_code: ShortlistReasonCode;
  reason_codes: ShortlistReasonCode[];
  reason: string;
}

export interface ShortlistResponse {
  case_id: string;
  region_id: string;
  region_code: string | null;
  mode: Mode;
  case_status: OpportunityStatus;
  generated_at: string | null;
  restricted_material: boolean;
  required_capabilities: string[];
  ranked_capabilities: string[];
  ranked_by: string[];
  candidate_count: number;
  eligible_count: number;
  excluded_count: number;
  notice: string | null;
  eligible: ShortlistEntry[];
  excluded: ShortlistExclusion[];
}

/**
 * GET /regions/{region_id}/cases/{case_id}/shortlist — deterministic eligible
 * and excluded contractors for this case (ADR-0014 §4).
 */
export function getCaseShortlist(
  regionId: string,
  caseId: string,
  mode: Mode = 'LIVE',
): Promise<ShortlistResponse> {
  return request<ShortlistResponse>(
    `/regions/${encodeURIComponent(regionId)}/cases/${encodeURIComponent(caseId)}/shortlist?mode=${encodeURIComponent(mode)}`,
  );
}
