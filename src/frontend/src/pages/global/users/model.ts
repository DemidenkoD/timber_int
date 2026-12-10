/**
 * Pure helpers for the admin Users screen (T1-38, specs/08 §4.9, D-65).
 *
 * The screen edits display name, roles, region scope, `active` and the
 * `CASE_OPEN` grant. There is no delete and no password reset. The initial
 * password is write-only: it appears in exactly one create payload and never in
 * a rendered list, notice or summary.
 */

import type {
  AdminUser,
  AdminUserCreate,
  AdminUserUpdate,
  UserPermission,
  UserRoleValue,
} from '@/lib/apiUsers';
import { isAdminRole } from '@/components/layout/globalNav';

export interface CreateDraft {
  username: string;
  displayName: string;
  password: string;
  roles: UserRoleValue[];
  regionIds: string[];
  allRegions: boolean;
  permissions: UserPermission[];
}

export interface EditDraft {
  displayName: string;
  roles: UserRoleValue[];
  regionIds: string[];
  allRegions: boolean;
  permissions: UserPermission[];
  active: boolean;
}

export const EMPTY_CREATE_DRAFT: CreateDraft = {
  username: '',
  displayName: '',
  password: '',
  roles: [],
  regionIds: [],
  allRegions: false,
  permissions: [],
};

/**
 * The one create payload. `region_ids` is `["*"]` only when the admin role is
 * selected and "all regions" is chosen; otherwise the explicit LIVE ids are
 * sent. `permissions` defaults to `[]`, so a new account is read-only.
 */
export function createPayload(draft: CreateDraft): AdminUserCreate {
  const useAllRegions = draft.allRegions && draft.roles.includes('admin');
  return {
    username: draft.username.trim(),
    display_name: draft.displayName.trim(),
    password: draft.password,
    roles: draft.roles,
    region_ids: useAllRegions ? ['*'] : draft.regionIds,
    permissions: draft.permissions,
  };
}

/** The edit payload. It never contains a username, password or hash. */
export function updatePayload(draft: EditDraft): AdminUserUpdate {
  const useAllRegions = draft.allRegions && draft.roles.includes('admin');
  return {
    display_name: draft.displayName.trim(),
    roles: draft.roles,
    region_ids: useAllRegions ? ['*'] : draft.regionIds,
    permissions: draft.permissions,
    active: draft.active,
  };
}

export function editDraftFrom(user: AdminUser): EditDraft {
  const allRegions = user.region_ids.includes('*');
  return {
    displayName: user.display_name,
    roles: [...user.roles],
    regionIds: allRegions ? [] : [...user.region_ids],
    allRegions,
    permissions: [...user.permissions],
    active: user.active,
  };
}

export function isAdminUser(user: { roles: string[] } | null | undefined): boolean {
  // One predicate: reuse the global-navigation rule rather than a second copy.
  return isAdminRole(user?.roles);
}

/**
 * The create-success notice. It is derived from the created account, so a
 * granted `CASE_OPEN` is named and only an empty stored grant list is called
 * read-only. The initial password is never part of this string.
 */
export function accountCreatedNotice(user: AdminUser): string {
  const name = `@${user.username}`;
  if (user.permissions.length === 0) {
    return `Account ${name} created. It starts read-only; grants and region scope apply on the next request.`;
  }
  const grants = user.permissions.join(', ');
  const effective =
    user.effective_permissions.length === 0
      ? ' The current role does not make the grant effective.'
      : ` Effective now: ${user.effective_permissions.join(', ')}.`;
  return `Account ${name} created with ${grants}.${effective} Region scope applies on the next request.`;
}

export function rolesText(roles: readonly string[]): string {
  if (roles.length === 0) return 'No role';
  return roles.join(' · ');
}

export function regionScopeText(user: AdminUser): string {
  if (user.region_ids.includes('*')) return 'All regions';
  if (user.region_codes.length > 0) return user.region_codes.join(', ');
  if (user.region_ids.length > 0) return `${user.region_ids.length} region id(s)`;
  return 'No region scope';
}

export function permissionsText(permissions: readonly string[]): string {
  if (permissions.length === 0) return 'Read-only (no grant)';
  return permissions.join(', ');
}

export function toggleValue<T>(values: readonly T[], value: T): T[] {
  return values.includes(value)
    ? values.filter((item) => item !== value)
    : [...values, value];
}

export function sortUsers(users: readonly AdminUser[]): AdminUser[] {
  return [...users].sort((a, b) => a.username.localeCompare(b.username));
}
