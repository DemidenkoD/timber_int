export type DataStatus =
  | 'LOADING'
  | 'FRESH'
  | 'STALE'
  | 'PARTIAL'
  | 'ERROR'
  | 'UNKNOWN';

export const DATA_STATUS_LABELS: Record<DataStatus, string> = {
  LOADING: 'Loading',
  FRESH: 'Fresh',
  STALE: 'Stale',
  PARTIAL: 'Partial',
  ERROR: 'Error',
  UNKNOWN: 'Unknown',
};
