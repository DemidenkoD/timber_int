/**
 * Fixtures and a fetch stub for the Global Overview tests (T1-37).
 *
 * The stub serves the three reads the screen makes — `/overview/overview`,
 * `/overview/regions`, `/regions` — plus the notification badge, and records the
 * URLs so a test can assert that the period and mode reach the server.
 */

import { vi } from 'vitest';
import type { RegionRecord } from '@/lib/api';
import type {
  Mode,
  OrderPeriod,
  OverviewKpis,
  OverviewRegionRow,
  OverviewRegionsResponse,
  OverviewResponse,
  ReportingScope,
  StockTotals,
  VolumeTotals,
} from '@/lib/apiGlobal';
import { SEEDED_REGIONS } from '@/lib/regions';

export const REGION_IDS: Record<string, string> = {
  'SAM-AMZ': '11111111-1111-1111-1111-111111111111',
  'LAT-GULF': '22222222-2222-2222-2222-222222222222',
  'IND-WGH': '33333333-3333-3333-3333-333333333333',
  'CHN-YUN': '44444444-4444-4444-4444-444444444444',
  'SEA-ISL': '55555555-5555-5555-5555-555555555555',
};

export const MUTATING_NAME =
  /\b(create|edit|approve|reject|delete|transition|close)\b/i;

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json', 'x-request-id': 'test-request' },
  });
}

export function errorResponse(status: number, message: string): Response {
  return jsonResponse(
    { code: `http_${status}`, message, request_id: 'req-error' },
    status,
  );
}

export function regionRecords(mode: Mode = 'LIVE'): RegionRecord[] {
  return SEEDED_REGIONS.map((region) => ({
    id: REGION_IDS[region.code] ?? region.code,
    code: region.code,
    name: region.name,
    parent_id: null,
    active: true,
    mode,
  }));
}

export function totals(overrides: Partial<VolumeTotals> = {}): VolumeTotals {
  return {
    order_count: 2,
    m3_order_count: 2,
    excluded_non_m3_orders: 0,
    target_volume_m3: 100,
    received_volume_m3: 30,
    potential_volume_m3: 15,
    remaining_volume_m3: 55,
    progress_state: 'KNOWN',
    ...overrides,
  };
}

export function unknownTotals(overrides: Partial<VolumeTotals> = {}): VolumeTotals {
  return totals({
    order_count: 1,
    m3_order_count: 0,
    excluded_non_m3_orders: 1,
    target_volume_m3: null,
    received_volume_m3: null,
    potential_volume_m3: null,
    remaining_volume_m3: null,
    progress_state: 'UNKNOWN',
    ...overrides,
  });
}

export const PARTIAL_NOTE =
  'Reporting is limited to 2 of 5 operational regions; absence of a row is not an all-clear.';
export const COMPLETE_NOTE = 'All operational regions in this mode are included.';
export const EMPTY_NOTE =
  "No operational region is in the caller's scope; this report is empty, not an all-clear.";

export function scope(overrides: Partial<ReportingScope> = {}): ReportingScope {
  return {
    regions_included: [REGION_IDS['SAM-AMZ']!, REGION_IDS['LAT-GULF']!],
    scope_complete: false,
    coverage_note: PARTIAL_NOTE,
    ...overrides,
  };
}

export function kpis(overrides: Partial<OverviewKpis> = {}): OverviewKpis {
  return {
    regions_included: 2,
    open_cases: 4,
    awaiting_approval: 1,
    closed_cases: 6,
    successful_cases: 3,
    failed_cases: 3,
    impactful_alerts: 2,
    advisory_alerts: 1,
    context_events: 1,
    stock_species_with_gap: 3,
    ...overrides,
  };
}

export function stockTotals(overrides: Partial<StockTotals> = {}): StockTotals {
  return {
    species_count: 8,
    species_with_gap: 3,
    desired_m3: 60,
    in_stock_m3: 20,
    on_the_road_m3: 5,
    potential_m3: 4,
    to_acquire_m3: 35,
    unattributed_closed_cases: 0,
    unattributed_acquired_m3: 0,
    ...overrides,
  };
}

export interface OverviewFixtureOptions {
  scope?: Partial<ReportingScope>;
  kpis?: Partial<OverviewKpis>;
  stock?: Partial<StockTotals>;
  mode?: Mode;
  generatedAt?: string;
}

export function overviewFixture(options: OverviewFixtureOptions = {}): OverviewResponse {
  return {
    generated_at: options.generatedAt ?? '2026-12-07T10:00:00Z',
    mode: options.mode ?? 'LIVE',
    scope: scope(options.scope),
    kpis: kpis(options.kpis),
    stock: stockTotals(options.stock),
  };
}

