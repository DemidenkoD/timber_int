import { useId, useLayoutEffect, useRef, useState } from 'react';
import type { FeedState } from '@/shell/feedStatus';
import { FeedStatusBadge } from '@/shell/components/FeedStatusBadge';
import {
  MAP_LAYER_DEFINITIONS,
  type LayerVisibility,
  type MapLayerId,
} from '@/map/layers';
import { APPROXIMATION_RING_RADIUS_KM } from '@/map/features';
import { cn } from '@/lib/cn';

export interface LayerStatus {
  state: FeedState;
  count: number | null;
  note: string;
  /** True when the layer's source failed or is not available; the toggle is disabled. */
  disabled?: boolean;
}

interface WorkspaceLegendProps {
  visibility: LayerVisibility;
  statuses: Record<MapLayerId, LayerStatus>;
  onToggle: (layer: MapLayerId, visible: boolean) => void;
  onReset: () => void;
}

/**
 * The compact legend strip that sits directly under the map canvas (D-78).
 *
 * It is also the layer control: clicking an item toggles the layer, so the map
 * panel no longer carries a separate checkbox list. Each item shows a shape
 * swatch, the text label, the layer count and its honest feed state, so colour
 * is never the only signal. The longer explanation (zone vs point, the
 * approximate-ring claim and the current FAILED/UNKNOWN note) lives in a small
 * tooltip that opens on hover and on keyboard focus — never behind a click.
 */
