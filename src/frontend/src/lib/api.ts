/**
 * Typed API client for the Timber Intelligence backend.
 *
 * Everything is same-origin by default (`/api/v1`) and sent with credentials so
 * the HttpOnly refresh cookie is included. The browser never contacts weather,
 * warning or AI providers directly and never receives provider keys.
 */

export type Mode = 'LIVE' | 'REPLAY';

export interface GeoJsonGeometry {
  type: string;
  coordinates?: unknown;
  [key: string]: unknown;
}

export interface RegionRecord {
  id: string;
  code: string;
  name: string;
  parent_id: string | null;
  active: boolean;
  /** Present on the region detail/list payload; nullable in the contract. */
  level?: string;
  timezone?: string;
  mode?: Mode;
  geometry?: GeoJsonGeometry | null;
  geometry_note?: string;
  geometry_is_approximation?: boolean;
  centroid?: { lon: number; lat: number };
  bbox?: number[];
}

/**
 * Authenticated operator as returned by `/auth/login`, `/auth/refresh` and
 * `/auth/me`. The backend has no `email` and no single `role`: an operator can
 * hold several roles and their region scope is server-assigned (D-24).
 */
export interface User {
  id: string;
  username: string;
  display_name: string;
  roles: string[];
  region_ids: string[];
  /** Region codes the caller may access. An empty array means no access. */
  region_codes: string[];
  /**
   * Stored per-user grants (D-65). Defaults to `[]`, which is read-only.
   * The server re-reads the row on every request and never trusts a claim.
   */
  permissions?: string[];
  /**
   * Grants the account's roles actually allow. Case creation needs the
   * `CASE_OPEN` grant *and* an operational role; UI hiding is never the
   * authorization, `POST /cases` enforces both.
   */
  effective_permissions?: string[];
  active: boolean;
}

export interface AuthResponse {
  access_token: string;
  token_type?: string;
  expires_in?: number;
  user?: User;
}

export interface HealthStatus {
  status?: string;
  [key: string]: unknown;
}

export interface ProblemBody {
  code?: string;
  message?: string;
  request_id?: string;
  detail?: unknown;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string;
  readonly retryAfterSeconds?: number;

  constructor(params: {
    status: number;
    code: string;
    message: string;
    requestId: string;
    retryAfterSeconds?: number;
  }) {
    super(params.message);
    this.name = 'ApiError';
    this.status = params.status;
    this.code = params.code;
    this.requestId = params.requestId;
    if (params.retryAfterSeconds !== undefined) {
      this.retryAfterSeconds = params.retryAfterSeconds;
    }
  }
}

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? '/api/v1'
).replace(/\/+$/, '');

const DEFAULT_TIMEOUT_MS = 15_000;

let accessToken: string | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

type UnauthorizedListener = () => void;
const unauthorizedListeners = new Set<UnauthorizedListener>();

/** Subscribe to 401 responses from authenticated endpoints. Returns unsubscribe. */
export function onUnauthorized(listener: UnauthorizedListener): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

function emitUnauthorized(): void {
  for (const listener of unauthorizedListeners) listener();
}

function newRequestId(): string {
  const cryptoRef = globalThis.crypto;
  if (cryptoRef && typeof cryptoRef.randomUUID === 'function') {
    return cryptoRef.randomUUID();
  }
  return `req-${Date.now().toString(36)}-${Math.random().toString(16).slice(2)}`;
}

function parseRetryAfter(value: string | null): number | undefined {
  if (!value) return undefined;
  const seconds = Number.parseInt(value, 10);
  if (Number.isFinite(seconds) && seconds >= 0) return seconds;
  const date = Date.parse(value);
  if (!Number.isNaN(date)) {
    return Math.max(0, Math.ceil((date - Date.now()) / 1000));
  }
  return undefined;
}

async function readBody(response: Response): Promise<unknown> {
  if (response.status === 204) return undefined;
  const contentType = response.headers.get('content-type') ?? '';
  if (contentType.includes('application/json')) {
    try {
      return (await response.json()) as unknown;
    } catch {
      return undefined;
    }
  }
  try {
    return await response.text();
  } catch {
    return undefined;
  }
}

