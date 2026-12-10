/* eslint-disable react-refresh/only-export-components */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import {
  ApiError,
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
import type { RegionPhase } from '@/components/layout/freshness';
import type { RegionRecordState } from '@/shell/useRegionRecord';

export interface RefreshFeedsOptions {
  background?: boolean;
}

export interface RegionFeedsProviderProps {
  regionCode: string;
  mode: Mode;
  children: ReactNode;
}

export interface RegionFeedsContextValue {
  regionCode: string;
  mode: Mode;
  regionPhase: RegionPhase;
  region: RegionRecord | null;
  regionFailure: string | null;
  regionRecord: RegionRecordState;
  points: Loadable<MonitoringPoint[]>;
  warnings: Loadable<RegionWarningsResponse>;
  manifest: Loadable<OwmManifest>;
  refreshFeeds: (options?: RefreshFeedsOptions) => void;
  reloadRegion: () => void;
  refreshManifest: () => Promise<OwmManifest | null>;
}

interface RegionFeedsSnapshotState {
  regionPhase: RegionPhase;
  region: RegionRecord | null;
  regionFailure: string | null;
  regionRecord: RegionRecordState;
  points: Loadable<MonitoringPoint[]>;
  warnings: Loadable<RegionWarningsResponse>;
  manifest: Loadable<OwmManifest>;
}

interface StoredFeedsSnapshot {
  key: string;
  value: RegionFeedsSnapshotState;
}

function initialSnapshot(): RegionFeedsSnapshotState {
  return {
    regionPhase: 'loading',
    region: null,
    regionFailure: null,
    regionRecord: { kind: 'loading' },
    points: { kind: 'loading' },
    warnings: { kind: 'loading' },
    manifest: { kind: 'loading' },
  };
}

const RegionFeedsContext = createContext<RegionFeedsContextValue | null>(null);

export function useSharedRegionFeeds(): RegionFeedsContextValue | null {
  return useContext(RegionFeedsContext);
}

/**
 * Shared provider for region scope, monitoring points, official warnings,
 * and OWM overlay manifest for the active `${regionCode}:${mode}` namespace.
 *
 * Keyed by `${regionCode}:${mode}` so region or namespace switches reset the
 * visible snapshot immediately without flashing stale data from another scope.
 */
export function RegionFeedsProvider({
  regionCode,
  mode,
  children,
}: RegionFeedsProviderProps) {
  const key = `${regionCode}:${mode}`;
  const [stored, setStored] = useState<StoredFeedsSnapshot>({
    key,
    value: initialSnapshot(),
  });
  const [regionReloadKey, setRegionReloadKey] = useState(0);

  const activeKeyRef = useRef(key);
  const unmountedRef = useRef(false);
  const manifestRevision = useRef(0);
  const regionRevision = useRef(0);
  const pointsRevision = useRef(0);
  const warningsRevision = useRef(0);

  const activeSnapshot = stored.key === key ? stored.value : initialSnapshot();
  const activeSnapshotRef = useRef(activeSnapshot);

  useEffect(() => {
    activeSnapshotRef.current = activeSnapshot;
  }, [activeSnapshot]);

  useEffect(() => {
    unmountedRef.current = false;
    return () => {
      unmountedRef.current = true;
    };
  }, []);

  const patchForKey = useCallback(
    (targetKey: string, patch: Partial<RegionFeedsSnapshotState>) => {
      if (unmountedRef.current || activeKeyRef.current !== targetKey) return;
      setStored((previous) =>
        previous.key === targetKey
          ? { key: targetKey, value: { ...previous.value, ...patch } }
          : { key: targetKey, value: { ...initialSnapshot(), ...patch } },
      );
    },
    [],
  );

  const loadManifest = useCallback(async (): Promise<OwmManifest | null> => {
    const revision = ++manifestRevision.current;
    try {
      const data = await getOwmManifest();
      if (!unmountedRef.current && revision === manifestRevision.current) {
        const targetKey = activeKeyRef.current;
        setStored((previous) => {
          const base =
            previous.key === targetKey ? previous.value : initialSnapshot();
          return {
            key: targetKey,
            value: { ...base, manifest: { kind: 'loaded', data } },
          };
        });
      }
      return data;
    } catch (error: unknown) {
      if (!unmountedRef.current && revision === manifestRevision.current) {
        const targetKey = activeKeyRef.current;
        setStored((previous) => {
          const base =
            previous.key === targetKey ? previous.value : initialSnapshot();
          return {
            key: targetKey,
            value: {
              ...base,
              manifest: { kind: 'error', failure: toFailure(error) },
            },
          };
        });
      }
      return null;
    }
  }, []);

  const fetchPointsAndWarnings = useCallback(
    (regionId: string, requestKey: string, requestMode: Mode) => {
      const pointsRev = ++pointsRevision.current;
      const warningsRev = ++warningsRevision.current;

      void getRegionPoints(regionId, requestMode)
        .then((data) => {
          if (pointsRevision.current !== pointsRev) return;
          patchForKey(requestKey, { points: { kind: 'loaded', data } });
        })
        .catch((error: unknown) => {
          if (pointsRevision.current !== pointsRev) return;
          patchForKey(requestKey, {
            points: { kind: 'error', failure: toFailure(error) },
          });
        });

      void getRegionWarnings(regionId, requestMode)
        .then((data) => {
          if (warningsRevision.current !== warningsRev) return;
          if (data.mode !== requestMode) {
            patchForKey(requestKey, {
              warnings: {
                kind: 'error',
                failure: {
                  message: `the warnings response is from the ${data.mode} namespace, not ${requestMode}; it is not displayed.`,
                },
              },
            });
            return;
          }
          patchForKey(requestKey, { warnings: { kind: 'loaded', data } });
        })
        .catch((error: unknown) => {
          if (warningsRevision.current !== warningsRev) return;
          patchForKey(requestKey, {
            warnings: { kind: 'error', failure: toFailure(error) },
          });
        });
    },
    [patchForKey],
  );

  useEffect(() => {
    let cancelled = false;
    const currentKey = `${regionCode}:${mode}`;
    activeKeyRef.current = currentKey;
    const regRev = ++regionRevision.current;
    pointsRevision.current += 1;
    warningsRevision.current += 1;

    setStored({ key: currentKey, value: initialSnapshot() });
    void loadManifest();

    void getRegions(mode)
      .then((regions) => {
        if (cancelled || regionRevision.current !== regRev) return;
        const match = regions.find((region) => region.code === regionCode) ?? null;
        if (!match) {
          patchForKey(currentKey, {
            regionPhase: 'not-found',
            regionFailure: `the region service did not return ${regionCode} in the ${mode} namespace.`,
            regionRecord: { kind: 'not-found', code: regionCode },
          });
          return;
        }
        if (match.mode && match.mode !== mode) {
          const mismatch = `the region record is from the ${match.mode} namespace while this strip is ${mode}.`;
          patchForKey(currentKey, {
            regionPhase: 'error',
            regionFailure: mismatch,
            regionRecord: { kind: 'error', message: mismatch },
          });
          return;
        }

        patchForKey(currentKey, {
          regionPhase: 'ready',
          region: match,
          regionFailure: null,
          regionRecord: { kind: 'ready', record: match },
        });
        fetchPointsAndWarnings(match.id, currentKey, mode);
      })
      .catch((error: unknown) => {
        if (cancelled || regionRevision.current !== regRev) return;
        const failure = toFailure(error);
        const errorRecord: RegionRecordState =
          error instanceof ApiError
            ? {
                kind: 'error',
                message: error.message,
                requestId: error.requestId,
              }
            : {
                kind: 'error',
                message: 'The region service could not be reached.',
              };
        patchForKey(currentKey, {
          regionPhase: 'error',
          regionFailure: failure.message,
          regionRecord: errorRecord,
        });
      });

    return () => {
      cancelled = true;
      regionRevision.current += 1;
      pointsRevision.current += 1;
      warningsRevision.current += 1;
    };
  }, [regionCode, mode, regionReloadKey, loadManifest, fetchPointsAndWarnings, patchForKey]);

  useEffect(() => {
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
  }, [loadManifest]);

  const reloadRegion = useCallback(() => {
    setRegionReloadKey((value) => value + 1);
  }, []);

  const refreshFeeds = useCallback(
    (options?: RefreshFeedsOptions) => {
      const background = options?.background ?? false;
      const current = activeSnapshotRef.current;

      if (current.region) {
        if (!background) {
          patchForKey(key, {
            points: { kind: 'loading' },
            warnings: { kind: 'loading' },
            manifest: { kind: 'loading' },
          });
        }
        fetchPointsAndWarnings(current.region.id, key, mode);
        void loadManifest();
        return;
      }

      if (current.regionPhase === 'loading') {
        if (!background) {
          patchForKey(key, { manifest: { kind: 'loading' } });
        }
        void loadManifest();
        return;
      }

      setRegionReloadKey((value) => value + 1);
    },
    [fetchPointsAndWarnings, key, loadManifest, mode, patchForKey],
  );

  const value = useMemo<RegionFeedsContextValue>(
    () => ({
      regionCode,
      mode,
      regionPhase: activeSnapshot.regionPhase,
      region: activeSnapshot.region,
      regionFailure: activeSnapshot.regionFailure,
      regionRecord: activeSnapshot.regionRecord,
      points: activeSnapshot.points,
      warnings: activeSnapshot.warnings,
      manifest: activeSnapshot.manifest,
      refreshFeeds,
      reloadRegion,
      refreshManifest: loadManifest,
    }),
    [
      regionCode,
      mode,
      activeSnapshot,
      refreshFeeds,
      reloadRegion,
      loadManifest,
    ],
  );

  return (
    <RegionFeedsContext.Provider value={value}>
      {children}
    </RegionFeedsContext.Provider>
  );
}
