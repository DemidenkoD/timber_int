import {
  MAP_RENDER_LAYERS,
  type LayerVisibility,
  type MapLayerId,
} from '@/map/layers';
import type { FeatureCollections } from '@/map/features';
import type { MapCameraTarget } from '@/map/focus';

export interface MapSourceLike {
  setData?: (data: unknown) => void;
}

export interface MapLike {
  on(event: string, listener: (payload?: unknown) => void): unknown;
  addSource(id: string, source: unknown): unknown;
  getSource(id: string): MapSourceLike | undefined;
  removeSource(id: string): unknown;
  addLayer(layer: unknown): unknown;
  getLayer(id: string): unknown;
  removeLayer(id: string): unknown;
  setLayoutProperty(id: string, name: string, value: unknown): unknown;
  setPaintProperty(id: string, name: string, value: unknown): unknown;
  /** Optional because a minimal/headless map stub may not implement picking. */
  queryRenderedFeatures?: (
    point: unknown,
    options?: { layers?: string[] },
  ) => Array<{ layer?: { id?: string }; properties?: Record<string, unknown> }>;
  fitBounds(bounds: [[number, number], [number, number]], options?: unknown): unknown;
  flyTo?: (options: unknown) => unknown;
  getCanvas?: () => { style: { cursor: string } } | null;
  remove(): void;
}

/**
 * Pick priority, most specific first. Only the zone and case layers that exist
 * in the D-75 drawing model are listed; a case point outranks an alert zone,
 * which outranks a large warning area.
 */
export const INTERACTIVE_LAYER_IDS = [
  'internal-alert-zone-fill',
  'warnings-area-unknown',
  'warnings-area-unknown-count',
  'cases-circles',
  'historical-cases-circles',
  'warnings-fill',
] as const;

export const SOURCE_IDS = {
  warnings: 'warnings-source',
  alerts: 'alerts-source',
  cases: 'cases-source',
  historicalCases: 'historical-cases-source',
  overlay: 'owm-overlay-source',
} as const;

interface LayerSpec {
  id: string;
  type: 'fill' | 'line' | 'circle' | 'raster' | 'symbol';
  source: string;
  filter?: unknown;
  layout?: Record<string, unknown>;
  paint?: Record<string, unknown>;
}

const SEVERITY_FILL: unknown = [
  'match',
  ['get', 'severity_class'],
  'EXTREME',
  '#b91c1c',
  'HIGH',
  '#d97706',
  'MEDIUM',
  '#ca8a04',
  'LOW',
  '#0f766e',
  '#64748b',
];

const SEVERITY_STROKE: unknown = [
  'match',
  ['get', 'severity_class'],
  'EXTREME',
  '#7f1d1d',
  'HIGH',
  '#b45309',
  'MEDIUM',
  '#a16207',
  'LOW',
  '#115e59',
  '#475569',
];

