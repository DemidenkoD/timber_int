import { describe, expect, it } from 'vitest';
import type {
  CaseRecord,
  InternalAlert,
  OfficialWarning,
  RegionRecord,
} from '@/lib/api';
import {
  APPROXIMATION_RING_RADIUS_KM,
  APPROXIMATION_RING_SEGMENTS,
  buildMapFeatures,
  formatPointLocation,
  groupFeatureCollections,
  type MapFeatureInput,
} from '@/map/features';
import {
  DEFAULT_LAYER_VISIBILITY,
  MAP_LAYER_DEFINITIONS,
  MAP_RENDER_LAYERS,
} from '@/map/layers';

const REGION: RegionRecord = {
  id: '11111111-1111-1111-1111-111111111111',
  code: 'SAM-AMZ',
  name: 'Amazon Basin',
  parent_id: null,
  active: true,
  centroid: { lon: -65, lat: -5 },
  bbox: [-70, -10, -60, 0],
  geometry_note: 'Operational approximation only.',
};

const POINT = {
  id: 'point-1',
  region_id: REGION.id,
  name: 'Manaus yard',
  lat: -3.1,
  lon: -60,
  timezone: 'America/Manaus',
  active: true,
  provider: 'open-meteo',
  last_fetched_at: '2026-12-06T09:00:00Z',
  valid_from: '2026-12-06T09:00:00Z',
  valid_to: '2026-12-09T09:00:00Z',
  freshness: 'FRESH' as const,
  data_state: 'PRESENT' as const,
};

function warning(overrides: Partial<OfficialWarning> = {}): OfficialWarning {
  return {
    id: 'warning-1',
    source: 'INMET',
    source_record_id: 'INMET-1',
    alert_kind: 'OFFICIAL',
    category: 'MET',
    alert_type: 'Flood',
    severity: 'Severe',
    urgency: null,
    certainty: null,
    headline: 'Flood warning near the Amazon basin',
    description: null,
    area_geojson: { type: 'Point', coordinates: [-66.243, 7.036] },
    geometry_type: 'Point',
    region_id: null,
    valid_from: '2026-12-06T00:00:00Z',
    hazard_class: 'FLOOD',
    impact_tier: 'IMPACTFUL',
    valid_to: null,
    fetched_at: '2026-12-06T09:00:00Z',
    status: 'ACTIVE',
    mode: 'LIVE',
    latest_version: 1,
    partial: false,
    stale: false,
    expiry_unknown: true,
    state: 'ACTIVE',
    attribution: 'INMET',
    ...overrides,
  };
}

function alert(overrides: Partial<InternalAlert> = {}): InternalAlert {
  return {
    id: 'alert-1',
    alert_type: 'WIND_GUST',
    severity: 'Severe',
    urgency: 'Immediate',
    certainty: 'Likely',
    status: 'ACTIVE',
    headline: 'Gust threshold exceeded at Manaus yard',
    description: 'Forecast gusts exceed the configured threshold.',
    point_id: POINT.id,
    point_name: 'Manaus yard',
    rule_id: 'rule-gust-01',
    threshold_id: 'threshold-1',
    threshold_version: 3,
    rule_facts: { wind_gust_kmh: 92 },
    hazard_class: 'WIND',
    impact_tier: 'IMPACTFUL',
    valid_from: '2026-12-06T08:00:00Z',
    valid_to: null,
    fetched_at: '2026-12-06T07:00:00Z',
    provider: 'open-meteo',
    source_record_id: null,
    ingestion_run_id: 'run-1',
    ...overrides,
  };
}

