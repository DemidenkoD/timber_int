import { useEffect, useState } from 'react';
import { ApiError, getRegions, type RegionRecord } from '@/lib/api';

/**
 * The regions the caller may choose for a quick-open case.
 *
 * The server scopes `GET /regions`, so the list is exactly the caller's
 * permitted regions (the UI never widens it from local configuration). A
 * failed read is UNKNOWN, never an empty "no regions" claim.
 */
export type PermittedRegionsState =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'ready'; regions: RegionRecord[] }
  | { kind: 'error'; message: string };

export function usePermittedRegions(enabled: boolean): PermittedRegionsState {
  const [state, setState] = useState<PermittedRegionsState>({
    kind: enabled ? 'loading' : 'idle',
  });

  useEffect(() => {
    if (!enabled) {
      setState({ kind: 'idle' });
      return undefined;
    }
    let cancelled = false;
    setState({ kind: 'loading' });

    getRegions('LIVE')
      .then((regions) => {
        if (!cancelled) setState({ kind: 'ready', regions });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setState({
          kind: 'error',
          message:
            error instanceof ApiError
              ? error.message
              : 'The region list could not be reached.',
        });
      });

    return () => {
      cancelled = true;
    };
  }, [enabled]);

  return state;
}
