/**
 * Case vocabulary, reads, queue filters and workflow mutations.
 *
 * The five-state lifecycle (D-91), multi-species lines (D-63), compliance
 * (D-49), communications and document metadata all live here. Every mutation
 * carries the case `version` guard; the server re-checks status, RBAC and
 * compliance, and the client never recomputes a decision.
 *
 * Split out of the former `lib/api.ts` monolith (T1-83); re-exported unchanged
 * from `lib/api.ts`.
 */

import type { Mode } from './contract';
import { request, requestMultipart } from './http';
import type { PriorityComponents } from './priority';

/**
 * The five-state case lifecycle (D-91, contract `OpportunityStatus`).
 *
 * `FAILED` and `CLOSED` are terminal; `IN_TRANSPORT` is the confirmed
 * acquisition awaiting the recorded close. "Returned for evidence" is a
 * checklist state, never a status.
 */
export type OpportunityStatus =
  | 'OPEN'
  | 'IN_PROGRESS'
  | 'IN_TRANSPORT'
  | 'FAILED'
  | 'CLOSED';

export type CaseOutcome = 'ONGOING' | 'SUCCESS' | 'FAILED';

/** Contract `OutcomeGroup` — query spelling of the derived outcome group (D-64). */
export type OutcomeGroup = 'ongoing' | 'success' | 'failed';

/** Contract `SpeciesRef` — the identity a case line points at. */
export interface SpeciesRef {
  id: string;
  scientific_name: string;
  /** Contract-optional; the server always emits the list (empty when none). */
  common_names?: string[];
  cites_appendix?: string | null;
}

/** Contract `ContractorRef`; `null` on a case renders UNKNOWN, never "none needed". */
export interface ContractorRef {
  id: string;
  name: string;
}

/** Contract `PointRef` (D-95): a case's representative monitoring point. */
export interface PointRef {
  id: string;
  name: string;
  lat: number;
  lon: number;
}

/** One species row of a multi-species case (D-63, contract `SpeciesLine`). */
export interface CaseSpeciesLine {
  id: string;
  species: SpeciesRef;
  expected_volume_m3: number | null;
  acquired_volume_m3: number | null;
  unit: string;
  mode: Mode;
  created_at: string;
}

/** Contract `SpeciesLineCreate` — one line of a manual case creation. */
export interface SpeciesLineCreate {
  species_id: string;
  expected_volume_m3?: number | null;
}

/** Contract `SpeciesLineCloseInput` — one line of the close transition. */
export interface SpeciesLineCloseInput {
  id: string;
  acquired_volume_m3: number;
}

export interface CaseRecord {
  id: string;
  /** Internal dedup identity (D-81). Never the primary display label. */
  case_key?: string;
  /** D-81 short display reference, e.g. `AMZ-MAH-0001`. */
  reference: string;
  status: OpportunityStatus;
  region_id: string;
  owner_id: string | null;
  priority_score: number;
  priority_components: PriorityComponents | null;
  confidence: number;
  human_severity_override: 'LOW' | 'MEDIUM' | 'HIGH' | 'EXTREME' | null;
  human_severity_override_raw: string | null;
  severity_override_reason: string | null;
  severity_override_by: string | null;
  severity_override_at: string | null;
  acquired_volume_m3: number | null;
  effort_hours: number | null;
  closed_at: string | null;
  closure_reason: string | null;
  /**
   * Derived read-model group (D-91, contract `CaseOutcome`), returned on every
   * read and never stored. `ONGOING` = OPEN/IN_PROGRESS/IN_TRANSPORT;
   * `SUCCESS` = CLOSED with an acquired volume > 0; `FAILED` = FAILED or a
   * CLOSED case with 0/null. The UI renders this value and **never** re-derives
   * it from `status`.
   */
  outcome: CaseOutcome;
  /** Multi-species itemisation (D-63). Always present, empty when none. */
  species_lines: CaseSpeciesLine[];
  /** Awarded contractor (D-64); `null` renders UNKNOWN. */
  awarded_contractor: ContractorRef | null;
  /** Representative point (D-95); `null` means the location is UNKNOWN. */
  point: PointRef | null;
  version: number;
  mode: Mode;
  /** Not part of the frozen Case schema; accepted when a backend supplies it. */
  created_at?: string | null;
  updated_at?: string | null;
}

