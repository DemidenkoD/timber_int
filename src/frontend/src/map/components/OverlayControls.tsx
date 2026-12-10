import type { OwmManifest } from '@/lib/api';
import { Badge } from '@/components/ui/Badge';
import { HelpTip } from '@/components/ui/HelpTip';
import { UnknownState } from '@/components/states';
import type { FeedState } from '@/shell/feedStatus';

interface OverlayControlsProps {
  manifest: OwmManifest | null;
  state: 'loading' | 'loaded' | 'error';
  enabled: boolean;
  layer: string;
  opacity: number;
  runtimeError?: string | null;
  onToggle: (enabled: boolean) => void;
  onLayerChange: (layer: string) => void;
  onOpacityChange: (opacity: number) => void;
}

const OWM_LAYER_LABELS: Record<string, string> = {
  precipitation_new: 'Precipitation (precipitation_new)',
  clouds_new: 'Cloud cover (clouds_new)',
  wind_new: 'Wind speed (wind_new)',
  temp_new: 'Temperature (temp_new)',
  pressure_new: 'Sea-level pressure (pressure_new)',
};

function overlayLayerLabel(layerId: string): string {
  return OWM_LAYER_LABELS[layerId] ?? layerId;
}

function overlayState(manifest: OwmManifest | null, state: 'loading' | 'loaded' | 'error'): FeedState | 'OFFLINE' {
  if (state === 'error') return 'OFFLINE';
  if (!manifest) return 'UNKNOWN';
  if (!manifest.health.configured) return 'UNKNOWN';
  const raw = manifest.health.state;
  if (raw === 'OK') return 'FRESH';
  if (raw === 'STALE') return 'STALE';
  if (raw === 'FAILED') return 'FAILED';
  return 'UNKNOWN';
}

const STATE_TONE: Record<FeedState | 'OFFLINE', 'success' | 'warning' | 'danger' | 'neutral'> = {
  FRESH: 'success',
  STALE: 'warning',
  PARTIAL: 'warning',
  FAILED: 'danger',
  UNKNOWN: 'neutral',
  OFFLINE: 'danger',
};

/**
 * OWM raster overlay controls. Tiles always come from the manifest's relative
 * server-proxy template; the browser never contacts OWM and holds no key.
 */
export function OverlayControls({
  manifest,
  state,
  enabled,
  layer,
  opacity,
  runtimeError,
  onToggle,
  onLayerChange,
  onOpacityChange,
}: OverlayControlsProps) {
  const current = runtimeError ? 'FAILED' : overlayState(manifest, state);
  const unavailable =
    manifest === null ||
    state === 'error' ||
    !manifest.health.configured ||
    manifest.health.state === 'FAILED';
  const layers = manifest?.layers ?? [];

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <label className="flex items-center gap-2 text-sm font-medium text-slate-800">
            <input
              type="checkbox"
              className="h-4 w-4 rounded border-slate-300 text-brand-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
              checked={enabled}
              disabled={unavailable}
              onChange={(event) => onToggle(event.target.checked)}
            />
            Weather raster overlay
          </label>
          <HelpTip label="Weather raster overlay">
            Tiles are requested through the same-origin server proxy; no
            provider key is present in the browser.
          </HelpTip>
        </div>
        <Badge
          tone={STATE_TONE[current]}
          className={current === 'UNKNOWN' ? 'border-dashed' : undefined}
        >
          {current}
        </Badge>
      </div>

      {runtimeError ? (
        <p
          role="alert"
          className="mt-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs leading-relaxed text-red-900"
        >
          Overlay tiles failed: {runtimeError}
        </p>
      ) : null}

      {state === 'loading' ? (
        <p className="mt-2 text-xs text-slate-500" role="status">
          Loading the overlay manifest…
        </p>
      ) : null}

      {unavailable ? (
        <div className="mt-2">
          <UnknownState
            title={
              state === 'error'
                ? 'Overlay provider OFFLINE'
                : 'Overlay not available'
            }
            description={
              state === 'error'
                ? 'The overlay manifest could not be read. The overlay is OFFLINE; the basemap and every record layer remain available.'
                : !manifest?.health.configured
                  ? 'No OWM key is configured on the server, so the overlay is unavailable. This is an UNKNOWN, not an empty weather field.'
                  : 'The provider reports FAILED. The overlay is withheld rather than showing stale or partial tiles as current.'
            }
          />
        </div>
      ) : null}

      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <div>
          <label
            htmlFor="overlay-layer"
            className="text-[11px] font-semibold uppercase tracking-wide text-slate-600"
          >
            Overlay layer
          </label>
          <select
            id="overlay-layer"
            className="mt-1 block h-9 w-full rounded-md border border-slate-300 bg-white px-2 text-sm text-slate-800 shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            value={layer}
            disabled={unavailable || layers.length === 0}
            onChange={(event) => onLayerChange(event.target.value)}
          >
            {layers.length === 0 ? (
              <option value={layer}>UNKNOWN</option>
            ) : (
              layers.map((item) => (
                <option key={item} value={item}>
                  {overlayLayerLabel(item)}
                </option>
              ))
            )}
          </select>
        </div>

        <div>
          <label
            htmlFor="overlay-opacity"
            className="text-[11px] font-semibold uppercase tracking-wide text-slate-600"
          >
            Opacity: {opacity}%
          </label>
          <input
            id="overlay-opacity"
            type="range"
            min={0}
            max={100}
            step={10}
            value={opacity}
            disabled={unavailable || !enabled}
            onChange={(event) => onOpacityChange(Number(event.target.value))}
            className="mt-2 w-full accent-brand-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          />
        </div>
      </div>

      {manifest ? (
        <p className="mt-1 text-[11px] text-slate-500">
          Attribution: {manifest.attribution} · tile size {manifest.tile_size}px
          · cache {manifest.cache_ttl_seconds}s
        </p>
      ) : null}
    </div>
  );
}