function caseRecord(
  id: string,
  overrides: Partial<CaseRecord> = {},
): CaseRecord {
  return {
    id,
    case_key: `CASE-${id.slice(0, 4)}`,
    reference: `AMZ-MAH-${id.slice(0, 4).toUpperCase()}`,
    status: 'OPEN',
    region_id: REGION.id,
    owner_id: 'user-1',
    priority_score: 50,
    priority_components: null,
    confidence: 0,
    human_severity_override: null,
    human_severity_override_raw: null,
    severity_override_reason: null,
    severity_override_by: null,
    severity_override_at: null,
    acquired_volume_m3: null,
    effort_hours: null,
    closed_at: null,
    closure_reason: null,
    outcome: 'ONGOING' as const,
    species_lines: [],
    awarded_contractor: null,
    point: null,
    version: 1,
    mode: 'LIVE' as const,
    ...overrides,
  };
}

function build(overrides: Partial<MapFeatureInput> = {}) {
  return buildMapFeatures({
    region: REGION,
    points: null,
    warnings: null,
    overlayEvents: null,
    alerts: null,
    cases: null,
    ...overrides,
  });
}

interface PolygonGeometry {
  type: string;
  coordinates: number[][][];
}

function asPolygon(geometry: unknown): PolygonGeometry {
  const value = geometry as PolygonGeometry;
  expect(['Polygon', 'MultiPolygon']).toContain(value.type);
  return value;
}

function boundsOf(geometry: PolygonGeometry) {
  const ring = geometry.coordinates[0]!;
  const lons = ring.map((point) => point[0]!);
  const lats = ring.map((point) => point[1]!);
  return {
    minLon: Math.min(...lons),
    maxLon: Math.max(...lons),
    minLat: Math.min(...lats),
    maxLat: Math.max(...lats),
  };
}

describe('workspace layer model (D-75, D-96)', () => {
  it('offers the three default layers plus the off-by-default historical layer', () => {
    expect(MAP_LAYER_DEFINITIONS.map((layer) => layer.id)).toEqual([
      'officialWarnings',
      'internalAlerts',
      'cases',
      'historicalCases',
    ]);
    expect(Object.keys(MAP_RENDER_LAYERS).sort()).toEqual([
      'cases',
      'historicalCases',
      'internalAlerts',
      'officialWarnings',
    ]);
    expect(Object.keys(DEFAULT_LAYER_VISIBILITY).sort()).toEqual([
      'cases',
      'historicalCases',
      'internalAlerts',
      'officialWarnings',
    ]);
    // D-96: terminal cases are never drawn by default.
    expect(DEFAULT_LAYER_VISIBILITY.historicalCases).toBe(false);
    expect(DEFAULT_LAYER_VISIBILITY.cases).toBe(true);
    // Region geometry, monitoring points, species presence and contractor
    // coverage are removed outright, not merely default-off.
    for (const removed of [
      'region',
      'points',
      'speciesPresence',
      'contractorCoverage',
    ]) {
      expect(MAP_LAYER_DEFINITIONS.some((layer) => layer.id === removed)).toBe(false);
      expect(removed in MAP_RENDER_LAYERS).toBe(false);
    }
  });

  it('renders no region polygon feature: the region only fits the camera', () => {
    const features = build({
      region: {
        ...REGION,
        geometry: {
          type: 'MultiPolygon',
          coordinates: [
            [
              [
                [-70, 0],
                [-60, 0],
                [-60, -10],
                [-70, -10],
                [-70, 0],
              ],
            ],
          ],
        },
      },
    });

    expect(features).toEqual([]);
  });

  it('never renders monitoring points as map features', () => {
    const features = build({ points: [POINT] });
    expect(features).toEqual([]);
  });
});

