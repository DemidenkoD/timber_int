import { describe, expect, it } from 'vitest';
import type { OfficialWarning, RegionWarningsResponse } from '@/lib/api';
import { countOfficialWarnings } from '@/lib/format';

function warning(overrides: Partial<OfficialWarning> = {}): OfficialWarning {
  return {
    id: '33333333-3333-3333-3333-333333333333',
    source: 'INMET',
    source_record_id: 'INMET-1',
    alert_kind: 'OFFICIAL',
    category: 'MET',
    alert_type: 'Flood',
    severity: 'Severe',
    urgency: 'Immediate',
    certainty: 'Likely',
    headline: 'Flood warning for the Amazon basin',
    description: 'Rivers are rising.',
    area_geojson: null,
    geometry_type: null,
    region_id: null,
    hazard_class: 'FLOOD',
    impact_tier: 'IMPACTFUL',
    valid_from: '2026-12-06T00:00:00Z',
    valid_to: '2026-12-07T00:00:00Z',
    fetched_at: '2026-12-06T09:00:00Z',
    status: 'ACTIVE',
    mode: 'LIVE',
    latest_version: 1,
    partial: true,
    stale: false,
    expiry_unknown: false,
    state: 'ACTIVE',
    attribution: 'INMET',
    ...overrides,
  };
}

function response(
  warnings: OfficialWarning[],
  overrides: Partial<RegionWarningsResponse> = {},
): RegionWarningsResponse {
  return {
    region_id: '11111111-1111-1111-1111-111111111111',
    region_code: 'SAM-AMZ',
    mode: 'LIVE',
    generated_at: '2026-12-06T09:00:00Z',
    coverage_state: 'OK',
    coverage_banner: 'National coverage OK.',
    coverage: [],
    gaps: [],
    stale_after_minutes: 360,
    warnings,
    ...overrides,
  };
}

describe('countOfficialWarnings — overlay exclusion (contract §3.3)', () => {
  it('counts one national warning and excludes an assigned overlay event', () => {
    const result = countOfficialWarnings(
      response([
        warning(),
        warning({
          id: '44444444-4444-4444-4444-444444444444',
          source: 'GDACS',
          category: 'DISASTER_OVERLAY',
          alert_type: 'Earthquake',
          headline: 'Earthquake point event',
          area_geojson: { type: 'Point', coordinates: [-66.243, 7.036] },
          geometry_type: 'Point',
          region_id: '11111111-1111-1111-1111-111111111111',
          partial: false,
          status: 'UPDATED',
        }),
      ]),
    );

    expect(result.state).toBe('KNOWN');
    expect(result.value).toBe(1);
    expect(result.note).toContain('1 active national warning(s)');
    expect(result.note).toContain(
      '1 disaster-overlay event(s) are context and are not counted here.',
    );
  });

  it('shows zero national warnings when only overlay events are present, without hiding them', () => {
    const result = countOfficialWarnings(
      response([
        warning({
          id: '55555555-5555-5555-5555-555555555555',
          source: 'GDACS',
          category: 'DISASTER_OVERLAY',
          headline: 'Overlay-only event',
        }),
      ]),
    );

    expect(result.state).toBe('KNOWN');
    expect(result.value).toBe(0);
    expect(result.note).toContain('0 active national warning(s)');
    expect(result.note).toContain(
      '1 disaster-overlay event(s) are context and are not counted here.',
    );
  });

  it('never counts a cancelled/expired overlay in the overlay note', () => {
    const result = countOfficialWarnings(
      response([
        warning({
          id: '66666666-6666-6666-6666-666666666666',
          category: 'DISASTER_OVERLAY',
          status: 'EXPIRED',
        }),
      ]),
    );

    expect(result.value).toBe(0);
    expect(result.note).not.toContain('disaster-overlay event(s)');
  });
});
