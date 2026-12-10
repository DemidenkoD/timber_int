import { useCallback, useEffect, useState } from 'react';
import { ApiError, getRegions, type Mode, type RegionRecord } from '@/lib/api';
import { useSharedRegionFeeds } from '@/shell/RegionFeedsContext';

/**
 * Resolve the tab's region code to the API record (which carries the UUID and,
 * where the backend supplies it, broad operational geometry).
 *
 * The persistent region tabs are code-based (`/r/{code}`); every operational
 * endpoint takes the region UUID as a path segment. This hook is the single
 * place where the two meet, so the workspace surfaces cannot disagree about the
 * active region. It never substitutes a different region: an unknown code is
 * `not-found`, not "first region wins".
 */
export type RegionRecordState =
  | { kind: 'loading' }
  | { kind: 'ready'; record: RegionRecord }
  | { kind: 'not-found'; code: string }
  | { kind: 'error'; message: string; requestId?: string };

export interface UseRegionRecord {
  state: RegionRecordState;
  reload: () => void;
}

export function useRegionRecord(
  code: string,
  mode: Mode = 'LIVE',
): UseRegionRecord {
  const shared = useSharedRegionFeeds();
  const useShared =
    shared !== null && shared.regionCode === code && shared.mode === mode;

  const [state, setState] = useState<RegionRecordState>({ kind: 'loading' });
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    if (useShared) return undefined;

    let cancelled = false;
    setState({ kind: 'loading' });

    getRegions(mode)
      .then((regions) => {
        if (cancelled) return;
        const match = regions.find((region) => region.code === code);
        setState(
          match
            ? { kind: 'ready', record: match }
            : { kind: 'not-found', code },
        );
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        if (error instanceof ApiError) {
          setState({
            kind: 'error',
            message: error.message,
            requestId: error.requestId,
          });
        } else {
          setState({
            kind: 'error',
            message: 'The region service could not be reached.',
          });
        }
      });

    return () => {
      cancelled = true;
    };
  }, [code, mode, reloadKey, useShared]);

  const reload = useCallback(() => {
    setReloadKey((value) => value + 1);
  }, []);

  if (useShared) {
    return { state: shared.regionRecord, reload: shared.reloadRegion };
  }

  return { state, reload };
}
