/**
 * MapLibre GL JS v6 requires WebGL2 (verified with context7: the v5→v6
 * migration guide says WebGL1 support was removed and `new Map()` throws
 * `GPUInitializationError` when WebGL2 is unavailable).
 *
 * Feature-detecting the constructor avoids importing the large MapLibre bundle
 * in environments that cannot render a map (including jsdom and locked-down
 * browsers); those environments get the complete table alternative instead.
 */
export function hasWebGl2Support(): boolean {
  return typeof globalThis.WebGL2RenderingContext !== 'undefined';
}
