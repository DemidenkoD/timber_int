import { useCallback, useEffect, useRef, useState } from 'react';
import { getCaseDetail, type CaseDetailResponse, type Mode } from '@/lib/api';
import { toFailure, type LoadFailure } from './format';

export type CaseDetailLoad =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'loaded'; data: CaseDetailResponse }
  | { kind: 'error'; failure: LoadFailure };

interface StoredState {
  key: string;
  value: CaseDetailLoad;
}

/**
 * Load one case detail and re-read it after a mutation.
 *
 * The first load shows a loading state; a refresh keeps the current data on
 * screen (so a form does not unmount and lose the operator's input) and exposes
 * `refreshing`/`refreshFailure` instead. A refresh failure never invents a
 * newer version: the old data stays and the banner tells the operator it may be
 * stale.
 */
export function useCaseDetail(
  caseId: string | undefined,
  mode: Mode,
  regionId: string | null,
) {
  const key = `${caseId ?? ''}:${mode}:${regionId ?? ''}`;
  const loadedKey = useRef<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [stored, setStored] = useState<StoredState>({
    key,
    value: { kind: 'idle' },
  });
  const [refreshing, setRefreshing] = useState(false);
  const [refreshFailure, setRefreshFailure] = useState<LoadFailure | null>(null);

  useEffect(() => {
    if (!caseId || !regionId) {
      setStored({ key, value: { kind: 'loading' } });
      setRefreshing(false);
      return;
    }

    let cancelled = false;
    const hadData = loadedKey.current === key;
    if (!hadData) {
      setStored({ key, value: { kind: 'loading' } });
    }
    setRefreshing(hadData);
    setRefreshFailure(null);

    getCaseDetail(caseId, mode)
      .then((data) => {
        if (cancelled) return;
        loadedKey.current = key;
        setStored({ key, value: { kind: 'loaded', data } });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        const failure = toFailure(error);
        if (hadData) {
          setRefreshFailure(failure);
        } else {
          loadedKey.current = null;
          setStored({ key, value: { kind: 'error', failure } });
        }
      })
      .finally(() => {
        if (!cancelled) setRefreshing(false);
      });

    return () => {
      cancelled = true;
    };
  }, [caseId, mode, regionId, key, reloadKey]);

  const refresh = useCallback(() => setReloadKey((value) => value + 1), []);

  return {
    state: stored.key === key ? stored.value : ({ kind: 'loading' } as const),
    refreshing,
    refreshFailure,
    refresh,
  };
}