describe('buildMapFeatures — warning geometry', () => {
  it('draws a provider Point as a small labelled zone ring, never AREA UNKNOWN', () => {
    const features = build({ warnings: [warning()] });
    const feature = features.find((item) => item.id === 'warning-warning-1');

    expect(feature).toBeDefined();
    expect(feature!.kind).toBe('Official warning (approximate zone)');
    expect(feature!.areaUnknown).toBe(false);
    expect(feature!.approxZone).toBe(true);
    expect(feature!.zoneCenter).toEqual([-66.243, 7.036]);
    expect(feature!.zoneRadiusKm).toBe(APPROXIMATION_RING_RADIUS_KM);

    const polygon = asPolygon(feature!.geometry);
    expect(polygon.type).toBe('Polygon');
    // 14 segments, explicitly closed — never a fabricated provider polygon.
    expect(polygon.coordinates).toHaveLength(1);
    expect(polygon.coordinates[0]).toHaveLength(APPROXIMATION_RING_SEGMENTS + 1);
    expect(polygon.coordinates[0]![0]).toEqual(
      polygon.coordinates[0]![APPROXIMATION_RING_SEGMENTS],
    );

    // The ring encloses the provider point and stays small (≈ fixed radius).
    const bounds = boundsOf(polygon);
    expect(bounds.minLon).toBeLessThan(-66.243);
    expect(bounds.maxLon).toBeGreaterThan(-66.243);
    expect(bounds.minLat).toBeLessThan(7.036);
    expect(bounds.maxLat).toBeGreaterThan(7.036);
    expect(bounds.maxLon - bounds.minLon).toBeLessThan(0.5);
    expect(bounds.maxLat - bounds.minLat).toBeLessThan(0.5);

    expect(feature!.note).toMatch(/approximate 15 km zone ring/);
    expect(feature!.note).toMatch(/not an observed extent/);
    expect(feature!.note).not.toMatch(/AREA UNKNOWN/i);
    // The monitoring-point/point-issue wording never claims an observed area.
    expect(feature!.note).not.toMatch(/measured area/i);
  });

  it('draws provider area geometry unchanged, with no approximation flag', () => {
    const poly = {
      type: 'Polygon' as const,
      coordinates: [
        [
          [-66, -6],
          [-64, -6],
          [-64, -4],
          [-66, -4],
          [-66, -6],
        ],
      ],
    };
    const feature = build({
      warnings: [warning({ area_geojson: poly, geometry_type: 'Polygon' })],
    }).find((item) => item.id === 'warning-warning-1');

    expect(feature!.kind).toBe('Official warning area');
    expect(feature!.approxZone).toBeFalsy();
    expect(feature!.geometry).toEqual(poly);
    expect(feature!.note).toMatch(/provider area drawn as a zone/);
  });

  it('keeps the labelled region-level fallback only when geometry is null', () => {
    const features = build({ warnings: [warning({ area_geojson: null })] });
    const feature = features.find((item) => item.id === 'warning-warning-1');

    expect(feature!.kind).toBe('Official warning (AREA UNKNOWN)');
    expect(feature!.areaUnknown).toBe(true);
    expect(feature!.approxZone).toBeFalsy();
    expect(feature!.note).toMatch(/AREA UNKNOWN/);
    // D-100: the marker sits at the documented region centroid/bbox fallback —
    // never on an offset ring that would imply a location the payload does not
    // support, and never at the provider point.
    expect(feature!.geometry).toEqual({
      type: 'Point',
      coordinates: [-65, -5],
    });
    expect(feature!.geometry).not.toEqual({
      type: 'Point',
      coordinates: [-66.243, 7.036],
    });
    // A lone geometry-less warning is not presentation-grouped.
    expect(feature!.groupSize).toBeUndefined();
  });

  it('never invents a location for a provider point with unreadable coordinates', () => {
    const feature = build({
      warnings: [
        warning({
          area_geojson: { type: 'Point', coordinates: [] },
          geometry_type: 'Point',
        }),
      ],
    }).find((item) => item.id === 'warning-warning-1');

    // No zone ring is drawn at a convenient location: it stays a labelled
    // region-level marker instead.
    expect(feature!.kind).toBe('Official warning (AREA UNKNOWN)');
    expect(feature!.areaUnknown).toBe(true);
    expect(feature!.approxZone).toBeFalsy();
    expect(feature!.geometry?.type).toBe('Point');
    expect(feature!.note).toMatch(/coordinates could not be read/);
  });

  it('formats GeoJSON [lon, lat] as <lat>°N/S, <lon>°E/W', () => {
    expect(
      formatPointLocation({ type: 'Point', coordinates: [-66.243, 7.036] }),
    ).toBe('7.036°N, 66.243°W');
    expect(
      formatPointLocation({ type: 'Point', coordinates: [39.5, -6.5] }),
    ).toBe('6.500°S, 39.500°E');
    expect(formatPointLocation(null)).toBeNull();
  });

  it('labels an assigned disaster overlay as context, never an official warning', () => {
    const point = build({
      warnings: [
        warning({
          category: 'DISASTER_OVERLAY',
          source: 'GDACS',
          alert_type: 'Earthquake',
          region_id: REGION.id,
        }),
      ],
    }).find((item) => item.id === 'warning-warning-1');

    expect(point!.kind).toBe('Disaster overlay (assigned) · context');
    // The overlay point is still a zone ring, not a marker with a radius.
    expect(point!.geometry?.type).toBe('Polygon');
    expect(point!.approxZone).toBe(true);
    expect(point!.kind).not.toMatch(/Official warning/);

    const area = build({
      warnings: [
        warning({
          category: 'DISASTER_OVERLAY',
          region_id: REGION.id,
          area_geojson: {
            type: 'Polygon',
            coordinates: [
              [
                [-66, -6],
                [-64, -6],
                [-64, -4],
                [-66, -4],
                [-66, -6],
              ],
            ],
          },
          geometry_type: 'Polygon',
        }),
      ],
    }).find((item) => item.id === 'warning-warning-1');

    expect(area!.kind).toBe('Disaster overlay (assigned) · context');
    expect(area!.note).toMatch(/context only/);
    expect(area!.note).toMatch(/not an official meteorological warning/);
    expect(area!.note).toMatch(/not counted in national coverage/);
  });

  it('does not claim an assignment when an overlay only intersects the region', () => {
    const feature = build({
      warnings: [warning({ category: 'DISASTER_OVERLAY', region_id: null })],
    }).find((item) => item.id === 'warning-warning-1');

    expect(feature!.kind).toBe(
      'Disaster overlay (intersects this region) · context',
    );
  });
});

