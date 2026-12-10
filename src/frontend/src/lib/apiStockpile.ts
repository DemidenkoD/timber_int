/**
 * Typed global-stockpile client (D-89/D-90, BR-12).
 *
 * Contract (`docs/contracts/openapi.yaml`):
 *   GET   /stockpiles
 *   GET   /regions/{region_id}/stockpiles
 *   PATCH /stockpiles/{stockpile_id}
 *   POST  /stockpiles/{stockpile_id}/movements
 *   GET   /stockpiles/{stockpile_id}/movements
 *
 * Every read and write carries the `mode` query, because LIVE and REPLAY rows
 * are separate namespaces and never mix (C-04). The module reuses the shared
 * `requestJson` wrapper and its `ApiError` type from `lib/api.ts`; `api.ts`
 * stays untouched.
 */

import { ApiError, type Mode } from '@/lib/api';
import { requestJson } from '@/lib/jsonRequest';

/** Contract `StockpileSpecies` — identity only, no catalogue detail. */
export interface StockpileSpecies {
  id: string;
  code: string;
  scientific_name: string;
  common_name: string | null;
}

/** Contract `StockpileRow` — one global row per `(mode, species)`. */
export interface StockpileRow {
  id: string;
  mode: Mode;
  species: StockpileSpecies;
  desired_m3: number;
  in_stock_m3: number;
  on_the_road_m3: number;
  potential_m3: number;
  /** Signed: negative is a surplus and is never clamped. */
  to_acquire_m3: number;
  updated_at: string;
}

/** Contract `StockTotals` — the only global roll-up the server publishes. */
export interface StockTotals {
  species_count: number;
  species_with_gap: number;
  desired_m3: number;
  in_stock_m3: number;
  on_the_road_m3: number;
  potential_m3: number;
  to_acquire_m3: number;
  /** CLOSED cases whose acquired volume could not be attributed to a species. */
  unattributed_closed_cases: number;
  unattributed_acquired_m3: number;
}

export interface StockpileListResponse {
  generated_at: string;
  mode: Mode;
  count: number;
  totals: StockTotals;
  items: StockpileRow[];
}

export interface RegionStockpileRow {
  species: StockpileSpecies;
  desired_m3: number;
}

export interface RegionStockpileListResponse {
  generated_at: string;
  mode: Mode;
  region: { id: string; code: string; name: string };
  count: number;
  items: RegionStockpileRow[];
}

export interface StockpileDesiredUpdate {
  desired_m3: number;
}

export type StockMovementKind = 'PRODUCTION_USE' | 'CORRECTION';

/** Contract `StockMovement` — append-only; no edit or delete path exists. */
export interface StockMovement {
  id: string;
  /** Signed and non-zero: negative consumes, positive restores. */
  quantity_m3: number;
  kind: StockMovementKind;
  reason: string;
  note: string | null;
  reversal_of_id: string | null;
  actor: {
    type: 'USER' | 'SYSTEM' | 'AI';
    id: string | null;
    username: string | null;
  };
  created_at: string;
}

export interface StockMovementCreate {
  quantity_m3: number;
  kind: StockMovementKind;
  reason: string;
  note?: string | null;
  reversal_of_id?: string | null;
}

export interface StockMovementListResponse {
  generated_at: string;
  mode: Mode;
  stockpile_id: string;
  count: number;
  next_offset: number | null;
  items: StockMovement[];
}

function withMode(path: string, mode: Mode): string {
  const separator = path.includes('?') ? '&' : '?';
  return `${path}${separator}mode=${encodeURIComponent(mode)}`;
}

/** GET /stockpiles — global rows and their server-computed totals. */
export function fetchStockpiles(
  mode: Mode = 'LIVE',
  options: { speciesId?: string; signal?: AbortSignal } = {},
): Promise<StockpileListResponse> {
  const params = new URLSearchParams({ mode });
  if (options.speciesId?.trim()) params.set('species_id', options.speciesId.trim());
  return requestJson<StockpileListResponse>(`/stockpiles?${params.toString()}`, {
    ...(options.signal ? { signal: options.signal } : {}),
    fallbackMessage: 'The global stockpile could not be loaded.',
  });
}

/** GET /regions/{region_id}/stockpiles — species identity + desired only. */
export function fetchRegionStockpiles(
  regionId: string,
  mode: Mode = 'LIVE',
  signal?: AbortSignal,
): Promise<RegionStockpileListResponse> {
  return requestJson<RegionStockpileListResponse>(
    withMode(
      `/regions/${encodeURIComponent(regionId)}/stockpiles`,
      mode,
    ),
    {
      ...(signal ? { signal } : {}),
      fallbackMessage: 'The region stock targets could not be loaded.',
    },
  );
}

/** PATCH /stockpiles/{id} — ADMIN/MANAGER only, last write wins. */
export function updateStockpileDesired(
  stockpileId: string,
  desiredM3: number,
  mode: Mode = 'LIVE',
): Promise<StockpileRow> {
  return requestJson<StockpileRow>(
    withMode(`/stockpiles/${encodeURIComponent(stockpileId)}`, mode),
    {
      method: 'PATCH',
      body: { desired_m3: desiredM3 } satisfies StockpileDesiredUpdate,
      fallbackMessage: 'The desired stock target could not be saved.',
    },
  );
}

/** POST /stockpiles/{id}/movements — append one consumption or reversal. */
export function createStockMovement(
  stockpileId: string,
  body: StockMovementCreate,
  mode: Mode = 'LIVE',
): Promise<StockMovement> {
  return requestJson<StockMovement>(
    withMode(`/stockpiles/${encodeURIComponent(stockpileId)}/movements`, mode),
    {
      method: 'POST',
      body,
      fallbackMessage: 'The stock movement could not be recorded.',
    },
  );
}

/** GET /stockpiles/{id}/movements — newest first, pageable. */
export function fetchStockMovements(
  stockpileId: string,
  options: {
    mode?: Mode;
    limit?: number;
    offset?: number;
    signal?: AbortSignal;
  } = {},
): Promise<StockMovementListResponse> {
  const params = new URLSearchParams({
    mode: options.mode ?? 'LIVE',
    limit: String(options.limit ?? 50),
    offset: String(options.offset ?? 0),
  });
  return requestJson<StockMovementListResponse>(
    `/stockpiles/${encodeURIComponent(stockpileId)}/movements?${params.toString()}`,
    {
      ...(options.signal ? { signal: options.signal } : {}),
      fallbackMessage: 'The movement history could not be loaded.',
    },
  );
}

/**
 * The backend publishes the conflict code but not an `available_m3` field on
 * the problem body, so the UI must not invent one. A 409 with this code is
 * still actionable: re-read the row and show the authoritative in-stock value.
 */
export function isInsufficientStockError(error: unknown): error is ApiError {
  return (
    error instanceof ApiError &&
    error.status === 409 &&
    error.code === 'INSUFFICIENT_STOCK'
  );
}
