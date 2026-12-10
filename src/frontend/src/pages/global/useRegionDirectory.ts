/**
 * Region directory for the global reporting screens.
 *
 * The `/overview/*` envelopes carry region UUIDs only (so an envelope can never
 * disagree with a row's `region_id`); codes and names come from the existing
 * `GET /regions` read. This hook reuses the caller's server-issued region scope
 * as a second filter, so a directory row outside that scope is never shown.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { getRegions, type RegionRecord } from '@/lib/api';
import type { Mode } from '@/lib/api';
import { useAuth } from '@/state/auth';
import {
  isAbort,
  toFailure,
  type Loadable,
  type LoadFailure,
} from '@/pages/global/reporting';

export interface RegionDirectory {
  /** Directory rows inside the caller's permitted region scope. */
  records: RegionRecord[];
  permittedCodes: ReadonlySet<string>;
  state: Loadable<RegionRecord[]>;
  failure: LoadFailure | null;
  pending: boolean;
  reload: () => void;
}

export function useRegionDirectory(mode: Mode): RegionDirectory {
  const auth = useAuth();
  const [state, setState] = useState<Loadable<RegionRecord[]>>({ kind: 'loading' });
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    setState({ kind: 'loading' });

    getRegions(mode)
      .then((data) => {
        if (!cancelled) setState({ kind: 'loaded', data });
      })
      .catch((error: unknown) => {
        if (cancelled || isAbort(error)) return;
        setState({ kind: 'error', failure: toFailure(error) });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [mode, reloadKey]);

  const permittedCodes = useMemo(
    () => new Set(auth.regions.map((region) => region.code)),
    [auth.regions],
  );

  const records = useMemo(
    () =>
      (state.kind === 'loaded' ? state.data : []).filter((region) =>
        permittedCodes.has(region.code),
      ),
    [state, permittedCodes],
  );

  const reload = useCallback(() => setReloadKey((value) => value + 1), []);

  return {
    records,
    permittedCodes,
    state,
    failure: state.kind === 'error' ? state.failure : null,
    pending: state.kind === 'loading',
    reload,
  };
}