export interface RegionCaseListResponse {
  region: { id: string; code: string; name: string };
  count: number;
  items: CaseRecord[];
}

export function getRegionCases(
  regionId: string,
  options: { status?: OpportunityStatus | OpportunityStatus[]; mode?: Mode } = {},
): Promise<RegionCaseListResponse> {
  const mode = options.mode ?? 'LIVE';
  const params = new URLSearchParams({ mode });
  for (const status of normalizeStatuses(options.status)) {
    params.append('status', status);
  }
  return request<RegionCaseListResponse>(
    `/regions/${encodeURIComponent(regionId)}/cases?${params.toString()}`,
  );
}

function normalizeStatuses(
  status: OpportunityStatus | OpportunityStatus[] | undefined,
): OpportunityStatus[] {
  if (status === undefined) return [];
  return Array.isArray(status) ? status : [status];
}

/**
 * POST /cases — the only manual-case path (ADR-0018 §6.3, contract §5).
 *
 * The payload is exactly the frozen manual shape. The server derives the
 * alert relationship (`OFFICIAL_CONTEXT` for an overlay, `TRIGGER` for a
 * national warning); the client never sends a relationship, priority,
 * eligibility, compliance or owner field. LIVE only.
 */
export interface ManualCaseRequest {
  region_id: string;
  alert_id?: string;
  /** Optional representative point in the case region/mode (D-95). */
  point_id?: string | null;
  reason: string;
  /** Optional multi-species itemisation (D-63); 1…20 when present. */
  species_lines?: SpeciesLineCreate[];
}

export function createManualCase(body: ManualCaseRequest): Promise<CaseRecord> {
  return request<CaseRecord>('/cases', { method: 'POST', body });
}

export type CaseQueueSort = 'priority_desc' | 'created_desc' | 'age_desc';

export interface CaseQueueQuery {
  mode?: Mode;
  /** Empty/omitted means every status; repeated values are OR-ed. */
  status?: OpportunityStatus | OpportunityStatus[];
  owner_id?: string;
  priority_min?: number;
  priority_max?: number;
  sort?: CaseQueueSort;
  /** Derived outcome group (D-64); the server applies the filter. */
  outcome_group?: OutcomeGroup;
  /** ISO-8601 instants with an explicit UTC offset (the API rejects naive). */
  created_after?: string;
  created_before?: string;
}

/**
 * GET /regions/{region_id}/cases — the region work queue.
 *
 * Every filter is server-side, `priority_min`/`priority_max` are inclusive and
 * `created_after` is inclusive while `created_before` is exclusive. The
 * response `count` is the number of rows in this response, not a global total.
 */
export function getRegionCaseQueue(
  regionId: string,
  query: CaseQueueQuery = {},
): Promise<RegionCaseListResponse> {
  const params = new URLSearchParams();
  params.set('mode', query.mode ?? 'LIVE');
  for (const status of normalizeStatuses(query.status)) {
    params.append('status', status);
  }
  if (query.owner_id) params.set('owner_id', query.owner_id);
  if (query.priority_min !== undefined) {
    params.set('priority_min', String(query.priority_min));
  }
  if (query.priority_max !== undefined) {
    params.set('priority_max', String(query.priority_max));
  }
  if (query.sort) params.set('sort', query.sort);
  if (query.outcome_group) params.set('outcome_group', query.outcome_group);
  if (query.created_after) params.set('created_after', query.created_after);
  if (query.created_before) params.set('created_before', query.created_before);
  return request<RegionCaseListResponse>(
    `/regions/${encodeURIComponent(regionId)}/cases?${params.toString()}`,
  );
}

export type CommunicationChannel = 'EMAIL' | 'PHONE' | 'SMS' | 'MEETING' | 'OTHER';
export type CommunicationDirection = 'INBOUND' | 'OUTBOUND';
export type ComplianceItemStatusValue = 'VALID' | 'MISSING' | 'EXPIRED' | 'UNKNOWN';
export type ComplianceDecisionValue = 'PENDING' | 'PASSED' | 'BLOCKED' | 'REJECTED';
export type SeverityOverrideLevel = 'LOW' | 'MEDIUM' | 'HIGH' | 'EXTREME';