describe('D-100 AREA UNKNOWN grouping', () => {
  const CENTROID = { type: 'Point', coordinates: [-65, -5] };

  it('draws three geometry-less warnings as one counted marker at the region centroid', () => {
    const features = build({
      warnings: [
        warning({ id: 'a', headline: 'Warning A', severity: 'Minor', area_geojson: null }),
        warning({
          id: 'b',
          headline: 'Warning B',
          severity: 'Extreme',
          area_geojson: null,
        }),
        warning({
          id: 'c',
          headline: 'Warning C',
          severity: 'Moderate',
          area_geojson: null,
        }),
      ],
    });

    // No offset ring: every record shares the exact documented fallback point.
    for (const id of ['warning-a', 'warning-b', 'warning-c']) {
      expect(features.find((item) => item.id === id)!.geometry).toEqual(
        CENTROID,
      );
    }

    const collections = groupFeatureCollections(features, 'warning-b');
    const points = collections.officialWarnings.features.filter(
      (feature) => feature.geometry.type === 'Point',
    );
    expect(points).toHaveLength(1);

    const group = points[0]!;
    expect(group.id).toBe('warning-group-area-unknown');
    expect(group.geometry).toEqual(CENTROID);
    expect(group.properties.name).toBe('3 official warnings — AREA UNKNOWN');
    expect(group.properties.kind).toBe(
      'Official warning group (AREA UNKNOWN)',
    );
    expect(group.properties.area_unknown).toBe(true);
    expect(group.properties.group_count).toBe(3);
    expect(group.properties.member_ids).toEqual([
      'warning-a',
      'warning-b',
      'warning-c',
    ]);
    expect(group.properties.approx_zone).toBe(false);
    expect(group.properties.is_global_overlay).toBe(false);
    expect(group.properties.zone_radius_km).toBe(0);
    expect(group.properties.score_state).toBe('NONE');
    // Selecting any grouped member rings the one region-level marker.
    expect(group.properties.selected).toBe(true);

    for (const id of ['warning-a', 'warning-b', 'warning-c']) {
      const member = features.find((item) => item.id === id)!;
      expect(member.groupSize).toBe(3);
      expect(member.note).toMatch(/one of 3 grouped on one region-level marker/);
      // The original honesty wording is never removed.
      expect(member.note).toMatch(/no polygon was invented/);
    }
  });

  it('never marks the group selected when a non-member is selected', () => {
    const withPolygon = build({
      warnings: [
        warning({ id: 'a', area_geojson: null }),
        warning({ id: 'b', area_geojson: null }),
        warning({
          id: 'poly',
          area_geojson: {
            type: 'Polygon',
            coordinates: [
              [
                [-66, -6],
                [-64, -6],
                [-64, -4],
                [-66, -4],
                [-66, -6],
              ],
            ],
          },
        }),
      ],
    });
    const group = groupFeatureCollections(
      withPolygon,
      'warning-poly',
    ).officialWarnings.features.find(
      (feature) => feature.id === 'warning-group-area-unknown',
    )!;
    expect(group.properties.selected).toBe(false);
  });

  it('groups only geometry-less warnings; provider point and polygon stay individual', () => {
    const polygon = {
      type: 'Polygon' as const,
      coordinates: [
        [
          [-66, -6],
          [-64, -6],
          [-64, -4],
          [-66, -4],
          [-66, -6],
        ],
      ],
    };
    const features = build({
      warnings: [
        warning({ id: 'poly', area_geojson: polygon, geometry_type: 'Polygon' }),
        warning({
          id: 'provider-point',
          area_geojson: { type: 'Point', coordinates: [-66.243, 7.036] },
          geometry_type: 'Point',
        }),
        warning({ id: 'null-a', area_geojson: null }),
        warning({ id: 'null-b', area_geojson: null }),
      ],
    });

    const collections = groupFeatureCollections(features);
    expect(collections.officialWarnings.features.map((feature) => feature.id)).toEqual([
      'warning-poly',
      'warning-provider-point',
      'warning-group-area-unknown',
    ]);

    const polygonFeature = collections.officialWarnings.features.find(
      (feature) => feature.id === 'warning-poly',
    )!;
    expect(polygonFeature.geometry).toEqual(polygon);
    expect(polygonFeature.properties.area_unknown).toBe(false);
    expect(polygonFeature.properties.group_count).toBe(1);

    const pointFeature = collections.officialWarnings.features.find(
      (feature) => feature.id === 'warning-provider-point',
    )!;
    // A provider Point keeps its labelled approximation ring, never a marker.
    expect(pointFeature.geometry.type).toBe('Polygon');
    expect(pointFeature.properties.approx_zone).toBe(true);
    expect(pointFeature.properties.area_unknown).toBe(false);
    expect(pointFeature.properties.group_count).toBe(1);

    const members = features.filter((feature) => feature.areaUnknown === true);
    expect(members.map((feature) => feature.id)).toEqual([
      'warning-null-a',
      'warning-null-b',
    ]);
    for (const member of members) {
      expect(member.groupSize).toBe(2);
    }
    expect(
      features.find((feature) => feature.id === 'warning-provider-point')!
        .groupSize,
    ).toBeUndefined();
    expect(
      features.find((feature) => feature.id === 'warning-poly')!.groupSize,
    ).toBeUndefined();
  });

  it('keeps a lone geometry-less warning as warning-<id> with no count badge', () => {
    const collections = groupFeatureCollections(
      build({ warnings: [warning({ id: 'solo', area_geojson: null })] }),
    );
    const features = collections.officialWarnings.features;
    expect(features).toHaveLength(1);
    expect(features[0]!.id).toBe('warning-solo');
    expect(features[0]!.properties.group_count).toBe(1);
    expect(features[0]!.properties.group_lead_id).toBeUndefined();
    expect(features[0]!.properties.selected).toBe(false);
  });

  it('picks the highest severity class as the deterministic group lead', () => {
    const groupOf = (warnings: OfficialWarning[]) =>
      groupFeatureCollections(build({ warnings })).officialWarnings.features.find(
        (feature) => feature.id === 'warning-group-area-unknown',
      )!;

    const group = groupOf([
      warning({
        id: 'low',
        severity: 'Minor',
        area_geojson: null,
        stale: true,
      }),
      warning({ id: 'extreme', severity: 'Extreme', area_geojson: null }),
      warning({ id: 'high', severity: 'Severe', area_geojson: null }),
    ]);
    expect(group.properties.group_lead_id).toBe('warning-extreme');
    expect(group.properties.severity_class).toBe('EXTREME');
    expect(group.properties.severity).toBe('Extreme');
    // Freshness comes from the lead, not from a more stale member.
    expect(group.properties.freshness).toBe('FRESH');

    // Equal severity keeps the first record in input order as the lead.
    const tie = groupOf([
      warning({
        id: 'first',
        severity: 'Extreme',
        area_geojson: null,
        stale: true,
      }),
      warning({ id: 'second', severity: 'Extreme', area_geojson: null }),
    ]);
    expect(tie.properties.group_lead_id).toBe('warning-first');
    expect(tie.properties.freshness).toBe('STALE');
  });
});

