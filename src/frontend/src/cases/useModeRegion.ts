import { useCallback, useEffect, useState } from 'react';
import { ApiError, getRegions, type Mode, type RegionRecord } from '@/lib/api';
import type { LoadFailure } from './format';

/**
 * Resolve the tab's region code to the region UUID of a specific namespace.
 *
 * The LIVE and REPLAY region rows have different ids (D-53), so the queue and
 * detail must resolve the id for the namespace they are reading. The stored
 * state carries the request key: immediately after the code/mode changes the
 * derived state is `loading`, so a previous namespace's id can never be used
 * for one render.
 */
export type ModeRegionState =
  | { kind: 'loading' }
  | { kind: 'ready'; record: RegionRecord }
  | { kind: 'not-found'; code: string }
  | { kind: 'error'; failure: LoadFailure };

interface StoredState {
  key: string;
  value: ModeRegionState;
}

export function useModeRegion(code: string, mode: Mode) {
  const key = `${code}:${mode}`;
  const [attempt, setAttempt] = useState(0);
  const [stored, setStored] = useState<StoredState>({
    key,
    value: { kind: 'loading' },
  });

  useEffect(() => {
    let cancelled = false;
    setStored({ key, value: { kind: 'loading' } });

    getRegions(mode)
      .then((regions) => {
        if (cancelled) return;
        const match = regions.find((region) => region.code === code);
        setStored({
          key,
          value: match
            ? { kind: 'ready', record: match }
            : { kind: 'not-found', code },
        });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        const failure =
          error instanceof ApiError
            ? {
                message: error.message,
                code: error.code,
                status: error.status,
                requestId: error.requestId,
              }
            : {
                message: 'The region service could not be reached.',
                code: 'UNKNOWN',
              };
        setStored({ key, value: { kind: 'error', failure } });
      });

    return () => {
      cancelled = true;
    };
  }, [code, mode, key, attempt]);

  const reload = useCallback(() => setAttempt((value) => value + 1), []);

  return {
    state: stored.key === key ? stored.value : ({ kind: 'loading' } as const),
    reload,
  };
}