/** One logged communication (`CommunicationOut`); never sent by the browser. */
export interface CaseCommunication {
  id: string;
  opportunity_id: string;
  contractor_id: string | null;
  channel: CommunicationChannel;
  direction: CommunicationDirection;
  occurred_at: string;
  summary: string;
  body: string | null;
  created_by: string;
  created_at: string;
}

/** Evidence metadata only (`DocumentOut`). There is no download route. */
export interface CaseDocument {
  id: string;
  opportunity_id: string;
  document_type: string;
  original_filename: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  sensitivity: 'INTERNAL';
  version: number;
  note: string | null;
  uploaded_by: string;
  uploaded_at: string;
}

export interface ComplianceChecklistEntry {
  code: string;
  label: string;
}

/**
 * The v1 checklist definition returned on the case detail (D-49). The
 * core/advisory split is read from the API; the UI never hard-codes it.
 */
export interface ComplianceChecklist {
  version: string;
  core: ComplianceChecklistEntry[];
  advisory: ComplianceChecklistEntry[];
}

export interface ComplianceItemRecord {
  item: string;
  status: ComplianceItemStatusValue;
  evidence_document_id: string | null;
  note: string | null;
}

export interface AdvisoryWarningRecord {
  code: string;
  status: string;
}

/**
 * One compliance review (`ComplianceReviewOut`). `decision`, `core_missing`
 * and `advisory_warnings` are server-derived and displayed verbatim; the client
 * never recomputes the approval rule.
 */
export interface CaseComplianceReview {
  id: string;
  opportunity_id: string;
  checklist_version: string;
  items: ComplianceItemRecord[];
  decision: ComplianceDecisionValue;
  reviewer_id: string | null;
  created_at: string;
  core_missing: string[];
  advisory_warnings: AdvisoryWarningRecord[];
}

export interface LinkedAlert {
  id: string;
  provider: string;
  source_record_id: string | null;
  headline: string;
  alert_type: string;
  relationship: 'TRIGGER' | 'OFFICIAL_CONTEXT' | 'RELATED' | string;
  region_id: string | null;
}

/** `GET /cases/{id}` — the case plus evidence and linked ids. */
export interface CaseDetailResponse extends CaseRecord {
  communications: CaseCommunication[];
  documents: CaseDocument[];
  compliance_reviews: CaseComplianceReview[];
  compliance_checklist: ComplianceChecklist;
  linked_alerts?: LinkedAlert[];
  trigger_alert_ids: string[];
  /** D-98 confirmation, written once by `INPROGRESS -> IN_TRANSPORT`. */
  confirmation_reference: string | null;
  confirmed_at: string | null;
  contractor_ids: string[];
}

/**
 * GET /cases/{id}?mode=… — a supplied mode that does not match the case is
 * 404; an unknown id is 404, and an existing case outside the caller's region
 * scope is 403 (D-54).
 */
export function getCaseDetail(
  caseId: string,
  mode: Mode = 'LIVE',
): Promise<CaseDetailResponse> {
  return request<CaseDetailResponse>(
    `/cases/${encodeURIComponent(caseId)}?mode=${encodeURIComponent(mode)}`,
  );
}

export interface CaseTransitionRequest {
  to: OpportunityStatus;
  version: number;
  /** Mandatory on IN_TRANSPORT, FAILED and CLOSED; lives in the audit row. */
  reason?: string;
  /** `OPEN -> IN_PROGRESS` only; omitted assigns the acting user. */
  owner_id?: string;
  /** D-98, `IN_PROGRESS -> IN_TRANSPORT` only; absent on every other edge. */
  confirmation_reference?: string | null;
  /** D-98, `IN_PROGRESS -> IN_TRANSPORT` only (`YYYY-MM-DD`). */
  confirmed_at?: string | null;
  /** `IN_TRANSPORT -> CLOSED` only; strictly positive. */
  acquired_volume_m3?: number;
  /** `IN_TRANSPORT -> CLOSED` only. */
  effort_hours?: number;
  /** Close only: per-line acquired volumes; their sum must equal the total. */
  species_lines?: SpeciesLineCloseInput[];
}

/** POST /cases/{id}/transition — one matrix move; the server re-checks it all. */
export function createCaseTransition(
  caseId: string,
  body: CaseTransitionRequest,
): Promise<CaseRecord> {
  return request<CaseRecord>(
    `/cases/${encodeURIComponent(caseId)}/transition`,
    { method: 'POST', body },
  );
}