describe('buildMapFeatures — internal alert zones', () => {
  it('draws an approximate zone around the sampled location and no point marker', () => {
    const features = build({ points: [POINT], alerts: [alert()] });
    const feature = features.find((item) => item.id === 'alert-alert-1');

    expect(feature).toBeDefined();
    expect(feature!.kind).toBe('Internal alert (approximate zone)');
    expect(feature!.approxZone).toBe(true);
    expect(feature!.zoneCenter).toEqual([-60, -3.1]);

    const polygon = asPolygon(feature!.geometry);
    expect(polygon.coordinates[0]).toHaveLength(APPROXIMATION_RING_SEGMENTS + 1);
    const bounds = boundsOf(polygon);
    expect(bounds.minLon).toBeLessThan(-60);
    expect(bounds.maxLon).toBeGreaterThan(-60);
    expect(bounds.minLat).toBeLessThan(-3.1);
    expect(bounds.maxLat).toBeGreaterThan(-3.1);
    expect(bounds.maxLon - bounds.minLon).toBeLessThan(0.5);

    // The sampled point itself is never a drawn feature.
    expect(
      features.some(
        (item) =>
          item.geometry?.type === 'Point' &&
          Array.isArray(item.geometry.coordinates) &&
          item.geometry.coordinates[0] === -60,
      ),
    ).toBe(false);
    expect(feature!.note).toMatch(/approximate 15 km zone/);
    expect(feature!.note).toMatch(/monitoring point is not drawn/);
    expect(feature!.note).toMatch(/no observed extent is claimed/);
  });

  it('keeps a labelled region-level marker when the monitoring point is missing', () => {
    const feature = build({ points: [], alerts: [alert()] }).find(
      (item) => item.id === 'alert-alert-1',
    );

    expect(feature!.kind).toBe('Internal alert (POINT UNKNOWN)');
    expect(feature!.geometry?.type).toBe('Point');
    expect(feature!.approxZone).toBeFalsy();
    expect(feature!.note).toMatch(/coordinates UNKNOWN/);
    expect(feature!.note).not.toMatch(/approximate 15 km zone/);
  });
});

