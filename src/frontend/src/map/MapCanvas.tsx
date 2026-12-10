import { useEffect, useRef } from 'react';
import type { FeatureCollections } from '@/map/features';
import type { MapCameraTarget } from '@/map/focus';
import type { LayerVisibility } from '@/map/layers';
import {
  INTERACTIVE_LAYER_IDS,
  focusMapCamera,
  syncFeatureLayers,
  syncOverlay,
  type MapLike,
  type OverlayRenderConfig,
} from '@/map/sync';
import { hasWebGl2Support } from '@/map/maplibre-support';
import { OPENFREEMAP_LIBERTY_STYLE } from '@/map/constants';

export type MapCanvasStatus = 'LOADING' | 'READY' | 'PARTIAL' | 'ERROR' | 'UNSUPPORTED';

interface MapCanvasProps {
  collections: FeatureCollections;
  visibility: LayerVisibility;
  overlay: OverlayRenderConfig | null;
  bounds: [[number, number], [number, number]] | null;
  /** Changing this key re-fits the map to the active region. */
  fitKey: string;
  focusTarget?: MapCameraTarget | null;
  focusToken?: number;
  onStatus: (status: MapCanvasStatus, note?: string) => void;
  onOverlayError: (message: string) => void;
  /** Click on any interactive feature (warning zone, alert zone, case point), by feature id. */
  onFeatureClick?: (featureId: string) => void;
  onFeatureHover?: (featureId: string | null) => void;
}

/**
 * Imperative MapLibre canvas. MapLibre is imported lazily so the base bundle
 * stays small, and never imported at all when WebGL2 is absent — the table
 * alternative is then the complete representation.
 */
