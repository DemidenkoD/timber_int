/**
 * Shared contract vocabulary of the API client: the namespace mode, GeoJSON
 * geometry and the records every screen reads (regions, users, health).
 *
 * Split out of the former `lib/api.ts` monolith (T1-83). `lib/api.ts` still
 * re-exports every name here, so no importer changed.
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