describe('buildMapFeatures — case points (D-95)', () => {
  it('places a case on its representative point when the payload carries one', () => {
    const feature = build({
      cases: [
        caseRecord('pointed', {
          point: { id: 'point-9', name: 'Manaus yard', lat: -3.1, lon: -60 },
        }),
      ],
    }).find((item) => item.id === 'case-pointed');

    expect(feature!.layer).toBe('cases');
    expect(feature!.kind).toBe('Case · representative point');
    expect(feature!.geometry).toEqual({
      type: 'Point',
      coordinates: [-60, -3.1],
    });
    expect(feature!.locationUnknown).toBe(false);
    expect(feature!.note).toMatch(/representative point Manaus yard/);
    expect(feature!.note).toMatch(/3.100°S, 60.000°W/);
    expect(feature!.note).not.toMatch(/LOCATION UNKNOWN/);
  });

  it('labels the deterministic centroid fallback when point is null', () => {
    const features = build({
      cases: [caseRecord('aaaaaaaa'), caseRecord('bbbbbbbb')],
    });
    const points = features.filter((item) => item.layer === 'cases');

    expect(points).toHaveLength(2);
    for (const point of points) {
      expect(point.geometry?.type).toBe('Point');
      expect(point.kind).toBe('Case · location UNKNOWN (centroid fallback)');
      expect(point.locationUnknown).toBe(true);
      expect(point.note).toMatch(/LOCATION UNKNOWN — centroid fallback/);
      expect(point.note).toMatch(/not a real case location/);
    }
    expect(points[0]!.geometry).not.toEqual(points[1]!.geometry);
  });

  it('treats unreadable coordinates as UNKNOWN, never as a guessed point', () => {
    const feature = build({
      cases: [
        caseRecord('bad', {
          point: { id: 'point-x', name: 'Broken', lat: Number.NaN, lon: 200 },
        }),
      ],
    }).find((item) => item.id === 'case-bad');

    expect(feature!.locationUnknown).toBe(true);
    expect(feature!.geometry?.type).toBe('Point');
    expect(feature!.note).toMatch(/LOCATION UNKNOWN — centroid fallback/);
  });

  it('draws the historical layer separately and never duplicates an active id', () => {
    const shared = caseRecord('shared');
    const features = build({
      cases: [shared],
      historicalCases: [
        shared,
        caseRecord('failed', { status: 'FAILED', outcome: 'FAILED' }),
        caseRecord('closed', { status: 'CLOSED', outcome: 'SUCCESS' }),
      ],
    });

    const active = features.filter((item) => item.layer === 'cases');
    const historical = features.filter(
      (item) => item.layer === 'historicalCases',
    );
    expect(active.map((item) => item.id)).toEqual(['case-shared']);
    expect(historical.map((item) => item.id)).toEqual([
      'case-failed',
      'case-closed',
    ]);
    for (const row of historical) {
      expect(row.kind).toMatch(/^Historical case — failed \/ closed/);
      expect(row.priority).toMatch(/^Historical · /);
      expect(row.note).toMatch(/Never an active case/);
    }
    expect(historical[0]!.note).toMatch(/stored status FAILED/);
    expect(historical[0]!.note).toMatch(/derived outcome FAILED/);
    expect(historical[1]!.note).toMatch(/stored status CLOSED/);
    expect(historical[1]!.note).toMatch(/derived outcome SUCCESS/);
  });

  it('states a failed case-point read next to the fallback, not as "no point"', () => {
    const feature = build({
      cases: [caseRecord('aaaaaaaa')],
      casePointState: 'FAILED',
    }).find((item) => item.id === 'case-aaaaaaaa');

    expect(feature!.note).toMatch(/LOCATION UNKNOWN — centroid fallback/);
    expect(feature!.note).toMatch(/case-point read failed/);
    expect(feature!.note).toMatch(/not "no point"/);
  });
});

