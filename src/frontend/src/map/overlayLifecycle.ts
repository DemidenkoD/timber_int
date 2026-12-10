/**
 * OWM overlay manifest refresh signal.
 *
 * Tile health only changes after MapLibre asks the server proxy for raster
 * tiles. A manifest read taken before the overlay is enabled is therefore
 * legitimately `UNKNOWN`; the map page emits this signal when the operator
 * enables the overlay so the overlay badge and the persistent freshness strip
 * re-read the manifest instead of keeping the pre-enable snapshot forever.
 *
 * The signal carries no data: each subscriber performs its own authenticated
 * read, so the browser still never contacts OWM and no key is involved.
 */

type ManifestRefreshListener = () => void;

const listeners = new Set<ManifestRefreshListener>();

export function requestOverlayManifestRefresh(): void {
  for (const listener of [...listeners]) listener();
}

export function subscribeOverlayManifestRefresh(
  listener: ManifestRefreshListener,
): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