const FEATURE_LAYERS: ReadonlyArray<{
  layer: MapLayerId;
  source: string;
  specs: LayerSpec[];
}> = [
  {
    layer: 'officialWarnings',
    source: SOURCE_IDS.warnings,
    specs: [
      {
        id: 'warnings-fill',
        type: 'fill',
        source: SOURCE_IDS.warnings,
        filter: ['==', ['geometry-type'], 'Polygon'],
        paint: { 'fill-color': '#d97706', 'fill-opacity': 0.2 },
      },
      {
        id: 'warnings-outline',
        type: 'line',
        source: SOURCE_IDS.warnings,
        filter: [
          'all',
          ['==', ['geometry-type'], 'Polygon'],
          ['==', ['get', 'approx_zone'], false],
        ],
        paint: {
          'line-color': '#b45309',
          'line-width': 2,
          'line-dasharray': [2, 1],
        },
      },
      {
        id: 'warnings-ring-outline',
        type: 'line',
        source: SOURCE_IDS.warnings,
        filter: [
          'all',
          ['==', ['geometry-type'], 'Polygon'],
          ['==', ['get', 'approx_zone'], true],
        ],
        paint: {
          // Dashed: an approximate ring around a point, never a measured area
          // and never a provider polygon.
          'line-color': '#b45309',
          'line-width': 1.5,
          'line-dasharray': [1, 2],
        },
      },
      {
        id: 'warnings-selected-outline',
        type: 'line',
        source: SOURCE_IDS.warnings,
        filter: [
          'all',
          ['==', ['geometry-type'], 'Polygon'],
          ['==', ['get', 'selected'], true],
        ],
        paint: {
          'line-color': '#0c1c18',
          'line-width': 4,
        },
      },
      {
        id: 'warnings-area-unknown',
        type: 'circle',
        source: SOURCE_IDS.warnings,
        filter: [
          'all',
          ['==', ['geometry-type'], 'Point'],
          ['==', ['get', 'area_unknown'], true],
        ],
        paint: {
          'circle-color': [
            'match',
            ['get', 'severity_class'],
            'EXTREME',
            '#b91c1c',
            'HIGH',
            '#b45309',
            'MEDIUM',
            '#a16207',
            '#64748b',
          ],
          'circle-radius': [
            'match',
            ['get', 'severity_class'],
            'EXTREME',
            11,
            'HIGH',
            10,
            8.5,
          ],
          'circle-stroke-width': 2.5,
          'circle-stroke-color': '#ffffff',
        },
      },
      {
        // D-100: the number of warning records grouped on the one AREA UNKNOWN
        // region-level marker. Shown only when the group holds more than one.
        id: 'warnings-area-unknown-count',
        type: 'symbol',
        source: SOURCE_IDS.warnings,
        filter: [
          'all',
          ['==', ['geometry-type'], 'Point'],
          ['==', ['get', 'area_unknown'], true],
          ['>', ['get', 'group_count'], 1],
        ],
        layout: {
          'text-field': ['to-string', ['get', 'group_count']],
          'text-font': ['Noto Sans Bold'],
          'text-size': 11,
          'text-allow-overlap': true,
          'text-ignore-placement': true,
        },
        paint: {
          'text-color': '#ffffff',
          'text-halo-color': '#0c1c18',
          'text-halo-width': 1.2,
        },
      },
      {
        id: 'warnings-area-unknown-selected',
        type: 'circle',
        source: SOURCE_IDS.warnings,
        filter: [
          'all',
          ['==', ['geometry-type'], 'Point'],
          ['==', ['get', 'selected'], true],
        ],
        paint: {
          'circle-color': 'rgba(255, 255, 255, 0)',
          'circle-radius': 16,
          'circle-stroke-width': 3,
          'circle-stroke-color': '#0c1c18',
        },
      },
    ],
  },
  {
    layer: 'internalAlerts',
    source: SOURCE_IDS.alerts,
    specs: [
      {
        id: 'internal-alert-zone-fill',
        type: 'fill',
        source: SOURCE_IDS.alerts,
        filter: ['==', ['geometry-type'], 'Polygon'],
        paint: {
          'fill-color': SEVERITY_FILL,
          'fill-opacity': [
            'match',
            ['get', 'severity_class'],
            'UNKNOWN',
            0.18,
            0.26,
          ],
        },
      },
      {
        id: 'internal-alert-zone-outline',
        type: 'line',
        source: SOURCE_IDS.alerts,
        filter: ['==', ['geometry-type'], 'Polygon'],
        paint: {
          // Dashed: the ring is an approximation around the sampled location,
          // not an observed extent.
          'line-color': SEVERITY_STROKE,
          'line-width': 2,
          'line-dasharray': [2, 2],
        },
      },
      {
        id: 'internal-alert-zone-selected',
        type: 'line',
        source: SOURCE_IDS.alerts,
        filter: [
          'all',
          ['==', ['geometry-type'], 'Polygon'],
          ['==', ['get', 'selected'], true],
        ],
        paint: {
          'line-color': '#0c1c18',
          'line-width': 4,
        },
      },
      {
        id: 'internal-alert-area-unknown',
        type: 'circle',
        source: SOURCE_IDS.alerts,
        filter: ['==', ['geometry-type'], 'Point'],
        paint: {
          'circle-color': [
            'match',
            ['get', 'severity_class'],
            'EXTREME',
            '#b91c1c',
            'HIGH',
            '#b45309',
            'MEDIUM',
            '#a16207',
            '#64748b',
          ],
          'circle-radius': 8.5,
          'circle-stroke-width': 2,
          'circle-stroke-color': '#ffffff',
        },
      },
      {
        id: 'internal-alert-area-unknown-selected',
        type: 'circle',
        source: SOURCE_IDS.alerts,
        filter: [
          'all',
          ['==', ['geometry-type'], 'Point'],
          ['==', ['get', 'selected'], true],
        ],
        paint: {
          'circle-color': 'rgba(255, 255, 255, 0)',
          'circle-radius': 15,
          'circle-stroke-width': 3,
          'circle-stroke-color': '#0c1c18',
        },
      },
    ],
  },
  {
    layer: 'cases',
    source: SOURCE_IDS.cases,
    specs: [
      {
        id: 'cases-circles',
        type: 'circle',
        source: SOURCE_IDS.cases,
        paint: {
          // A labelled centroid-fallback marker is muted so it cannot read as a
          // real case location; the popup states LOCATION UNKNOWN explicitly.
          'circle-color': [
            'case',
            ['==', ['get', 'location_unknown'], true],
            '#cbd5e1',
            [
              'match',
              ['get', 'score_state'],
              'COMPUTED',
              '#047857',
              'PARTIAL',
              '#b45309',
              'UNKNOWN',
              '#64748b',
              '#64748b',
            ],
          ],
          'circle-radius': 8.5,
          'circle-stroke-width': 2,
          'circle-stroke-color': [
            'case',
            ['==', ['get', 'location_unknown'], true],
            '#475569',
            [
              'match',
              ['get', 'score_state'],
              'UNKNOWN',
              '#334155',
              '#ffffff',
            ],
          ],
        },
      },
      {
        id: 'cases-selected-ring',
        type: 'circle',
        source: SOURCE_IDS.cases,
        filter: ['==', ['get', 'selected'], true],
        paint: {
          'circle-color': 'rgba(255, 255, 255, 0)',
          'circle-radius': 15,
          'circle-stroke-width': 2.5,
          'circle-stroke-color': '#0c1c18',
        },
      },
    ],
  },
  {
    layer: 'historicalCases',
    source: SOURCE_IDS.historicalCases,
    specs: [
      {
        // D-96: hollow marker and muted tone, visually distinct from the
        // filled active-case points. Only drawn when the operator turns the
        // layer on; the source is empty while it is off.
        id: 'historical-cases-circles',
        type: 'circle',
        source: SOURCE_IDS.historicalCases,
        paint: {
          'circle-color': 'rgba(255, 255, 255, 0)',
          'circle-radius': 7,
          'circle-stroke-width': 2,
          'circle-stroke-color': '#64748b',
        },
      },
      {
        id: 'historical-cases-selected-ring',
        type: 'circle',
        source: SOURCE_IDS.historicalCases,
        filter: ['==', ['get', 'selected'], true],
        paint: {
          'circle-color': 'rgba(255, 255, 255, 0)',
          'circle-radius': 14,
          'circle-stroke-width': 2.5,
          'circle-stroke-color': '#0c1c18',
        },
      },
    ],
  },
];