describe('buildMapFeatures — global overlay events', () => {
  it('appends unassigned overlay events after warnings as global context', () => {
    const overlayEvent = warning({
      id: 'overlay-1',
      category: 'DISASTER_OVERLAY',
      headline: 'Wildfire outside every operational region',
      area_geojson: { type: 'Point', coordinates: [39.5, 6.5] },
      region_id: null,
    });

    const features = build({
      warnings: [warning({ id: 'regional-1', region_id: REGION.id })],
      overlayEvents: [overlayEvent],
    });

    const ids = features.map((feature) => feature.id);
    expect(ids.indexOf('warning-regional-1')).toBeLessThan(
      ids.indexOf('overlay-overlay-1'),
    );

    const feature = features.find((item) => item.id === 'overlay-overlay-1');
    expect(feature!.kind).toBe('Global disaster overlay (unassigned)');
    expect(feature!.isGlobalOverlay).toBe(true);
    expect(feature!.areaUnknown).toBe(false);
    expect(feature!.geometry?.type).toBe('Polygon');
    expect(feature!.note).toMatch(/not an all-clear for this region/);
    expect(feature!.note).toMatch(/approximate 15 km zone ring/);
    expect(feature!.alertRegionId).toBeNull();
    expect(feature!.alertId).toBe('overlay-1');
  });

  it('never invents a marker for an overlay point with unreadable coordinates', () => {
    const features = build({
      overlayEvents: [
        warning({
          id: 'overlay-bad-point',
          area_geojson: { type: 'Point', coordinates: ['bad'] },
          geometry_type: 'Point',
        }),
      ],
    });

    expect(
      features.find((item) => item.id === 'overlay-overlay-bad-point'),
    ).toBeUndefined();
  });

  it('never invents a marker for an unplaced overlay event', () => {
    const features = build({
      overlayEvents: [
        warning({ id: 'unplaced-1', area_geojson: null, geometry_type: null }),
      ],
    });

    expect(features.find((item) => item.id === 'overlay-unplaced-1')).toBeUndefined();
  });
});

