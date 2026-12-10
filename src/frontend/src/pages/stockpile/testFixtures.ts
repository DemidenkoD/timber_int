/**
 * Contract-shaped fixtures for the stockpile page tests. They are not imported
 * by the application; each test file wires its own fetch stub around them.
 */

import type { RegionRecord } from '@/lib/api';
import type {
  RegionStockpileListResponse,
  StockMovement,
  StockpileListResponse,
  StockpileRow,
  StockTotals,
} from '@/lib/apiStockpile';
import { SEEDED_REGIONS } from '@/lib/regions';

export const REGION_IDS: Record<string, string> = {
  'SAM-AMZ': 'region-amz',
  'LAT-GULF': 'region-gulf',
  'IND-WGH': 'region-india',
  'CHN-YUN': 'region-china',
  'SEA-ISL': 'region-sea',
};

export function regionRecords(mode: 'LIVE' | 'REPLAY' = 'LIVE'): RegionRecord[] {
  return SEEDED_REGIONS.map((region) => ({
    id: REGION_IDS[region.code] ?? region.code,
    code: region.code,
    name: region.name,
    parent_id: null,
    active: true,
    mode,
  }));
}

export function stockRow(overrides: Partial<StockpileRow> = {}): StockpileRow {
  return {
    id: 'stockpile-1',
    mode: 'LIVE',
    species: {
      id: 'species-1',
      code: 'SWI-MAC',
      scientific_name: 'Swietenia macrophylla',
      common_name: 'Big-leaf mahogany',
    },
    desired_m3: 100,
    in_stock_m3: 40,
    on_the_road_m3: 10,
    potential_m3: 20,
    to_acquire_m3: 50,
    updated_at: '2026-12-09T10:00:00Z',
    ...overrides,
  };
}

export function stockTotals(overrides: Partial<StockTotals> = {}): StockTotals {
  return {
    species_count: 1,
    species_with_gap: 1,
    desired_m3: 100,
    in_stock_m3: 40,
    on_the_road_m3: 10,
    potential_m3: 20,
    to_acquire_m3: 50,
    unattributed_closed_cases: 0,
    unattributed_acquired_m3: 0,
    ...overrides,
  };
}

export function stockList(
  overrides: Partial<StockpileListResponse> = {},
): StockpileListResponse {
  const items = overrides.items ?? [stockRow()];
  return {
    generated_at: '2026-12-09T10:00:00Z',
    mode: 'LIVE',
    count: items.length,
    totals: stockTotals(),
    items,
    ...overrides,
  };
}

export function regionStockList(
  overrides: Partial<RegionStockpileListResponse> = {},
): RegionStockpileListResponse {
  const items = overrides.items ?? [
    {
      species: {
        id: 'species-1',
        code: 'SWI-MAC',
        scientific_name: 'Swietenia macrophylla',
        common_name: 'Big-leaf mahogany',
      },
      desired_m3: 100,
    },
    {
      species: {
        id: 'species-2',
        code: 'HND-IPE',
        scientific_name: 'Handroanthus spp.',
        common_name: null,
      },
      desired_m3: 35.5,
    },
  ];
  return {
    generated_at: '2026-12-09T10:00:00Z',
    mode: 'LIVE',
    region: { id: REGION_IDS['SAM-AMZ']!, code: 'SAM-AMZ', name: 'Amazon' },
    count: items.length,
    items,
    ...overrides,
  };
}

export function movement(overrides: Partial<StockMovement> = {}): StockMovement {
  return {
    id: 'movement-1',
    quantity_m3: -4,
    kind: 'PRODUCTION_USE',
    reason: 'Production batch',
    note: null,
    reversal_of_id: null,
    actor: { type: 'USER', id: 'user-1', username: 'operator' },
    created_at: '2026-12-09T10:00:00Z',
    ...overrides,
  };
}

export function movementList(
  items: StockMovement[] = [],
  nextOffset: number | null = null,
) {
  return {
    generated_at: '2026-12-09T10:30:00Z',
    mode: 'LIVE',
    stockpile_id: 'stockpile-1',
    count: items.length,
    next_offset: nextOffset,
    items,
  };
}

export function notificationsBody() {
  return {
    count: 0,
    total: 0,
    page: 1,
    page_size: 1,
    unread_total: 0,
    items: [],
  };
}