export function MapCanvas({
  collections,
  visibility,
  overlay,
  bounds,
  fitKey,
  focusTarget = null,
  focusToken = 0,
  onStatus,
  onOverlayError,
  onFeatureClick,
  onFeatureHover,
}: MapCanvasProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<MapLike | null>(null);
  const readyRef = useRef(false);
  const overlayRevisionRef = useRef<string | null>(null);
  const fittedKeyRef = useRef<string | null>(null);
  const lastFocusTokenRef = useRef<number>(0);
  const lastHoveredIdRef = useRef<string | null>(null);
  const propsRef = useRef({
    collections,
    visibility,
    overlay,
    bounds,
    fitKey,
    focusTarget,
    focusToken,
  });
  const statusRef = useRef(onStatus);
  const overlayErrorRef = useRef(onOverlayError);
  const featureClickRef = useRef(onFeatureClick);
  const featureHoverRef = useRef(onFeatureHover);
  const errorNotedRef = useRef(false);
  const overlayErrorNotedRef = useRef(false);

  propsRef.current = {
    collections,
    visibility,
    overlay,
    bounds,
    fitKey,
    focusTarget,
    focusToken,
  };
  statusRef.current = onStatus;
  overlayErrorRef.current = onOverlayError;
  featureClickRef.current = onFeatureClick;
  featureHoverRef.current = onFeatureHover;

  useEffect(() => {
    let disposed = false;

    if (!hasWebGl2Support()) {
      statusRef.current(
        'UNSUPPORTED',
        'This browser has no WebGL2 context, so the map canvas cannot render. The table alternative below contains the same records.',
      );
      return undefined;
    }

    statusRef.current('LOADING');

    (async () => {
      try {
        const [maplibre, worker] = await Promise.all([
          import('maplibre-gl'),
          import('@/map/worker'),
        ]);
        if (disposed || !containerRef.current) return;
        maplibre.setWorkerUrl(worker.getMapWorkerUrl());

        const map = new maplibre.Map({
          container: containerRef.current,
          style: OPENFREEMAP_LIBERTY_STYLE,
          center: [0, 20],
          zoom: 1.3,
          dragRotate: false,
        }) as unknown as MapLike;

        mapRef.current = map;

        map.on('load', () => {
          if (disposed) return;
          readyRef.current = true;
          const latest = propsRef.current;
          syncFeatureLayers(map, latest.collections, latest.visibility);
          overlayRevisionRef.current = syncOverlay(
            map,
            latest.overlay,
            overlayRevisionRef.current,
          );
          if (latest.focusTarget) {
            focusMapCamera(map, latest.focusTarget, false);
            fittedKeyRef.current = latest.fitKey;
            lastFocusTokenRef.current = latest.focusToken;
          } else if (latest.bounds) {
            map.fitBounds(latest.bounds, { padding: 48, duration: 0 });
            fittedKeyRef.current = latest.fitKey;
          }
          statusRef.current('READY');
        });

        const queryInteractiveFeatureId = (point: unknown): string | null => {
          const query = map.queryRenderedFeatures;
          if (!point || typeof query !== 'function') return null;
          const availableLayers = INTERACTIVE_LAYER_IDS.filter((id) =>
            Boolean(map.getLayer(id)),
          );
          const pt = point as { x?: unknown; y?: unknown };
          const queryTarget =
            typeof pt.x === 'number' &&
            Number.isFinite(pt.x) &&
            typeof pt.y === 'number' &&
            Number.isFinite(pt.y)
              ? [
                  [pt.x - 12, pt.y - 12],
                  [pt.x + 12, pt.y + 12],
                ]
              : point;
          let hits: Array<{
            layer?: { id?: string };
            properties?: Record<string, unknown>;
          }> = [];
          try {
            hits = query.call(
              map,
              queryTarget,
              availableLayers.length > 0
                ? { layers: availableLayers }
                : undefined,
            );
          } catch {
            return null;
          }
          if (hits.length === 0) return null;

          // Prefer the more specific zone/case layers when multiple hits
          // overlap (a case point or alert zone over a large warning area).
          let bestHit = hits[0];
          let bestPriority = Number.POSITIVE_INFINITY;
          for (const hit of hits) {
            const hitId = hit?.properties?.id;
            if (typeof hitId !== 'string') continue;
            const layerId = hit?.layer?.id;
            const rank = layerId
              ? INTERACTIVE_LAYER_IDS.indexOf(
                  layerId as (typeof INTERACTIVE_LAYER_IDS)[number],
                )
              : -1;
            if (rank >= 0 && rank < bestPriority) {
              bestPriority = rank;
              bestHit = hit;
            }
          }
          // D-100: clicking the grouped AREA UNKNOWN marker resolves to its
          // deterministic lead warning so the existing inspector/table flow
          // works without inventing a per-record coordinate.
          const groupLeadId = bestHit?.properties?.group_lead_id;
          if (typeof groupLeadId === 'string') return groupLeadId;
          const id = bestHit?.properties?.id;
          return typeof id === 'string' ? id : null;
        };

        map.on('click', (payload) => {
          if (disposed || !featureClickRef.current) return;
          const point = (payload as { point?: unknown } | undefined)?.point;
          const id = queryInteractiveFeatureId(point);
          if (id) featureClickRef.current?.(id);
        });

        map.on('mousemove', (payload) => {
          if (disposed) return;
          const point = (payload as { point?: unknown } | undefined)?.point;
          const id = queryInteractiveFeatureId(point);
          const canvas = map.getCanvas?.();
          if (canvas) canvas.style.cursor = id ? 'pointer' : '';
          if (id !== lastHoveredIdRef.current) {
            lastHoveredIdRef.current = id;
            featureHoverRef.current?.(id);
          }
        });

        map.on('error', (payload) => {
          if (disposed) return;
          const event = payload as
            | {
                sourceId?: string;
                error?: { url?: string; message?: string };
              }
            | undefined;
          const url = event?.error?.url ?? '';
          const message = event?.error?.message ?? '';
          const overlayFailure =
            event?.sourceId === 'owm-overlay-source' ||
            url.includes('/map-tiles/owm') ||
            message.includes('owm-overlay-source') ||
            message.includes('/map-tiles/owm');

          if (overlayFailure) {
            if (overlayErrorNotedRef.current) return;
            overlayErrorNotedRef.current = true;
            overlayErrorRef.current(
              'the overlay was hidden after a tile request failed. The base map and the table are unaffected.',
            );
            return;
          }

          if (errorNotedRef.current) return;
          errorNotedRef.current = true;
          statusRef.current(
            'PARTIAL',
            'Some base-map tiles failed to load. The records in the table below are unaffected; this is not an all-clear.',
          );
        });
      } catch (error) {
        if (disposed) return;
        const message =
          error instanceof Error
            ? error.message
            : 'The map engine could not start.';
        statusRef.current(
          'ERROR',
          `${message} The list alternative below still contains every record.`,
        );
      }
    })();

    return () => {
      disposed = true;
      mapRef.current?.remove();
      mapRef.current = null;
      readyRef.current = false;
      overlayRevisionRef.current = null;
      fittedKeyRef.current = null;
      lastFocusTokenRef.current = 0;
      lastHoveredIdRef.current = null;
      errorNotedRef.current = false;
      overlayErrorNotedRef.current = false;
    };
    // The map is created once; data updates are applied by the effect below.
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !readyRef.current) return;

    syncFeatureLayers(map, collections, visibility);
    if (overlay?.enabled) overlayErrorNotedRef.current = false;
    overlayRevisionRef.current = syncOverlay(
      map,
      overlay,
      overlayRevisionRef.current,
    );

    if (focusTarget && focusToken !== lastFocusTokenRef.current) {
      focusMapCamera(map, focusTarget, true);
      lastFocusTokenRef.current = focusToken;
      fittedKeyRef.current = fitKey;
      return;
    }

    if (bounds && fittedKeyRef.current !== fitKey) {
      map.fitBounds(bounds, { padding: 48, duration: 0 });
      fittedKeyRef.current = fitKey;
    }
  }, [collections, visibility, overlay, bounds, fitKey, focusTarget, focusToken]);

  return (
    <div
      ref={containerRef}
      data-testid="map-canvas"
      aria-hidden="true"
      onMouseLeave={() => {
        if (lastHoveredIdRef.current !== null) {
          lastHoveredIdRef.current = null;
          featureHoverRef.current?.(null);
        }
      }}
      className="h-full w-full bg-slate-200"
    />
  );
}
