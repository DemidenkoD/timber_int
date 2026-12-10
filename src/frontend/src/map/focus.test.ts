import { describe, expect, it } from 'vitest';
import type { MapFeature } from '@/map/features';
import {
  cameraTargetForFeature,
  findFeatureByFocusParam,
  focusIdForInternalAlert,
  focusIdForOverlayEvent,
  focusIdForWarning,
  isAlarmFeature,
} from '@/map/focus';

function makeFeature(overrides: Partial<MapFeature> = {}): MapFeature {
  return {
    id: 'warning-1',
    layer: 'officialWarnings',
    kind: 'Official warning (point location)',
    name: 'Flood warning',
    time: 'Valid 2026-12-06 00:00 UTC → EXPIRY UNKNOWN',
    severity: 'Severe',
    source: 'INMET',
    freshness: 'FRESH',
    geometry: { type: 'Point', coordinates: [-60.5, -3.2] },
    ...overrides,
  };
}

describe('map/focus', () => {
  it('computes a point camera target with layer-appropriate zoom', () => {
    const standard = cameraTargetForFeature(makeFeature());
    expect(standard).toEqual({
      kind: 'point',
      center: [-60.5, -3.2],
      zoom: 7.5,
    });

    const areaUnknown = cameraTargetForFeature(
      makeFeature({ areaUnknown: true }),
    );
    expect(areaUnknown).toEqual({
      kind: 'point',
      center: [-60.5, -3.2],
      zoom: 6,
    });

    const overlay = cameraTargetForFeature(
      makeFeature({ isGlobalOverlay: true }),
    );
    expect(overlay).toEqual({
      kind: 'point',
      center: [-60.5, -3.2],
      zoom: 5.5,
    });
  });

  it('computes polygon and multipolygon bounding boxes', () => {
    const poly = cameraTargetForFeature(
      makeFeature({
        geometry: {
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
    );
    expect(poly).toEqual({
      kind: 'bounds',
      bounds: [
        [-66, -6],
        [-64, -4],
      ],
    });

    const degenerate = cameraTargetForFeature(
      makeFeature({
        geometry: {
          type: 'MultiPolygon',
          coordinates: [[[[10, 20], [10, 20], [10, 20]]]],
        },
      }),
    );
    expect(degenerate).toEqual({
      kind: 'point',
      center: [10, 20],
      zoom: 7,
    });
  });

  it('returns null when geometry is missing or malformed', () => {
    expect(cameraTargetForFeature(makeFeature({ geometry: null }))).toBeNull();
    expect(
      cameraTargetForFeature(
        makeFeature({ geometry: { type: 'Point', coordinates: ['bad'] } }),
      ),
    ).toBeNull();
  });

  it('resolves focus params by exact feature id, alertId, or prefixed id', () => {
    const internal = makeFeature({
      id: focusIdForInternalAlert('aaa-1'),
      layer: 'internalAlerts',
    });
    const warning = makeFeature({
      id: focusIdForWarning('bbb-2'),
      alertId: 'bbb-2',
    });
    const overlay = makeFeature({
      id: focusIdForOverlayEvent('ccc-3'),
      alertId: 'ccc-3',
      isGlobalOverlay: true,
    });
    const features = [internal, warning, overlay];

    expect(findFeatureByFocusParam(features, 'alert-aaa-1')).toBe(internal);
    expect(findFeatureByFocusParam(features, 'aaa-1')).toBe(internal);
    expect(findFeatureByFocusParam(features, 'bbb-2')).toBe(warning);
    expect(findFeatureByFocusParam(features, 'overlay-ccc-3')).toBe(overlay);
    expect(findFeatureByFocusParam(features, 'missing')).toBeNull();
    expect(findFeatureByFocusParam(features, null)).toBeNull();

    expect(isAlarmFeature(internal)).toBe(true);
    expect(isAlarmFeature(warning)).toBe(true);
    expect(
      isAlarmFeature(makeFeature({ id: 'case-1', layer: 'cases' })),
    ).toBe(false);
  });

  it('targets the centre of an approximate zone ring', () => {
    const target = cameraTargetForFeature(
      makeFeature({
        approxZone: true,
        zoneCenter: [-60, -3.1],
        geometry: {
          type: 'Polygon',
          coordinates: [
            [
              [-60.1, -3.2],
              [-59.9, -3.2],
              [-59.9, -3.0],
              [-60.1, -3.0],
              [-60.1, -3.2],
            ],
          ],
        },
      }),
    );
    expect(target).toEqual({ kind: 'point', center: [-60, -3.1], zoom: 8 });
  });

  it('resolves a focus param by stored case id', () => {
    const caseFeature = makeFeature({
      id: 'case-abc',
      layer: 'cases',
      caseId: 'abc',
    });
    expect(findFeatureByFocusParam([caseFeature], 'abc')).toBe(caseFeature);
  });
});