function problemFromBody(
  body: unknown,
  status: number,
  fallbackRequestId: string,
): ApiError {
  const problem: ProblemBody =
    body !== null && typeof body === 'object' ? (body as ProblemBody) : {};

  let message = problem.message;
  if (!message && typeof body === 'string' && body.trim().length > 0) {
    message = body.trim().slice(0, 300);
  }
  if (!message) {
    message =
      status === 401
        ? 'Your session is not valid. Sign in again.'
        : status === 403
          ? 'You do not have access to this resource.'
          : status === 404
            ? 'The requested resource was not found.'
            : status === 429
              ? 'Too many requests. Try again shortly.'
              : status >= 500
                ? 'The service is temporarily unavailable.'
                : 'The request could not be completed.';
  }

  return new ApiError({
    status,
    code: problem.code ?? `http_${status}`,
    message,
    requestId: problem.request_id ?? fallbackRequestId,
  });
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  auth?: boolean;
  timeoutMs?: number;
  headers?: Record<string, string>;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const {
    method = 'GET',
    body,
    auth = true,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    headers = {},
  } = options;

  const requestId = newRequestId();
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);

  const finalHeaders: Record<string, string> = {
    Accept: 'application/json',
    'X-Request-ID': requestId,
    ...headers,
  };
  if (body !== undefined) finalHeaders['Content-Type'] = 'application/json';
  if (auth && accessToken) {
    finalHeaders.Authorization = `Bearer ${accessToken}`;
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers: finalHeaders,
      credentials: 'include',
      signal: controller.signal,
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    });
  } catch (error) {
    const aborted =
      error instanceof DOMException && error.name === 'AbortError';
    throw new ApiError({
      status: 0,
      code: aborted ? 'timeout' : 'network_error',
      message: aborted
        ? 'The service did not respond in time.'
        : 'The service could not be reached. Check your connection and try again.',
      requestId,
    });
  } finally {
    clearTimeout(timeout);
  }

  const responseRequestId =
    response.headers.get('x-request-id') ?? requestId;

  if (!response.ok) {
    const error = problemFromBody(
      await readBody(response),
      response.status,
      responseRequestId,
    );
    const retryAfter = parseRetryAfter(response.headers.get('retry-after'));
    const failure =
      retryAfter === undefined
        ? error
        : new ApiError({
            status: error.status,
            code: error.code,
            message: error.message,
            requestId: error.requestId,
            retryAfterSeconds: retryAfter,
          });

    if (response.status === 401 && !path.startsWith('/auth/login') && !path.startsWith('/auth/refresh')) {
      emitUnauthorized();
    }
    throw failure;
  }

  const parsed = await readBody(response);
  if (parsed === undefined) return undefined as T;
  return parsed as T;
}

export interface LoginCredentials {
  username: string;
  password: string;
}

/** POST /auth/login — the refresh token is set as an HttpOnly cookie. */
export function login(credentials: LoginCredentials): Promise<AuthResponse> {
  return request<AuthResponse>('/auth/login', {
    method: 'POST',
    auth: false,
    body: credentials,
  });
}

/** POST /auth/refresh — restores a session from the HttpOnly refresh cookie. */
export function refreshSession(): Promise<AuthResponse> {
  return request<AuthResponse>('/auth/refresh', {
    method: 'POST',
    auth: false,
  });
}

/** POST /auth/logout — revokes the refresh token. */
export function logout(): Promise<void> {
  return request<void>('/auth/logout', { method: 'POST' });
}

/** GET /auth/me — current user and region scope. */
export async function getCurrentUser(): Promise<User> {
  const payload = await request<User | { user: User }>('/auth/me');
  if (payload && typeof payload === 'object' && 'user' in payload) {
    return payload.user;
  }
  return payload as User;
}

/** GET /health/live — process liveness. */
export function getHealthLive(): Promise<HealthStatus> {
  return request<HealthStatus>('/health/live', { auth: false });
}

/** GET /health/ready — dependency readiness. */
export function getHealthReady(): Promise<HealthStatus> {
  return request<HealthStatus>('/health/ready', { auth: false });
}

/** GET /health/integrations — provider and ingestion health. */
export function getHealthIntegrations(): Promise<HealthStatus> {
  return request<HealthStatus>('/health/integrations');
}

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

export type ScoreComponentKey =
  | 'SEVERITY'
  | 'URGENCY'
  | 'STOCK_GAP'
  | 'FRESHNESS';

export interface PriorityComponentInput {
  source_field: string;
  source_entity_type: 'WEATHER_ALERT' | 'STOCKPILE' | null;
  source_entity_id: string | null;
  raw: string | null;
  numeric: number | null;
  /** `RATIO` for the stock-gap component's unclamped `to_acquire / desired`. */
  unit: 'LABEL' | 'RATIO' | 'HOURS' | null;
}