function ensureGeoJsonSource(
  map: MapLike,
  sourceId: string,
  data: unknown,
): void {
  const existing = map.getSource(sourceId);
  if (existing) {
    existing.setData?.(data);
    return;
  }
  map.addSource(sourceId, { type: 'geojson', data });
}

function ensureLayer(map: MapLike, spec: LayerSpec): void {
  if (map.getLayer(spec.id)) return;
  const layer: Record<string, unknown> = {
    id: spec.id,
    type: spec.type,
    source: spec.source,
  };
  if (spec.filter) layer.filter = spec.filter;
  if (spec.layout) layer.layout = spec.layout;
  if (spec.paint) layer.paint = spec.paint;
  map.addLayer(layer);
}

/**
 * Reconcile the map style with the current data and toggles. Sources are added
 * once and updated with `setData`; layers are added once and toggled with
 * `visibility`. Nothing is drawn for a layer with no read endpoint.
 */
export function syncFeatureLayers(
  map: MapLike,
  collections: FeatureCollections,
  visibility: LayerVisibility,
): void {
  for (const group of FEATURE_LAYERS) {
    ensureGeoJsonSource(map, group.source, collections[group.layer]);
    for (const spec of group.specs) ensureLayer(map, spec);
  }

  const all = Object.keys(MAP_RENDER_LAYERS) as MapLayerId[];
  for (const layerId of all) {
    for (const renderId of MAP_RENDER_LAYERS[layerId]) {
      if (!map.getLayer(renderId)) continue;
      map.setLayoutProperty(
        renderId,
        'visibility',
        visibility[layerId] ? 'visible' : 'none',
      );
    }
  }
}

