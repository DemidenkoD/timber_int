import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  createStockMovement,
  fetchRegionStockpiles,
  fetchStockMovements,
  fetchStockpiles,
  isInsufficientStockError,
  updateStockpileDesired,
} from '@/lib/apiStockpile';

const STOCKPILE_ID = '11111111-1111-1111-1111-111111111111';
const REGION_ID = '22222222-2222-2222-2222-222222222222';

function mockFetch(
  handler: (url: string, init?: RequestInit) => Response | Promise<Response>,
) {
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) =>
      handler(String(input), init),
  );
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      'content-type': 'application/json',
      'x-request-id': 'server-request-id',
    },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

function row() {
  return {
    id: STOCKPILE_ID,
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
  };
}

function list() {
  return {
    generated_at: '2026-12-09T10:00:00Z',
    mode: 'LIVE',
    count: 1,
    totals: {
      species_count: 1,
      species_with_gap: 1,
      desired_m3: 100,
      in_stock_m3: 40,
      on_the_road_m3: 10,
      potential_m3: 20,
      to_acquire_m3: 50,
      unattributed_closed_cases: 0,
      unattributed_acquired_m3: 0,
    },
    items: [row()],
  };
}

describe('apiStockpile', () => {
  it('GETs the global list with an explicit mode and optional species filter', async () => {
    const fetchMock = mockFetch(() => json(list()));

    const result = await fetchStockpiles('REPLAY', { speciesId: 'species-1' });

    expect(result).toEqual(list());
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toContain('/api/v1/stockpiles?');
    const parsed = new URL(String(url), 'http://localhost');
    expect(parsed.pathname).toBe('/api/v1/stockpiles');
    expect(parsed.searchParams.get('mode')).toBe('REPLAY');
    expect(parsed.searchParams.get('species_id')).toBe('species-1');
    expect(init?.method ?? 'GET').toBe('GET');
  });

  it('GETs the region projection with the region UUID in the path and mode in the query', async () => {
    const envelope = {
      generated_at: '2026-12-09T10:00:00Z',
      mode: 'REPLAY',
      region: { id: REGION_ID, code: 'SAM-AMZ', name: 'Amazon' },
      count: 1,
      items: [
        {
          species: {
            id: 'species-1',
            code: 'SWI-MAC',
            scientific_name: 'Swietenia macrophylla',
            common_name: null,
          },
          desired_m3: 100,
        },
      ],
    };
    const fetchMock = mockFetch(() => json(envelope));

    const result = await fetchRegionStockpiles(REGION_ID, 'REPLAY');
    expect(result).toEqual(envelope);

    const [url, init] = fetchMock.mock.calls[0]!;
    const parsed = new URL(String(url), 'http://localhost');
    expect(parsed.pathname).toBe(
      `/api/v1/regions/${REGION_ID}/stockpiles`,
    );
    expect(parsed.searchParams.get('mode')).toBe('REPLAY');
    expect(init?.method ?? 'GET').toBe('GET');
  });

  it('PATCHes only desired_m3, mode-scoped, and returns the recomputed row', async () => {
    const updated = { ...row(), desired_m3: 120, to_acquire_m3: 70 };
    const fetchMock = mockFetch(() => json(updated));

    const result = await updateStockpileDesired(STOCKPILE_ID, 120, 'REPLAY');
    expect(result).toEqual(updated);

    const [url, init] = fetchMock.mock.calls[0]!;
    const parsed = new URL(String(url), 'http://localhost');
    expect(parsed.pathname).toBe(`/api/v1/stockpiles/${STOCKPILE_ID}`);
    expect(parsed.searchParams.get('mode')).toBe('REPLAY');
    expect(init?.method).toBe('PATCH');
    expect(JSON.parse(String(init?.body))).toEqual({ desired_m3: 120 });
  });

  it('POSTs one production-use movement with a negative quantity and no invented fields', async () => {
    const movement = {
      id: 'movement-1',
      quantity_m3: -4,
      kind: 'PRODUCTION_USE',
      reason: 'Production batch',
      note: null,
      reversal_of_id: null,
      actor: { type: 'USER', id: 'user-1', username: 'operator' },
      created_at: '2026-12-09T10:00:00Z',
    };
    const fetchMock = mockFetch(() => json(movement, 201));

    const result = await createStockMovement(
      STOCKPILE_ID,
      {
        quantity_m3: -4,
        kind: 'PRODUCTION_USE',
        reason: 'Production batch',
      },
      'LIVE',
    );
    expect(result).toEqual(movement);

    const [url, init] = fetchMock.mock.calls[0]!;
    const parsed = new URL(String(url), 'http://localhost');
    expect(parsed.pathname).toBe(
      `/api/v1/stockpiles/${STOCKPILE_ID}/movements`,
    );
    expect(parsed.searchParams.get('mode')).toBe('LIVE');
    expect(init?.method).toBe('POST');
    expect(JSON.parse(String(init?.body))).toEqual({
      quantity_m3: -4,
      kind: 'PRODUCTION_USE',
      reason: 'Production batch',
    });
  });

  it('posts a correction with reversal_of_id and the exact opposite positive quantity', async () => {
    const fetchMock = mockFetch(() =>
      json(
        {
          id: 'movement-2',
          quantity_m3: 4,
          kind: 'CORRECTION',
          reason: 'Wrong batch',
          note: null,
          reversal_of_id: 'movement-1',
          actor: { type: 'USER', id: 'user-1', username: 'operator' },
          created_at: '2026-12-09T10:05:00Z',
        },
        201,
      ),
    );

    await createStockMovement(
      STOCKPILE_ID,
      {
        quantity_m3: 4,
        kind: 'CORRECTION',
        reason: 'Wrong batch',
        reversal_of_id: 'movement-1',
      },
      'REPLAY',
    );

    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toContain(`/stockpiles/${STOCKPILE_ID}/movements?mode=REPLAY`);
    expect(JSON.parse(String(init?.body))).toEqual({
      quantity_m3: 4,
      kind: 'CORRECTION',
      reason: 'Wrong batch',
      reversal_of_id: 'movement-1',
    });
  });

  it('GETs movement history with limit, offset and mode', async () => {
    const envelope = {
      generated_at: '2026-12-09T10:00:00Z',
      mode: 'REPLAY',
      stockpile_id: STOCKPILE_ID,
      count: 2,
      next_offset: 50,
      items: [],
    };
    const fetchMock = mockFetch(() => json(envelope));

    await fetchStockMovements(STOCKPILE_ID, {
      mode: 'REPLAY',
      limit: 25,
      offset: 50,
    });

    const parsed = new URL(String(fetchMock.mock.calls[0]![0]), 'http://localhost');
    expect(parsed.pathname).toBe(
      `/api/v1/stockpiles/${STOCKPILE_ID}/movements`,
    );
    expect(parsed.searchParams.get('mode')).toBe('REPLAY');
    expect(parsed.searchParams.get('limit')).toBe('25');
    expect(parsed.searchParams.get('offset')).toBe('50');
  });

  it('preserves the server INSUFFICIENT_STOCK code, message and request id', async () => {
    mockFetch(() =>
      json(
        {
          code: 'INSUFFICIENT_STOCK',
          message: 'The movement would make in_stock_m3 negative',
          request_id: 'req-insufficient',
        },
        409,
      ),
    );

    const failure = await createStockMovement(
      STOCKPILE_ID,
      {
        quantity_m3: -10,
        kind: 'PRODUCTION_USE',
        reason: 'Overdraw',
      },
      'LIVE',
    ).catch((error: unknown) => error);

    expect(failure).toMatchObject({
      status: 409,
      code: 'INSUFFICIENT_STOCK',
      message: 'The movement would make in_stock_m3 negative',
      requestId: 'req-insufficient',
    });
    expect(isInsufficientStockError(failure)).toBe(true);
  });

  it('does not label an unrelated 409 as insufficient stock', async () => {
    mockFetch(() =>
      json(
        {
          code: 'MOVEMENT_ALREADY_REVERSED',
          message: 'This movement is already reversed',
          request_id: 'req-reversed',
        },
        409,
      ),
    );

    const failure = await createStockMovement(
      STOCKPILE_ID,
      {
        quantity_m3: 10,
        kind: 'CORRECTION',
        reason: 'Duplicate correction',
        reversal_of_id: 'movement-1',
      },
      'LIVE',
    ).catch((error: unknown) => error);

    expect(isInsufficientStockError(failure)).toBe(false);
  });
});