export interface PriorityComponent {
  key: ScoreComponentKey;
  weight: number;
  input_present: boolean;
  normalised: number | null;
  input: PriorityComponentInput;
  reason_code: string | null;
  note?: string | null;
}

export interface MissingPriorityInput {
  component: ScoreComponentKey;
  reason_code: string;
  detail?: string;
}

export interface PriorityWeights {
  severity: number;
  urgency: number;
  /** The stock-gap slot; same default weight (0.250) as the retired v0.2 slot. */
  stock_gap: number;
  freshness: number;
  sum: number;
}

export type ScoreState = 'COMPUTED' | 'PARTIAL' | 'UNKNOWN';

export interface PriorityComponents {
  /** Frozen v0.3 formula; stored `priority-v1` blobs are reset to unscored. */
  formula_version: 'priority-v2';
  weights_version: number;
  weights_source: 'TABLE' | 'DEFAULT_CONSTANT';
  computed_at: string;
  score_state: ScoreState;
  components: PriorityComponent[];
  weights: PriorityWeights;
  weighted_total: number;
  score: number;
  confidence: number;
  severity_level: 'LOW' | 'MEDIUM' | 'HIGH' | 'EXTREME' | null;
  severity_label: string | null;
  source_alert_id: string | null;
  source_alert_relationship: string | null;
  source_stockpile_id: string | null;
  missing_inputs: MissingPriorityInput[];
  rationale: string;
}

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

/* ----------------------------- notifications ----------------------------- */

export type NotificationType =
  | 'ALERT_NEW'
  | 'ALERT_UPDATED'
  | 'CASE_ASSIGNED'
  | 'APPROVAL_REQUEST'
  | 'STALE_DATA'
  | 'DEADLINE';

export type NotificationCategory =
  | 'ALERTS'
  | 'CASES'
  | 'APPROVALS'
  | 'DATA_HEALTH'
  | 'DEADLINES';

export type NotificationEntityType =
  | 'WEATHER_ALERT'
  | 'ACQUISITION_OPPORTUNITY'
  | 'REGION'
  /**
   * Accepted defensively for a legacy/forward row. v0.3 stockpile edits emit no
   * notification, so the server enum omits it; the UI resolves it to the global
   * stockpile rather than rendering a broken link.
   */
  | 'STOCKPILE';

export interface NotificationRecord {
  id: string;
  type: NotificationType;
  category: NotificationCategory;
  entity_type: NotificationEntityType;
  entity_id: string;
  read_at: string | null;
  created_at: string;
  mode: Mode;
  unread: boolean;
}

export interface NotificationList {
  count: number;
  total: number;
  page: number;
  page_size: number;
  unread_total: number;
  items: NotificationRecord[];
}

export interface NotificationReadAll {
  updated: number;
  unread_total: number;
  read_at: string;
}

export function getNotifications(
  options: {
    unreadOnly?: boolean;
    page?: number;
    pageSize?: number;
    mode?: Mode;
  } = {},
): Promise<NotificationList> {
  const params = new URLSearchParams();
  params.set('mode', options.mode ?? 'LIVE');
  if (options.unreadOnly) params.set('unread_only', 'true');
  if (options.page !== undefined) params.set('page', String(options.page));
  if (options.pageSize !== undefined) {
    params.set('page_size', String(options.pageSize));
  }
  return request<NotificationList>(`/notifications?${params.toString()}`);
}

/** POST /notifications/{notification_id}/read — own rows only. */
export function markNotificationRead(
  notificationId: string,
  mode: Mode = 'LIVE',
): Promise<NotificationRecord> {
  return request<NotificationRecord>(
    `/notifications/${encodeURIComponent(notificationId)}/read?mode=${mode}`,
    { method: 'POST' },
  );
}

/** POST /notifications/read-all — marks every unread own row in the mode. */
export function markAllNotificationsRead(
  mode: Mode = 'LIVE',
): Promise<NotificationReadAll> {
  return request<NotificationReadAll>(`/notifications/read-all?mode=${mode}`, {
    method: 'POST',
  });
}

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

/* ------------------------------------------------------------------------- *
 * Admin reads and export (T1-17b, P1-15/P1-17).
 *
 * These shapes mirror the committed backend exactly:
 * `app/audit/schemas.py` (audit, integration health),
 * `app/rules/schemas.py` (thresholds), `app/priority/schemas.py` (weights) and
 * `app/export/schemas.py` (case export). Nothing here contacts a provider and
 * the access token never appears in a URL.
 * ------------------------------------------------------------------------- */

export type ActorType = 'USER' | 'SYSTEM' | 'AI';

