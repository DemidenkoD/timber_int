/** Shared provider/feed health vocabulary used by the workspace and the map. */
export type FeedState = 'FRESH' | 'STALE' | 'PARTIAL' | 'FAILED' | 'UNKNOWN';

/** Map a provider-like state onto the four UI freshness states plus UNKNOWN. */
export function normalizeFeedState(raw: string | null | undefined): FeedState {
  const value = (raw ?? '').toUpperCase();
  switch (value) {
    case 'OK':
    case 'FRESH':
    case 'SUCCESS':
    case 'HEALTHY':
      return 'FRESH';
    case 'STALE':
      return 'STALE';
    case 'PARTIAL':
    case 'DEGRADED':
    case 'WARN':
    case 'WARNING':
      return 'PARTIAL';
    case 'FAILED':
    case 'FAILURE':
    case 'ERROR':
    case 'DOWN':
      return 'FAILED';
    default:
      return 'UNKNOWN';
  }
}
