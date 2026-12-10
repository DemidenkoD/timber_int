import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '@/lib/api';
import { getAlertDetail, getWorkspace } from '@/lib/apiWorkspace';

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
    headers: { 'content-type': 'application/json' },
  });
}

function urls(fetchMock: ReturnType<typeof mockFetch>): string[] {
  return fetchMock.mock.calls.map(([input]) => String(input));
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('apiWorkspace', () => {
  it('queries the workspace with window, tier, as_of and mode', async () => {
    const fetchMock = mockFetch(() => json({}));

    await getWorkspace('region-1', {
      window: 'next_72h',
      tier: 'ALL',
      asOf: '2026-12-07T12:00:00.000Z',
      mode: 'REPLAY',
    });

    const url = urls(fetchMock)[0]!;
    expect(url).toContain('/regions/region-1/workspace?');
    expect(url).toContain('window=next_72h');
    expect(url).toContain('tier=ALL');
    expect(url).toContain('as_of=2026-12-07T12%3A00%3A00.000Z');
    expect(url).toContain('mode=REPLAY');
  });

  it('omits as_of unless the user picked a reference instant', async () => {
    const fetchMock = mockFetch(() => json({}));

    await getWorkspace('region-1');

    const url = urls(fetchMock)[0]!;
    expect(url).toContain('window=now');
    expect(url).toContain('tier=IMPACTFUL');
    expect(url).toContain('mode=LIVE');
    expect(url).not.toContain('as_of=');
  });

  it('encodes the region and alert identifiers on detail reads', async () => {
    const fetchMock = mockFetch(() => json({}));

    await getAlertDetail('region/one', 'alert two', 'LIVE');

    const url = urls(fetchMock)[0]!;
    expect(url).toContain('/regions/region%2Fone/alerts/alert%20two?');
    expect(url).toContain('mode=LIVE');
  });

  it('preserves the server error code and message verbatim', async () => {
    mockFetch(() =>
      json(
        {
          code: 'FORBIDDEN',
          message: 'Region is outside your assigned scope',
          request_id: 'req-403',
        },
        403,
      ),
    );

    await expect(getWorkspace('region-1')).rejects.toMatchObject({
      status: 403,
      code: 'FORBIDDEN',
      message: 'Region is outside your assigned scope',
      requestId: 'req-403',
    });
    await expect(getWorkspace('region-1')).rejects.toBeInstanceOf(ApiError);
  });
});
