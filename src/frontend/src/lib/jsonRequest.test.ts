import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '@/lib/api';
import { requestJson } from '@/lib/jsonRequest';

function stubFetch(
  handler: (url: string, init?: RequestInit) => Response | Promise<Response>,
) {
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) =>
      handler(String(input), init),
  );
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('requestJson', () => {
  it('turns a problem envelope into an ApiError with the status and verbatim code/message', async () => {
    stubFetch(
      () =>
        new Response(
          JSON.stringify({
            code: 'STALE_VERSION',
            message: 'The case version is stale; reload and try again.',
            request_id: 'req-409',
          }),
          {
            status: 409,
            headers: { 'content-type': 'application/json' },
          },
        ),
    );

    await expect(requestJson('/cases/case-1')).rejects.toMatchObject({
      status: 409,
      code: 'STALE_VERSION',
      message: 'The case version is stale; reload and try again.',
      requestId: 'req-409',
    });
    await expect(requestJson('/cases/case-1')).rejects.toBeInstanceOf(ApiError);
  });

  it('uses a non-JSON error body as the message', async () => {
    stubFetch(
      () =>
        new Response('upstream connection refused', {
          status: 502,
          headers: { 'content-type': 'text/plain' },
        }),
    );

    await expect(requestJson('/workspace')).rejects.toMatchObject({
      status: 502,
      code: 'http_502',
      message: 'upstream connection refused',
    });
  });

  it('wraps a network failure as a status-0 ApiError', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('fetch failed');
      }),
    );

    await expect(requestJson('/workspace')).rejects.toMatchObject({
      status: 0,
      code: 'network_error',
    });
  });

  it('returns parsed JSON on success and sends the JSON body verbatim', async () => {
    const fetchMock = stubFetch(
      () =>
        new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        }),
    );

    const result = await requestJson<{ ok: boolean }>('/cases', {
      method: 'POST',
      body: { reason: 'Storm damage assessment', species_lines: [] },
    });

    expect(result).toEqual({ ok: true });
    const [, init] = fetchMock.mock.calls[0]!;
    expect(init?.method).toBe('POST');
    expect(JSON.parse(String(init?.body))).toEqual({
      reason: 'Storm damage assessment',
      species_lines: [],
    });
  });
});
