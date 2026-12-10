/**
 * Seeded Phase 1 regions (P1-02). Names and scope notes are configuration,
 * not operational data: weather, warnings and cases must still render as
 * UNKNOWN until the API provides a sourced, fresh payload.
 */
export interface RegionDefinition {
  code: string;
  name: string;
  tabLabel: string;
  scopeNote: string;
}

export const SEEDED_REGIONS: readonly RegionDefinition[] = [
  {
    code: 'SAM-AMZ',
    name: 'Amazon',
    tabLabel: 'Amazon',
    scopeNote: 'Brazil, Peru, Colombia and Bolivia',
  },
  {
    code: 'LAT-GULF',
    name: 'Gulf',
    tabLabel: 'Gulf',
    scopeNote: 'Mexico (Gulf and southern Pacific), Guatemala, Belize and Honduras',
  },
  {
    code: 'IND-WGH',
    name: 'India',
    tabLabel: 'India',
    scopeNote: 'Western Ghats and Central India',
  },
  {
    code: 'CHN-YUN',
    name: 'China',
    tabLabel: 'China',
    scopeNote: 'Yunnan and Guangxi',
  },
  {
    code: 'SEA-ISL',
    name: 'SE Asia',
    tabLabel: 'SE Asia',
    scopeNote: 'Indonesia, Malaysia, Thailand and Vietnam',
  },
] as const;

export function findRegion(code: string | undefined): RegionDefinition | undefined {
  if (!code) return undefined;
  return SEEDED_REGIONS.find((region) => region.code === code);
}

/**
 * Marker stored in the backend `users.region_ids` for an unrestricted scope
 * (`app.auth.types.ALL_REGIONS`). The API normally resolves it to explicit
 * `region_codes`, but it is honoured here if it ever reaches the client.
 */
const UNRESTRICTED_SCOPE_MARKER = '*';

/**
 * Resolve the tabs a user may see.
 *
 * An explicit scope is authoritative, including an empty one. An unknown or
 * absent scope fails CLOSED: no data is not the same as access to everything
 * (constitution rule 5). The unrestricted marker is the only way to widen to
 * every seeded region, matching the backend's scope semantics.
 */
export function permittedRegions(regionCodes: string[] | undefined): RegionDefinition[] {
  if (!Array.isArray(regionCodes)) return [];

  const normalized = regionCodes
    .map((code) => code.trim())
    .filter((code) => code.length > 0);
  if (normalized.includes(UNRESTRICTED_SCOPE_MARKER)) {
    return [...SEEDED_REGIONS];
  }

  const allowed = new Set(normalized);
  return SEEDED_REGIONS.filter((region) => allowed.has(region.code));
}

/**
 * User region scope may arrive as `region_codes` or `regions`.
 *
 * A missing user or missing scope returns `[]` (no access), never `undefined`
 * with an implicit all-regions fallback.
 */
export function regionCodesForUser(user: {
  region_codes?: string[];
  regions?: string[];
} | null | undefined): string[] {
  if (!user) return [];
  if (Array.isArray(user.region_codes)) return user.region_codes;
  if (Array.isArray(user.regions)) return user.regions;
  return [];
}
