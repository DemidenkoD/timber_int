import { useCallback, useEffect, useRef, useState } from 'react';
import {
  getOwmManifest,
  getRegionPoints,
  getRegionWarnings,
  getRegions,
  type Mode,
  type MonitoringPoint,
  type OwmManifest,
  type RegionRecord,
  type RegionWarningsResponse,
} from '@/lib/api';
import { toFailure, type Loadable } from '@/lib/loadable';
import { normalizeFeedState } from '@/shell/feedStatus';
import { subscribeOverlayManifestRefresh } from '@/map/overlayLifecycle';
import { useSharedRegionFeeds } from '@/shell/RegionFeedsContext';
import type { RegionPhase } from '@/components/layout/freshness';

export interface RegionFreshnessSnapshot {
  regionPhase: RegionPhase;
  region: RegionRecord | null;
  /** Set when the region UUID could not be resolved; providers are then not queried. */
  regionFailure: string | null;
  points: Loadable<MonitoringPoint[]>;
  warnings: Loadable<RegionWarningsResponse>;
  manifest: Loadable<OwmManifest>;
}

interface StoredSnapshot {
  key: string;
  value: RegionFreshnessSnapshot;
}

function initialSnapshot(): RegionFreshnessSnapshot {
  return {
    regionPhase: 'loading',
    region: null,
    regionFailure: null,
    points: { kind: 'loading' },
    warnings: { kind: 'loading' },
    manifest: { kind: 'loading' },
  };
}

/**
 * Resolve the active region and read per-provider freshness for the strip.
 *
 * The snapshot is keyed by `code:mode`, so a region or namespace change renders
 * a loading state immediately instead of the previous region's rows. LIVE and
 * REPLAY region rows have different ids (D-53); the id is resolved per mode and
 * a response from the other namespace is rejected rather than displayed.
 */
export function useRegionFreshness(
  regionCode: string,
  mode: Mode,
): RegionFreshnessSnapshot {
  const shared = useSharedRegionFeeds();
  const useShared =
    shared !== null && shared.regionCode === regionCode && shared.mode === mode;

  const key = `${regionCode}:${mode}`;
  const [stored, setStored] = useState<StoredSnapshot>({
    key,
    value: initialSnapshot(),
  });
  const manifestRevision = useRef(0);

  const loadManifest = useCallback(async (): Promise<OwmManifest | null> => {
    const revision = ++manifestRevision.current;
    try {
      const data = await getOwmManifest();
      if (revision === manifestRevision.current) {
        setStored((previous) => ({
          key: previous.key,
          value: { ...previous.value, manifest: { kind: 'loaded', data } },
        }));
      }
      return data;
    } catch (error: unknown) {
      if (revision === manifestRevision.current) {
        setStored((previous) => ({
          key: previous.key,
          value: {
            ...previous.value,
            manifest: { kind: 'error', failure: toFailure(error) },
          },
        }));
      }
      return null;
    }
  }, []);

  useEffect(() => {
    if (useShared) return undefined;

    let cancelled = false;
    const currentKey = `${regionCode}:${mode}`;

    setStored({ key: currentKey, value: initialSnapshot() });
    void loadManifest();

    const update = (patch: Partial<RegionFreshnessSnapshot>) => {
      if (cancelled) return;
      setStored((previous) =>
        previous.key === currentKey
          ? { key: currentKey, value: { ...previous.value, ...patch } }
          : {
              key: currentKey,
              value: { ...initialSnapshot(), ...patch },
            },
      );
    };

    void getRegions(mode)
      .then((regions) => {
        if (cancelled) return;
        const match = regions.find((region) => region.code === regionCode) ?? null;
        if (!match) {
          update({
            regionPhase: 'not-found',
            regionFailure: `the region service did not return ${regionCode} in the ${mode} namespace.`,
          });
          return;
        }
        if (match.mode && match.mode !== mode) {
          update({
            regionPhase: 'error',
            regionFailure: `the region record is from the ${match.mode} namespace while this strip is ${mode}.`,
          });
          return;
        }

        update({ regionPhase: 'ready', region: match });

        void getRegionPoints(match.id, mode)
          .then((data) => {
            update({ points: { kind: 'loaded', data } });
          })
          .catch((error: unknown) => {
            update({ points: { kind: 'error', failure: toFailure(error) } });
          });

        void getRegionWarnings(match.id, mode)
          .then((data) => {
            if (data.mode !== mode) {
              update({
                warnings: {
                  kind: 'error',
                  failure: {
                    message: `the warnings response is from the ${data.mode} namespace, not ${mode}; it is not displayed.`,
                  },
                },
              });
              return;
            }
            update({ warnings: { kind: 'loaded', data } });
          })
          .catch((error: unknown) => {
            update({ warnings: { kind: 'error', failure: toFailure(error) } });
          });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        update({ regionPhase: 'error', regionFailure: toFailure(error).message });
      });

    return () => {
      cancelled = true;
    };
  }, [regionCode, mode, key, loadManifest, useShared]);

  useEffect(() => {
    if (useShared) return undefined;

    let disposed = false;
    let retry: number | undefined;
    let attempts = 0;

    const unsubscribe = subscribeOverlayManifestRefresh(() => {
      if (retry !== undefined) window.clearTimeout(retry);
      attempts = 0;

      const refresh = () => {
        void loadManifest().then((data) => {
          if (disposed) return;
          attempts += 1;
          // A manifest read taken before any tile request is legitimately
          // UNKNOWN. Retry a bounded number of times while the overlay is on.
          if (
            data !== null &&
            normalizeFeedState(data.health.state) === 'UNKNOWN' &&
            attempts < 3
          ) {
            retry = window.setTimeout(refresh, 2000);
          }
        });
      };

      refresh();
    });

    return () => {
      disposed = true;
      if (retry !== undefined) window.clearTimeout(retry);
      unsubscribe();
    };
  }, [loadManifest, useShared]);

  if (useShared) {
    return {
      regionPhase: shared.regionPhase,
      region: shared.region,
      regionFailure: shared.regionFailure,
      points: shared.points,
      warnings: shared.warnings,
      manifest: shared.manifest,
    };
  }

  return stored.key === key ? stored.value : initialSnapshot();
}