export interface SeverityOverrideRequest {
  human_severity_override: SeverityOverrideLevel;
  severity_override_reason: string;
  version: number;
}

/**
 * PUT /regions/{region_id}/cases/{case_id}/severity-override — audited override
 * (D-39). The raw provider label is read by the server, never sent by us.
 */
export function setCaseSeverityOverride(
  regionId: string,
  caseId: string,
  body: SeverityOverrideRequest,
  mode: Mode = 'LIVE',
): Promise<CaseRecord> {
  return request<CaseRecord>(
    `/regions/${encodeURIComponent(regionId)}/cases/${encodeURIComponent(caseId)}/severity-override?mode=${encodeURIComponent(mode)}`,
    { method: 'PUT', body },
  );
}

/**
 * DELETE /regions/{region_id}/cases/{case_id}/severity-override — clear the
 * override. The backend accepts an optional `version` guard; the UI sends it so
 * a stale clear cannot silently win.
 */
export function clearCaseSeverityOverride(
  regionId: string,
  caseId: string,
  options: { mode?: Mode; version?: number; reason?: string } = {},
): Promise<CaseRecord> {
  const params = new URLSearchParams();
  params.set('mode', options.mode ?? 'LIVE');
  if (options.version !== undefined) params.set('version', String(options.version));
  if (options.reason) params.set('reason', options.reason);
  return request<CaseRecord>(
    `/regions/${encodeURIComponent(regionId)}/cases/${encodeURIComponent(caseId)}/severity-override?${params.toString()}`,
    { method: 'DELETE' },
  );
}

export type CaseMetricField = 'acquired_volume_m3' | 'effort_hours';

export interface MetricAdjustmentRequest {
  field: CaseMetricField;
  value: number;
  reason: string;
  version: number;
}

/** POST /regions/{region_id}/cases/{case_id}/metric-adjustment (manager, D-40). */
export function adjustCaseMetric(
  regionId: string,
  caseId: string,
  body: MetricAdjustmentRequest,
  mode: Mode = 'LIVE',
): Promise<CaseRecord> {
  return request<CaseRecord>(
    `/regions/${encodeURIComponent(regionId)}/cases/${encodeURIComponent(caseId)}/metric-adjustment?mode=${encodeURIComponent(mode)}`,
    { method: 'POST', body },
  );
}

export interface CommunicationCreateRequest {
  channel: CommunicationChannel;
  direction: CommunicationDirection;
  occurred_at: string;
  summary: string;
  body?: string;
  contractor_id?: string;
  version: number;
}

/** POST /cases/{id}/communications — append-only manual log; never sends. */
export function addCaseCommunication(
  caseId: string,
  body: CommunicationCreateRequest,
): Promise<CaseCommunication> {
  return request<CaseCommunication>(
    `/cases/${encodeURIComponent(caseId)}/communications`,
    { method: 'POST', body },
  );
}

export interface ComplianceItemInput {
  item: string;
  status: ComplianceItemStatusValue;
  evidence_document_id?: string;
  note?: string;
}

export interface ComplianceReviewRequest {
  checklist_version: string;
  items: ComplianceItemInput[];
  version: number;
}

/** POST /cases/{id}/compliance — append-only review; decision is server-computed. */
export function submitCaseCompliance(
  caseId: string,
  body: ComplianceReviewRequest,
): Promise<CaseComplianceReview> {
  return request<CaseComplianceReview>(
    `/cases/${encodeURIComponent(caseId)}/compliance`,
    { method: 'POST', body },
  );
}

export interface CaseDocumentUpload {
  file: File;
  documentType: string;
  note?: string;
  version: number;
}

/**
 * POST /cases/{id}/documents — private multipart evidence upload.
 *
 * The browser sets the multipart boundary; the case `version` token, document
 * type and optional note travel as form fields. Only metadata comes back.
 */
export function uploadCaseDocument(
  caseId: string,
  upload: CaseDocumentUpload,
): Promise<CaseDocument> {
  const form = new FormData();
  form.append('file', upload.file);
  form.append('document_type', upload.documentType);
  form.append('version', String(upload.version));
  const note = upload.note?.trim();
  if (note) form.append('note', note);
  return requestMultipart<CaseDocument>(
    `/cases/${encodeURIComponent(caseId)}/documents`,
    form,
  );
}