export interface OverlayRenderConfig {
  /** Manifest layer id, used only to build the proxied tile URL. */
  layer: string;
  /** Relative proxy template, e.g. `/api/v1/map-tiles/owm/{layer}/{z}/{x}/{y}.png`. */
  tiles: string[];
  tileSize: number;
  /** Manifest tile limits; the proxy rejects zooms above `maxZoom` with 422. */
  minZoom: number;
  maxZoom: number;
  attribution: string;
  opacity: number;
  enabled: boolean;
  /** Stable identity for the chosen layer; a change rebuilds the source. */
  revision: string;
}

/**
 * Build the MapLibre tile URL list from the server manifest. The browser only
 * ever sees the same-origin proxy template; no provider key or provider host.
 */
export function overlayTileUrls(
  template: string,
  layer: string,
): string[] {
  return [template.replaceAll('{layer}', encodeURIComponent(layer))];
}

export function syncOverlay(
  map: MapLike,
  overlay: OverlayRenderConfig | null,
  previousRevision: string | null,
): string | null {
  const layerId = 'owm-overlay';
  const hasLayer = Boolean(map.getLayer(layerId));

  if (!overlay) {
    if (hasLayer) map.setLayoutProperty(layerId, 'visibility', 'none');
    return previousRevision;
  }

  if (previousRevision !== overlay.revision) {
    if (hasLayer) map.removeLayer(layerId);
    if (map.getSource(SOURCE_IDS.overlay)) map.removeSource(SOURCE_IDS.overlay);
    map.addSource(SOURCE_IDS.overlay, {
      type: 'raster',
      tiles: overlay.tiles,
      tileSize: overlay.tileSize,
      attribution: overlay.attribution,
      minzoom: overlay.minZoom,
      maxzoom: overlay.maxZoom,
    });
    map.addLayer({
      id: layerId,
      type: 'raster',
      source: SOURCE_IDS.overlay,
      paint: { 'raster-opacity': overlay.opacity },
    });
    map.setLayoutProperty(
      layerId,
      'visibility',
      overlay.enabled ? 'visible' : 'none',
    );
    return overlay.revision;
  }

  if (hasLayer) {
    map.setLayoutProperty(
      layerId,
      'visibility',
      overlay.enabled ? 'visible' : 'none',
    );
    map.setPaintProperty(layerId, 'raster-opacity', overlay.opacity);
  }
  return previousRevision;
}

function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false;
  }
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export function focusMapCamera(
  map: MapLike,
  target: MapCameraTarget,
  animate: boolean,
): void {
  const duration = animate && !prefersReducedMotion() ? 450 : 0;
  if (target.kind === 'bounds') {
    map.fitBounds(target.bounds, { padding: 64, maxZoom: 9, duration });
    return;
  }
  if (typeof map.flyTo === 'function') {
    map.flyTo({ center: target.center, zoom: target.zoom, duration });
    return;
  }
  const [lon, lat] = target.center;
  const delta = 0.4;
  map.fitBounds(
    [
      [lon - delta, lat - delta],
      [lon + delta, lat + delta],
    ],
    { padding: 64, maxZoom: target.zoom, duration },
  );
}