describe('groupFeatureCollections — zone properties', () => {
  it('carries area_unknown, approx_zone and is_global_overlay in the properties', () => {
    const collections = groupFeatureCollections(
      build({
        warnings: [warning({ id: 'regional-1', region_id: REGION.id })],
        overlayEvents: [warning({ id: 'overlay-1' })],
      }),
    );

    const point = collections.officialWarnings.features.find(
      (feature) => feature.id === 'warning-regional-1',
    );
    expect(point!.properties.area_unknown).toBe(false);
    expect(point!.properties.approx_zone).toBe(true);
    expect(point!.properties.zone_radius_km).toBe(APPROXIMATION_RING_RADIUS_KM);
    expect(point!.properties.is_global_overlay).toBe(false);

    const overlay = collections.officialWarnings.features.find(
      (feature) => feature.id === 'overlay-overlay-1',
    );
    expect(overlay!.properties.is_global_overlay).toBe(true);
    expect(overlay!.properties.area_unknown).toBe(false);
  });

  it('groups only the four point/zone layers and keeps polygons for alerts', () => {
    const collections = groupFeatureCollections(
      build({
        points: [POINT],
        alerts: [alert()],
        cases: [caseRecord('aaaaaaaa')],
        historicalCases: [caseRecord('bbbbbbbb', { status: 'CLOSED', outcome: 'SUCCESS' })],
      }),
    );

    expect(Object.keys(collections).sort()).toEqual([
      'cases',
      'historicalCases',
      'internalAlerts',
      'officialWarnings',
    ]);
    expect(collections.internalAlerts.features).toHaveLength(1);
    expect(collections.internalAlerts.features[0]!.geometry.type).toBe('Polygon');
    expect(collections.cases.features[0]!.geometry.type).toBe('Point');
    expect(collections.cases.features[0]!.properties.historical).toBe(false);
    expect(collections.historicalCases.features[0]!.geometry.type).toBe('Point');
    expect(collections.historicalCases.features[0]!.properties.historical).toBe(
      true,
    );
  });
});
