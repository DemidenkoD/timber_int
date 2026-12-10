/**
 * Global reporting navigation vocabulary.
 *
 * Global is the first destination of the one persistent switcher (D-73); its
 * sections live under `/global/*` and are local navigation inside the global
 * panel, not a second switcher. These helpers are shared by the shell (active
 * state, panel ids) and by the Overview links so a deep link always carries the
 * data mode with it.
 */

import type { Mode } from '@/lib/api';

export const GLOBAL_SECTIONS = [
  { id: 'overview', label: 'Overview' },
  { id: 'regions', label: 'Regions' },
  { id: 'cases', label: 'Cases' },
  // D-89: the old Orders report is the global stockpile, the one global writer.
  { id: 'stockpile', label: 'Stockpile' },
  { id: 'contractors', label: 'Contractors' },
] as const;

export type GlobalSection = (typeof GLOBAL_SECTIONS)[number]['id'];

export function isGlobalPath(pathname: string): boolean {
  return pathname === '/global' || pathname.startsWith('/global/');
}

/**
 * Resolve the active global section from the URL. `/global` maps to `overview`
 * because the index route immediately redirects there; an unknown section also
 * resolves to `overview` so the shell still labels the panel it renders. An
 * admin-only section (Users) resolves to its id even when the caller cannot see
 * the entry, so the shell can label the panel without inventing a section.
 */
export function globalSectionFromPath(pathname: string): GlobalSectionId | undefined {
  if (!isGlobalPath(pathname)) return undefined;
  const match = /^\/global(?:\/([^/]+))?/.exec(pathname);
  const segment = match?.[1];
  if (!segment) return 'overview';
  const reporting = GLOBAL_SECTIONS.find((section) => section.id === segment);
  if (reporting) return reporting.id;
  const admin = GLOBAL_ADMIN_SECTIONS.find((section) => section.id === segment);
  return admin?.id ?? 'overview';
}

export function modeFromSearch(search: string): Mode {
  return new URLSearchParams(search).get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
}

export function globalHref(section: GlobalSection, mode: Mode): string {
  const query = mode === 'REPLAY' ? '?mode=REPLAY' : '';
  return `/global/${section}${query}`;
}

/**
 * Administration entries in the global tab vocabulary (specs/08 §2/§4.9).
 *
 * Users is one screen with two entry points: the global panel's local
 * navigation (admins only) and Administration > Users. Both land on the
 * existing `/admin/users` route, which is why the entry carries its own href
 * instead of `/global/users`. The server remains the authority; hiding the
 * entry is convenience, not authorization.
 *
 * The panel renders from `globalNavLinks`, so this admin entry appears only
 * when the caller holds the admin role. `/global/users` is a deep-linkable
 * alias for the same screen.
 */
export const GLOBAL_ADMIN_SECTIONS = [
  { id: 'users', label: 'Users', href: '/admin/users', adminOnly: true },
] as const;

export type GlobalAdminSection = (typeof GLOBAL_ADMIN_SECTIONS)[number]['id'];

/** Every id the global band can show, including admin-only entries. */
export type GlobalSectionId = GlobalSection | GlobalAdminSection;

export interface GlobalNavLink {
  id: GlobalSectionId;
  label: string;
  href: string;
  adminOnly: boolean;
}

export function isAdminRole(roles: readonly string[] | undefined): boolean {
  if (!roles) return false;
  return roles.some((role) => role.toLowerCase() === 'admin');
}

/**
 * The stockpile is the one global writer in the reporting panel. UI visibility
 * only: the server enforces ADMIN/MANAGER on the PATCH and movement routes.
 */
export function hasStockpileWriteRole(
  roles: readonly string[] | undefined,
): boolean {
  if (!roles) return false;
  return roles.some((role) => {
    const normalized = role.toLowerCase();
    return normalized === 'admin' || normalized === 'manager';
  });
}

/**
 * The global destinations visible to a caller. Admin entries are appended only
 * for the admin role; the rendered `/admin/users` screen still enforces the
 * same gate and the API enforces it again.
 */
export function globalNavLinks(
  mode: Mode,
  roles: readonly string[] | undefined,
): GlobalNavLink[] {
  const links: GlobalNavLink[] = GLOBAL_SECTIONS.map((section) => ({
    id: section.id,
    label: section.label,
    href: globalHref(section.id, mode),
    adminOnly: false,
  }));
  if (isAdminRole(roles)) {
    for (const section of GLOBAL_ADMIN_SECTIONS) {
      links.push({
        id: section.id,
        label: section.label,
        href: section.href,
        adminOnly: section.adminOnly,
      });
    }
  }
  return links;
}

/**
 * Append explicit query parameters to a path. `undefined` values are dropped, so
 * a caller never emits `?tier=undefined`. An existing `mode` parameter is kept
 * only when no parameter object supplies one.
 */
export function withQuery(
  path: string,
  params: Record<string, string | number | undefined>,
): string {
  const [base, existing = ''] = path.split('?');
  const search = new URLSearchParams(existing);
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === '') continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `${base}?${query}` : (base ?? path);
}
