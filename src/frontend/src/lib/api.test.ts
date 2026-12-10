import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  ApiError,
  API_BASE_URL,
  getCurrentUser,
  getRegionAlerts,
  getRegionCaseQueue,
  getRegions,
  login,
  onUnauthorized,
  setAccessToken,
} from '@/lib/api';

function jsonResponse(
  body: unknown,
  status = 200,
  headers: Record<string, string> = {},
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      'content-type': 'application/json',
      ...headers,
    },
  });
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('API client', () => {
  it('posts credentials same-origin with a request id and no bearer token', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({ access_token: 'access-token', token_type: 'bearer' }, 200, {
        'x-request-id': 'srv-1',
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const result = await login({
      username: 'analyst',
      password: 'demo-password',
    });
    expect(result.access_token).toBe('access-token');

    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe(`${API_BASE_URL}/auth/login`);
    expect(init).toMatchObject({
      method: 'POST',
      credentials: 'include',
    });
    // `LoginRequest` is `extra="forbid"`: the body must be exactly these two
    // keys, never `email` or a client-chosen `role`.
    expect(JSON.parse(String(init?.body))).toStrictEqual({
      username: 'analyst',
      password: 'demo-password',
    });
    const headers = new Headers(init?.headers);
    expect(headers.get('content-type')).toBe('application/json');
    expect(headers.get('x-request-id')).toBeTruthy();
    expect(headers.get('authorization')).toBeNull();
  });

  it('attaches the in-memory bearer token to authenticated reads', async () => {
    setAccessToken('memory-only-token');
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse([{ id: 'r1', code: 'SAM-AMZ' }]));
    vi.stubGlobal('fetch', fetchMock);

    await getRegions('REPLAY');

    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe(`${API_BASE_URL}/regions?mode=REPLAY`);
    const headers = new Headers(init?.headers);
    expect(headers.get('authorization')).toBe('Bearer memory-only-token');
  });

  it('requests region internal alerts with repeatable status and mode', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        region_id: 'r1',
        region_code: 'SAM-AMZ',
        mode: 'REPLAY',
        generated_at: '2026-12-06T09:00:00Z',
        count: 0,
        items: [],
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await getRegionAlerts(
      'r1',
      { status: ['ACTIVE', 'UPDATED'], since: '2026-12-01T00:00:00Z' },
      'REPLAY',
    );

    const [url] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe(
      `${API_BASE_URL}/regions/r1/alerts?status=ACTIVE&status=UPDATED&since=2026-12-01T00%3A00%3A00Z&mode=REPLAY`,
    );
  });

  it('defaults internal-alert reads to LIVE with no status filter', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        region_id: 'r1',
        region_code: 'SAM-AMZ',
        mode: 'LIVE',
        generated_at: '2026-12-06T09:00:00Z',
        count: 0,
        items: [],
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await getRegionAlerts('r1');

    const [url] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe(`${API_BASE_URL}/regions/r1/alerts?mode=LIVE`);
  });

  it('maps a rate-limit response to a typed ApiError with retry guidance', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          code: 'rate_limited',
          message: 'Too many sign-in attempts.',
          request_id: 'req-rate',
        },
        429,
        { 'retry-after': '42' },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    await expect(
      login({ username: 'analyst', password: 'wrong' }),
    ).rejects.toMatchObject({
      name: 'ApiError',
      status: 429,
      code: 'rate_limited',
      requestId: 'req-rate',
      retryAfterSeconds: 42,
    });
  });

  it('reports 401 on a protected read and falls back to a safe network error', async () => {
    const onUnauthorizedSpy = vi.fn();
    const unsubscribe = onUnauthorized(onUnauthorizedSpy);
    setAccessToken('stale-token');

    const unauthorized = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          code: 'unauthorized',
          message: 'Session expired.',
          request_id: 'req-unauthorized',
        },
        401,
      ),
    );
    vi.stubGlobal('fetch', unauthorized);
    await expect(getCurrentUser()).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorizedSpy).toHaveBeenCalledTimes(1);
    unsubscribe();

    const networkFailure = vi.fn().mockRejectedValue(new TypeError('offline'));
    vi.stubGlobal('fetch', networkFailure);
    await expect(getCurrentUser()).rejects.toMatchObject({
      status: 0,
      code: 'network_error',
    });
  });

  it('sends the derived outcome group on the region case queue', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        region: { id: 'r1', code: 'SAM-AMZ', name: 'Amazon' },
        count: 0,
        items: [],
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await getRegionCaseQueue('r1', {
      mode: 'LIVE',
      outcome_group: 'success',
      status: 'CLOSED',
    });

    const [url] = fetchMock.mock.calls[0]!;
    const parsed = new URL(String(url), 'http://localhost');
    expect(parsed.pathname).toBe('/api/v1/regions/r1/cases');
    expect(parsed.searchParams.get('outcome_group')).toBe('success');
    expect(parsed.searchParams.get('status')).toBe('CLOSED');
    expect(parsed.searchParams.get('mode')).toBe('LIVE');
  });
});