export interface AuditRow {
  id: string;
  created_at: string;
  actor_type: ActorType;
  actor_id: string | null;
  actor_username: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  before: unknown | null;
  after: unknown | null;
  request_id: string;
  mode: Mode;
  region_id: string | null;
}

/**
 * `count` is the number of rows in *this page* (`items.length`), not the total
 * number of matching rows. `next_offset` is the only paging cursor.
 */
export interface AuditPage {
  generated_at: string;
  count: number;
  next_offset: number | null;
  items: AuditRow[];
}

export interface AuditQuery {
  action?: string;
  actor_type?: ActorType;
  actor_id?: string;
  entity_type?: string;
  entity_id?: string;
  mode?: Mode;
  since?: string;
  until?: string;
  region_id?: string;
  limit?: number;
  offset?: number;
}

function appendQueryValue(
  params: URLSearchParams,
  key: string,
  value: string | number | null | undefined,
): void {
  if (value === null || value === undefined) return;
  if (typeof value === 'string' && value.trim().length === 0) return;
  params.set(key, typeof value === 'string' ? value : String(value));
}

/**
 * GET /admin/audit — one namespace-scoped page. `mode` defaults to LIVE and
 * there is no "both namespaces" value (C-04, D-35).
 */
export function getAudit(query: AuditQuery = {}): Promise<AuditPage> {
  const params = new URLSearchParams();
  params.set('mode', query.mode ?? 'LIVE');
  appendQueryValue(params, 'action', query.action);
  appendQueryValue(params, 'actor_type', query.actor_type);
  appendQueryValue(params, 'actor_id', query.actor_id);
  appendQueryValue(params, 'entity_type', query.entity_type);
  appendQueryValue(params, 'entity_id', query.entity_id);
  appendQueryValue(params, 'since', query.since);
  appendQueryValue(params, 'until', query.until);
  appendQueryValue(params, 'region_id', query.region_id);
  appendQueryValue(params, 'limit', query.limit);
  appendQueryValue(params, 'offset', query.offset);
  return request<AuditPage>(`/admin/audit?${params.toString()}`);
}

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

export interface PriorityWeightsVersion {
  id: string;
  mode: Mode;
  version: number;
  weights: PriorityWeights;
  effective_from: string;
  created_by: string | null;
  created_at: string;
  note: string | null;
  active: boolean;
}

export interface PriorityWeightsState {
  mode: Mode;
  active: PriorityWeightsVersion | null;
  versions: PriorityWeightsVersion[];
  default_weights: PriorityWeights;
}

/** GET /admin/priority-weights — active version, history and in-code default. */
export function getPriorityWeights(
  mode: Mode = 'LIVE',
): Promise<PriorityWeightsState> {
  return request<PriorityWeightsState>(
    `/admin/priority-weights?mode=${encodeURIComponent(mode)}`,
  );
}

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
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;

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

/* ------------------------------------------------------------------------- *
 * Case workflow reads and mutations (T1-15c, P1-13, D-39, D-40, D-48, D-49).
 *
 * Shapes mirror the committed backend exactly:
 * `app/correlation/schemas.py` (queue, CaseOut), `app/workflow/schemas.py`
 * (CaseDetail, evidence) and the routers in `app/correlation/routes.py` and
 * `app/workflow/routes.py`. Nothing here contacts a provider; no document
 * bytes are fetched (Phase 1 has no download route).
 * ------------------------------------------------------------------------- */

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

async function requestMultipart<T>(path: string, form: FormData): Promise<T> {
  const requestId = newRequestId();
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);

  const headers: Record<string, string> = {
    Accept: 'application/json',
    'X-Request-ID': requestId,
  };
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: 'POST',
      headers,
      credentials: 'include',
      body: form,
      signal: controller.signal,
    });
  } catch (error) {
    const aborted =
      error instanceof DOMException && error.name === 'AbortError';
    throw new ApiError({
      status: 0,
      code: aborted ? 'timeout' : 'network_error',
      message: aborted
        ? 'The service did not respond in time.'
        : 'The service could not be reached. Check your connection and try again.',
      requestId,
    });
  } finally {
    clearTimeout(timeout);
  }

  const responseRequestId = response.headers.get('x-request-id') ?? requestId;
  if (!response.ok) {
    const failure = problemFromBody(
      await readBody(response),
      response.status,
      responseRequestId,
    );
    if (response.status === 401) emitUnauthorized();
    throw failure;
  }
  const parsed = await readBody(response);
  return parsed as T;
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
