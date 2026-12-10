import { describe, expect, it } from 'vitest';
import {
  SEEDED_REGIONS,
  permittedRegions,
  regionCodesForUser,
  type RegionDefinition,
} from '@/lib/regions';

function codes(regions: RegionDefinition[]): string[] {
  return regions.map((region) => region.code);
}

const ALL_CODES = SEEDED_REGIONS.map((region) => region.code);

describe('permittedRegions', () => {
  it('fails closed when the scope is unknown', () => {
    expect(permittedRegions(undefined)).toEqual([]);
  });

  it('fails closed for an explicit empty scope', () => {
    expect(permittedRegions([])).toEqual([]);
  });

  it('returns only the explicitly permitted regions', () => {
    expect(codes(permittedRegions(['SAM-AMZ']))).toEqual(['SAM-AMZ']);
    expect(codes(permittedRegions(['SEA-ISL', 'SAM-AMZ']))).toEqual([
      'SAM-AMZ',
      'SEA-ISL',
    ]);
  });

  it('treats the backend unrestricted marker as every seeded region', () => {
    expect(codes(permittedRegions(['*']))).toEqual(ALL_CODES);
    // The backend strips surrounding whitespace before checking the marker.
    expect(codes(permittedRegions([' * ']))).toEqual(ALL_CODES);
    // Presence anywhere in the scope means unrestricted, as on the server.
    expect(codes(permittedRegions(['SAM-AMZ', '*']))).toEqual(ALL_CODES);
  });

  it('does not widen the scope for unknown region codes', () => {
    expect(permittedRegions(['NOT-A-REGION'])).toEqual([]);
    expect(codes(permittedRegions(['NOT-A-REGION', 'IND-WGH']))).toEqual(['IND-WGH']);
  });
});

describe('regionCodesForUser', () => {
  it('fails closed without a user or a scope', () => {
    expect(regionCodesForUser(null)).toEqual([]);
    expect(regionCodesForUser(undefined)).toEqual([]);
    expect(regionCodesForUser({})).toEqual([]);
  });

  it('prefers region_codes over the legacy regions field', () => {
    expect(
      regionCodesForUser({ region_codes: ['SAM-AMZ'], regions: ['IND-WGH'] }),
    ).toEqual(['SAM-AMZ']);
    expect(regionCodesForUser({ regions: ['IND-WGH'] })).toEqual(['IND-WGH']);
  });

  it('passes the unrestricted marker through to permittedRegions', () => {
    const scope = regionCodesForUser({ region_codes: ['*'] });
    expect(scope).toEqual(['*']);
    expect(codes(permittedRegions(scope))).toEqual(ALL_CODES);
  });
});
