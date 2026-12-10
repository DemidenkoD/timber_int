/**
 * Typed client for the admin user surface (`/admin/users`, D-65).
 *
 * Contract (`docs/contracts/openapi.yaml`):
 *   GET   /admin/users            — paged account list (admin only)
 *   POST  /admin/users            — create an account, 201 returns `UserOut`
 *   PATCH /admin/users/{user_id}  — partial update of display name, state,
 *                                   roles, region scope and grants
 *
 * The admin-supplied initial password is `writeOnly`: it is sent in the create
 * body and never read back, stored client-side or rendered. There is no delete
 * operation and this module never issues one.
 *
 * Session handling is not duplicated here: `lib/jsonRequest.ts` reuses the
 * exported base URL, access-token accessor and `ApiError` from the shared
 * `lib/api.ts` client.
 */

import { requestJson } from '@/lib/jsonRequest';

/** Storage/API spelling of a role; lowercase and case-insensitive on read. */
export type UserRoleValue = 'admin' | 'specialist' | 'manager';

/** v0.2 grant vocabulary (D-65). `CASE_OPEN` is the only value. */
export type UserPermission = 'CASE_OPEN';

export const USER_ROLES: ReadonlyArray<{ value: UserRoleValue; label: string }> = [
  { value: 'admin', label: 'Admin' },
  { value: 'specialist', label: 'Specialist' },
  { value: 'manager', label: 'Manager' },
];

export const USER_PERMISSIONS: ReadonlyArray<{
  value: UserPermission;
  label: string;
  description: string;
}> = [
  {
    value: 'CASE_OPEN',
    label: 'CASE_OPEN',
    description:
      'Open acquisition cases in a permitted region. The grant never widens role or region scope.',
  },
];

/** An account as returned by the API; it has no password or hash. */
export interface AdminUser {
  id: string;
  username: string;
  display_name: string;
  roles: UserRoleValue[];
  region_ids: string[];
  region_codes: string[];
  active: boolean;
  /** Stored grants. A new account starts `[]` (read-only). */
  permissions: UserPermission[];
  /** Grants the account's roles actually allow; the server decides. */
  effective_permissions: UserPermission[];
  created_at: string;
  updated_at: string;
}

export interface AdminUserListResponse {
  count: number;
  total: number;
  page: number;
  page_size: number;
  items: AdminUser[];
}

export interface AdminUserListQuery {
  q?: string;
  active?: boolean;
  role?: UserRoleValue;
  page?: number;
  pageSize?: number;
}

export interface AdminUserCreate {
  username: string;
  display_name: string;
  /** Write-only. Never echoed, logged or included in an audit summary. */
  password: string;
  roles: UserRoleValue[];
  /** LIVE region ids, or `["*"]` together with the admin role (D-47). */
  region_ids: string[];
  permissions?: UserPermission[];
}

export interface AdminUserUpdate {
  display_name?: string;
  active?: boolean;
  roles?: UserRoleValue[];
  region_ids?: string[];
  permissions?: UserPermission[];
}

function queryString(entries: ReadonlyArray<[string, string | number | undefined]>): string {
  const params = new URLSearchParams();
  for (const [key, value] of entries) {
    if (value === undefined || value === '') continue;
    params.set(key, String(value));
  }
  const query = params.toString();
  return query ? `?${query}` : '';
}

/** `GET /admin/users`. Users are global, so no `mode` is sent. */
export function adminUsersPath(query: AdminUserListQuery = {}): string {
  return `/admin/users${queryString([
    ['q', query.q],
    ['active', query.active === undefined ? undefined : String(query.active)],
    ['role', query.role],
    ['page', query.page],
    ['page_size', query.pageSize],
  ])}`;
}

export function fetchAdminUsers(
  query: AdminUserListQuery = {},
  signal?: AbortSignal,
): Promise<AdminUserListResponse> {
  return requestJson<AdminUserListResponse>(adminUsersPath(query), {
    signal,
    fallbackMessage: 'The user directory could not be reached.',
  });
}

export function createAdminUser(input: AdminUserCreate): Promise<AdminUser> {
  return requestJson<AdminUser>('/admin/users', {
    method: 'POST',
    body: input,
    fallbackMessage: 'The account could not be created.',
  });
}

export function updateAdminUser(
  userId: string,
  patch: AdminUserUpdate,
): Promise<AdminUser> {
  return requestJson<AdminUser>(`/admin/users/${encodeURIComponent(userId)}`, {
    method: 'PATCH',
    body: patch,
    fallbackMessage: 'The account could not be updated.',
  });
}
