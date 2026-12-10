/**
 * Map constants. The style URL and attribution were verified against the
 * OpenFreeMap documentation (context7: /hyperknot/openfreemap) — Liberty is
 * `https://tiles.openfreemap.org/styles/liberty`, needs no key, and requires
 * the OpenFreeMap/OpenMapTiles/OSM attribution.
 */
export const OPENFREEMAP_LIBERTY_STYLE =
  'https://tiles.openfreemap.org/styles/liberty';

export const OPENFREEMAP_ATTRIBUTION =
  'OpenFreeMap © OpenMapTiles. Data from OpenStreetMap.';

export const OPEN_METEO_ATTRIBUTION = 'Weather data by Open-Meteo.com (CC BY 4.0).';

/**
 * The workspace map leads the page (specs/08 §4.2/§4.3, D-78): full content
 * width and most of the viewport, with the compact legend strip directly under
 * the canvas. This is the single source for the canvas height — do not add a
 * second height constant.
 */
export const MAP_CANVAS_HEIGHT = 'clamp(520px, 62vh, 760px)';