export function WorkspaceLegend({
  visibility,
  statuses,
  onToggle,
  onReset,
}: WorkspaceLegendProps) {
  const baseId = useId();
  const [openLayer, setOpenLayer] = useState<MapLayerId | null>(null);
  const [tooltipState, setTooltipState] = useState<{
    layer: MapLayerId;
    offsetX: number;
  } | null>(null);
  const tooltipOffsetX =
    openLayer && tooltipState?.layer === openLayer ? tooltipState.offsetX : 0;
  const tooltipRef = useRef<HTMLDivElement | null>(null);

  useLayoutEffect(() => {
    if (!openLayer) {
      setTooltipState(null);
      return;
    }
    const node = tooltipRef.current;
    if (!node) return;
    const rect = node.getBoundingClientRect();
    const minLeft = 16;
    const maxRight = window.innerWidth - 16;
    let delta = 0;
    if (rect.right > maxRight) {
      delta = Math.max(maxRight - rect.right, minLeft - rect.left);
    } else if (rect.left < minLeft) {
      delta = minLeft - rect.left;
    }
    setTooltipState({ layer: openLayer, offsetX: delta });
  }, [openLayer]);

  return (
    <section
      id="map-layers"
      data-testid="workspace-legend"
      aria-label="Map layers and legend"
      className="mt-2 rounded-md border border-slate-200 bg-slate-50/80 px-2.5 py-2"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5">
        <ul className="flex flex-wrap items-center gap-1.5">
          {MAP_LAYER_DEFINITIONS.map((layer, index) => {
            const status = statuses[layer.id];
            const selected = visibility[layer.id];
            const unavailable =
              !layer.availableInContract || status.disabled === true;
            const tooltipId = `${baseId}-${layer.id}-tooltip`;
            const open = openLayer === layer.id;
            const isLast = index === MAP_LAYER_DEFINITIONS.length - 1;

            return (
              <li key={layer.id} className="relative">
                <button
                  type="button"
                  data-testid={`legend-${layer.id}`}
                  aria-pressed={selected}
                  aria-disabled={unavailable || undefined}
                  aria-describedby={open ? tooltipId : undefined}
                  onClick={() => {
                    // A failed source cannot be toggled on, but the item stays
                    // hoverable/focusable so its FAILED note is still reachable.
                    if (unavailable) return;
                    onToggle(layer.id, !selected);
                  }}
                  onPointerEnter={() => setOpenLayer(layer.id)}
                  onPointerLeave={() =>
                    setOpenLayer((current) =>
                      current === layer.id ? null : current,
                    )
                  }
                  onFocus={() => setOpenLayer(layer.id)}
                  onBlur={() =>
                    setOpenLayer((current) =>
                      current === layer.id ? null : current,
                    )
                  }
                  onKeyDown={(event) => {
                    if (event.key === 'Escape') {
                      setOpenLayer((current) =>
                        current === layer.id ? null : current,
                      );
                    }
                  }}
                  className={cn(
                    'inline-flex min-h-8 items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600',
                    selected
                      ? 'border-slate-300 bg-white text-slate-900'
                      : 'border-dashed border-slate-300 bg-slate-100 text-slate-500 line-through decoration-slate-400',
                    unavailable &&
                      'cursor-not-allowed opacity-70 hover:bg-slate-50',
                  )}
                >
                  <LayerSwatch layer={layer.id} />
                  <span className="font-medium">{layer.label}</span>
                  <span
                    data-testid={`legend-count-${layer.id}`}
                    className="font-mono text-[10px] text-slate-600"
                  >
                    {status.count === null ? 'UNKNOWN' : status.count}
                  </span>
                  <FeedStatusBadge
                    state={status.state}
                    className="px-1.5 py-0 text-[10px] tracking-normal"
                  />
                </button>

                {open ? (
                  <div
                    ref={tooltipRef}
                    role="tooltip"
                    id={tooltipId}
                    data-testid={`legend-tooltip-${layer.id}`}
                    style={
                      tooltipOffsetX !== 0
                        ? { transform: `translateX(${tooltipOffsetX}px)` }
                        : undefined
                    }
                    className={cn(
                      'absolute bottom-full z-30 mb-2 w-72 max-w-[calc(100vw-2rem)] rounded-md border border-slate-300 bg-white p-2.5 text-[11px] leading-relaxed text-slate-700 shadow-lg',
                      isLast ? 'right-0 sm:left-0 sm:right-auto' : 'left-0',
                    )}
                  >
                    <p className="font-semibold text-slate-900">
                      {layer.label}
                    </p>
                    <p className="mt-1">{layer.description}</p>
                    <p className="mt-1">{geometryClaim(layer.id)}</p>
                    <p className="mt-1 text-slate-600">{status.note}</p>
                    {unavailable ? (
                      <p className="mt-1 font-medium text-amber-800">
                        Source unavailable: this layer is UNKNOWN, not empty.
                      </p>
                    ) : null}
                    <p className="mt-1 text-slate-500">
                      Severity colour is supplementary: the shape, label and
                      state text carry the same meaning.
                    </p>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>

        <button
          type="button"
          onClick={onReset}
          className="rounded text-[11px] font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
        >
          Reset layers
        </button>
      </div>
    </section>
  );
}

/**
 * Shape is never the only signal, but it is the first one: a filled polygon is
 * a provider warning area, a dashed circle is an approximate zone, a dot is a
 * case point.
 */
function LayerSwatch({ layer }: { layer: MapLayerId }) {
  if (layer === 'historicalCases') {
    return (
      <svg
        aria-hidden="true"
        viewBox="0 0 12 12"
        className="h-3 w-3 text-slate-500"
      >
        <circle cx="6" cy="6" r="3.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
      </svg>
    );
  }
  if (layer === 'cases') {
    return (
      <svg
        aria-hidden="true"
        viewBox="0 0 12 12"
        className="h-3 w-3 text-violet-700"
      >
        <circle cx="6" cy="6" r="3.5" fill="currentColor" />
      </svg>
    );
  }
  if (layer === 'internalAlerts') {
    return (
      <svg
        aria-hidden="true"
        viewBox="0 0 12 12"
        className="h-3 w-3 text-orange-700"
      >
        <circle
          cx="6"
          cy="6"
          r="4.5"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.4"
          strokeDasharray="2.2 1.6"
        />
      </svg>
    );
  }
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 12 12"
      className="h-3 w-3 text-amber-700"
    >
      <polygon points="6,0.8 11.2,10.4 0.8,10.4" fill="currentColor" />
    </svg>
  );
}

function geometryClaim(layer: MapLayerId): string {
  if (layer === 'officialWarnings') {
    return 'A provider warning area is a zone; a point-only warning is drawn as a small dashed approximate ring — never a measured area and never an observed extent.';
  }
  if (layer === 'internalAlerts') {
    return `An internal alert is an approximate ${APPROXIMATION_RING_RADIUS_KM} km zone around the sampled location a rule evaluated. The monitoring point is not drawn, and this is never a radar image or a continuous field.`;
  }
  if (layer === 'historicalCases') {
    return 'Hollow, muted points for FAILED and CLOSED cases only. The layer is off by default and is read only when toggled on; a failed read is FAILED/UNKNOWN, never an empty all-clear.';
  }
  return 'Cases are point markers on the representative point the payload carries; when it is NULL the marker sits on a labelled deterministic centroid offset and the popup says LOCATION UNKNOWN — centroid fallback. Point samples are never bridged into a continuous field.';
}