export function regionRow(
  code: string,
  overrides: Partial<OverviewRegionRow> = {},
): OverviewRegionRow {
  const definition = SEEDED_REGIONS.find((region) => region.code === code);
  const base: OverviewRegionRow = {
    region_id: REGION_IDS[code] ?? code,
    region_code: code,
    region_name: definition?.name ?? code,
    open_cases: 2,
    closed_cases: 1,
    successful_cases: 1,
    failed_cases: 0,
    success_rate: 1,
    impactful_alerts: 1,
    advisory_alerts: 1,
    stockpile_species_with_gap: 1,
    last_activity_at: '2026-12-06T09:00:00Z',
    /** @deprecated v0.2 compatibility for the unowned Global → Regions screen. */
    open_orders: 1,
    orders: totals(),
  };
  return { ...base, ...overrides };
}

export function defaultScopeRows(period: OrderPeriod = 'MONTH'): OverviewRegionRow[] {
  const target = period === 'QUARTER' ? 250 : period === 'YEAR' ? 400 : 100;
  return [
    regionRow('SAM-AMZ', {
      open_cases: 3,
      closed_cases: 2,
      successful_cases: 2,
      failed_cases: 1,
      success_rate: 2 / 3,
      impactful_alerts: 4,
      advisory_alerts: 2,
      stockpile_species_with_gap: 3,
      open_orders: 2,
      last_activity_at: '2026-12-06T09:00:00Z',
      orders: totals({
        target_volume_m3: target,
        received_volume_m3: 30,
        potential_volume_m3: 15,
        remaining_volume_m3: target - 45,
      }),
    }),
    regionRow('LAT-GULF', {
      open_cases: 1,
      closed_cases: 0,
      successful_cases: 0,
      failed_cases: 0,
      success_rate: null,
      impactful_alerts: 0,
      advisory_alerts: 1,
      stockpile_species_with_gap: 0,
      open_orders: 1,
      last_activity_at: null,
      orders: unknownTotals(),
    }),
  ];
}

export function regionsFixture(options: {
  period?: OrderPeriod;
  periodStart?: string;
  periodEnd?: string;
  items?: OverviewRegionRow[];
  scope?: Partial<ReportingScope>;
  mode?: Mode;
} = {}): OverviewRegionsResponse {
  const period = options.period ?? 'MONTH';
  const periodStart =
    options.periodStart ??
    (period === 'QUARTER' ? '2026-10-01' : period === 'YEAR' ? '2026-01-01' : '2026-12-01');
  const periodEnd =
    options.periodEnd ??
    (period === 'YEAR' ? '2026-12-31' : period === 'QUARTER' ? '2026-12-31' : '2026-12-31');
  const items = options.items ?? defaultScopeRows(period);
  return {
    generated_at: '2026-12-07T10:00:00Z',
    mode: options.mode ?? 'LIVE',
    scope: scope(options.scope),
    as_of: '2026-12-07T10:00:00Z',
    count: items.length,
    items,
    // @deprecated v0.2 compatibility echo for the unowned Global → Regions page.
    period,
    period_start: periodStart,
    period_end: periodEnd,
  };
}

export type StubHandler = (url: URL, call: number) => Response | Promise<Response>;

export interface GlobalFetchStub {
  calls: {
    overview: URL[];
    regions: URL[];
    directory: URL[];
  };
  fetchMock: ReturnType<typeof vi.fn>;
}

export function stubGlobalFetch(
  handlers: {
    overview?: StubHandler;
    regions?: StubHandler;
    directory?: StubHandler;
  } = {},
): GlobalFetchStub {
  const calls: GlobalFetchStub['calls'] = {
    overview: [],
    regions: [],
    directory: [],
  };

  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost');

    if (url.pathname === '/api/v1/overview/overview') {
      calls.overview.push(url);
      const mode: Mode = url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
      return handlers.overview
        ? handlers.overview(url, calls.overview.length)
        : jsonResponse(overviewFixture({ mode }));
    }
    if (url.pathname === '/api/v1/overview/regions') {
      calls.regions.push(url);
      if (handlers.regions) return handlers.regions(url, calls.regions.length);
      const period = (url.searchParams.get('period') ?? 'MONTH') as OrderPeriod;
      const mode: Mode = url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
      return jsonResponse(
        regionsFixture({
          period,
          mode,
          periodStart: url.searchParams.get('period_start') ?? undefined,
        }),
      );
    }
    if (url.pathname === '/api/v1/regions') {
      calls.directory.push(url);
      return handlers.directory
        ? handlers.directory(url, calls.directory.length)
        : jsonResponse(regionRecords(url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE'));
    }
    if (url.pathname === '/api/v1/notifications') {
      return jsonResponse({
        count: 0,
        total: 0,
        page: 1,
        page_size: 1,
        unread_total: 0,
        items: [],
      });
    }
    return errorResponse(404, 'Test stub: endpoint not configured.');
  });

  vi.stubGlobal('fetch', fetchMock);
  return { calls, fetchMock };
}
