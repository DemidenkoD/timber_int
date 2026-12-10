import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';

/**
 * Vite worker URL for MapLibre v6 (context7 /maplibre/maplibre-gl-js: v6 needs
 * `setWorkerUrl()` with a bundled worker URL when a bundler is used).
 */
export function getMapWorkerUrl(): string {
  return workerUrl;
}
