/**
 * Workspace drawing model (specs/08 §4.3, D-75, D-96 owner 2026-12-09):
 * weather-alarm **zones** and case **points** only, plus the optional
 * off-by-default historical case point layer.
 *
 * Region geometry, monitoring points, species presence and contractor coverage
 * are not layers any more. The region polygon is fetched only to fit the
 * camera; it is never drawn. Re-adding an area layer needs an owner-approved
 * ADR because it re-introduces geometry the workspace deliberately dropped.
 */
export type MapLayerId =
  | 'officialWarnings'
  | 'internalAlerts'
  | 'cases'
  | 'historicalCases';

export interface MapLayerDefinition {
  id: MapLayerId;
  label: string;
  symbol: string;
  description: string;
  /** False when the frozen contract publishes no read endpoint for the layer. */
  availableInContract: boolean;
}

export const MAP_LAYER_DEFINITIONS: ReadonlyArray<MapLayerDefinition> = [
  {
    id: 'officialWarnings',
    label: 'Official warnings',
    symbol: '⚠',
    description:
      'Zones: provider area geometry is used where present. A warning that is only a point is drawn as a small, dashed approximate zone ring (15 km) around that point — never an observed extent and never a fabricated provider polygon. Co-located AREA UNKNOWN warnings share one counted region-level marker at the region fallback (D-100); no polygon or per-warning coordinate is invented.',
    availableInContract: true,
  },
  {
    id: 'internalAlerts',
    label: 'Internal alerts',
    symbol: '◆',
    description:
      'Zones: an internal alert is drawn as an approximate 15 km ring around the sampled location the rule evaluated, labelled as an approximation. The monitoring point itself is not drawn and no observed extent is claimed. Distinct from official warnings.',
    availableInContract: true,
  },
  {
    id: 'cases',
    label: 'Cases',
    symbol: '⬟',
    description:
      'Points: the active cases drawn by default (OPEN, IN_PROGRESS, IN_TRANSPORT). A case sits on its representative point when the payload carries one; otherwise it sits near the region centroid with a small deterministic offset and the popup says LOCATION UNKNOWN — centroid fallback. Never a guessed coordinate. Colour encodes score state, not zero risk.',
    availableInContract: true,
  },
  {
    id: 'historicalCases',
    label: 'Historical — failed / closed',
    symbol: '◌',
    description:
      'Off by default (D-96). Only when toggled on does the map read the FAILED + CLOSED cases for this region and draw them as hollow, muted points on their representative point or the labelled centroid fallback. A failure reads FAILED/UNKNOWN, never an empty all-clear. Toggling this layer never changes the active-case counts.',
    availableInContract: true,
  },
];

export type LayerVisibility = Record<MapLayerId, boolean>;

export const DEFAULT_LAYER_VISIBILITY: LayerVisibility = {
  // D-75: the workspace opens on the full drawing set — official warning
  // zones, approximate internal-alert zones and case points. The OWM raster
  // overlay stays opt-in context and is not a map layer in this model.
  officialWarnings: true,
  internalAlerts: true,
  cases: true,
  // D-96: the FAILED + CLOSED layer is off by default and is not fetched at
  // all until the operator turns it on.
  historicalCases: false,
};

/**
 * GeoJSON layer ids added to the map, per togglable layer. A zone is a
 * fill + outline pair; the approximate ring uses a dashed outline so it can
 * never be read as measured area, while a case point keeps its circle marker.
 */
export const MAP_RENDER_LAYERS: Record<MapLayerId, string[]> = {
  officialWarnings: [
    'warnings-fill',
    'warnings-outline',
    'warnings-ring-outline',
    'warnings-selected-outline',
    'warnings-area-unknown',
    'warnings-area-unknown-count',
    'warnings-area-unknown-selected',
  ],
  internalAlerts: [
    'internal-alert-zone-fill',
    'internal-alert-zone-outline',
    'internal-alert-zone-selected',
    'internal-alert-area-unknown',
    'internal-alert-area-unknown-selected',
  ],
  cases: ['cases-circles', 'cases-selected-ring'],
  // D-96: hollow, muted point markers — visually distinct from the filled
  // active-case points. The selected ring uses the same dark ring as the
  // active layer so selection is consistent, but the base marker stays hollow.
  historicalCases: [
    'historical-cases-circles',
    'historical-cases-selected-ring',
  ],
};

export function layerLabel(id: MapLayerId): string {
  return MAP_LAYER_DEFINITIONS.find((layer) => layer.id === id)?.label ?? id;
}

export function layerSymbol(id: MapLayerId): string {
  return MAP_LAYER_DEFINITIONS.find((layer) => layer.id === id)?.symbol ?? '?';
}
