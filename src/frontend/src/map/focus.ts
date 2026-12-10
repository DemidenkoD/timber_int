import type { GeoJsonGeometry } from '@/lib/api';
import type { MapFeature } from '@/map/features';

export type MapCameraTarget =
  | { kind: 'point'; center: [number, number]; zoom: number }
  | { kind: 'bounds'; bounds: [[number, number], [number, number]] };

export function focusIdForInternalAlert(id: string): string {
  return `alert-${id}`;
}

export function focusIdForWarning(id: string): string {
  return `warning-${id}`;
}

export function focusIdForOverlayEvent(id: string): string {
  return `overlay-${id}`;
}

export function isAlarmFeature(feature: Pick<MapFeature, 'layer'>): boolean {
  return (
    feature.layer === 'internalAlerts' || feature.layer === 'officialWarnings'
  );
}

function walkRingCoordinates(
  coords: unknown,
  visit: (lon: number, lat: number) => void,
): void {
  if (!Array.isArray(coords)) return;
  if (coords.length >= 2 && typeof coords[0] === 'number' && typeof coords[1] === 'number') {
    const lon = coords[0];
    const lat = coords[1];
    if (Number.isFinite(lon) && Number.isFinite(lat)) {
      visit(lon, lat);
    }
    return;
  }
  for (const child of coords) {
    walkRingCoordinates(child, visit);
  }
}

function geometryBounds(
  geometry: GeoJsonGeometry,
): [[number, number], [number, number]] | null {
  let minLon = Infinity;
  let minLat = Infinity;
  let maxLon = -Infinity;
  let maxLat = -Infinity;
  let count = 0;

  walkRingCoordinates(geometry.coordinates, (lon, lat) => {
    count += 1;
    if (lon < minLon) minLon = lon;
    if (lat < minLat) minLat = lat;
    if (lon > maxLon) maxLon = lon;
    if (lat > maxLat) maxLat = lat;
  });

  if (count === 0) return null;
  return [
    [minLon, minLat],
    [maxLon, maxLat],
  ];
}

export function cameraTargetForFeature(
  feature: Pick<
    MapFeature,
    'geometry' | 'areaUnknown' | 'isGlobalOverlay' | 'approxZone' | 'zoneCenter'
  >,
): MapCameraTarget | null {
  const geometry = feature.geometry;
  if (!geometry) return null;

  // An approximate zone ring is centred on the point it approximates, so the
  // camera targets that centre instead of framing a tiny display ring.
  if (feature.approxZone && feature.zoneCenter) {
    return { kind: 'point', center: feature.zoneCenter, zoom: 8 };
  }

  if (geometry.type === 'Point') {
    const coords = geometry.coordinates;
    if (!Array.isArray(coords) || coords.length < 2) return null;
    const lon = Number(coords[0]);
    const lat = Number(coords[1]);
    if (!Number.isFinite(lon) || !Number.isFinite(lat)) return null;
    const zoom = feature.areaUnknown
      ? 6
      : feature.isGlobalOverlay
        ? 5.5
        : 7.5;
    return { kind: 'point', center: [lon, lat], zoom };
  }

  if (geometry.type === 'Polygon' || geometry.type === 'MultiPolygon') {
    const bounds = geometryBounds(geometry);
    if (!bounds) return null;
    const [[minLon, minLat], [maxLon, maxLat]] = bounds;
    if (minLon === maxLon && minLat === maxLat) {
      return { kind: 'point', center: [minLon, minLat], zoom: 7 };
    }
    return { kind: 'bounds', bounds };
  }

  return null;
}

export function findFeatureByFocusParam(
  features: readonly MapFeature[],
  focusParam: string | null,
): MapFeature | null {
  if (!focusParam) return null;
  const trimmed = focusParam.trim();
  if (!trimmed) return null;

  const exact = features.find((feature) => feature.id === trimmed);
  if (exact) return exact;

  const byAlertId = features.find((feature) => feature.alertId === trimmed);
  if (byAlertId) return byAlertId;

  // The board and the case page deep-link by stored id, while the feature id
  // is namespaced (`case-<id>`).
  const byCaseId = features.find((feature) => feature.caseId === trimmed);
  if (byCaseId) return byCaseId;

  const candidateIds = [
    focusIdForInternalAlert(trimmed),
    focusIdForWarning(trimmed),
    focusIdForOverlayEvent(trimmed),
  ];
  for (const candidate of candidateIds) {
    const match = features.find((feature) => feature.id === candidate);
    if (match) return match;
  }

  return null;
}
