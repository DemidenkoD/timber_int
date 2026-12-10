import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  createCase,
  setAwardedContractor,
  updateSpeciesLines,
} from '@/lib/apiCases';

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

function caseResponse(overrides: Record<string, unknown> = {}) {
  return {
    id: 'case-1',
    case_key: 'CASE-1',
    reference: 'AMZ-MAH-0001',
    status: 'OPEN',
    region_id: 'region-1',
    priority_score: 0,
    version: 1,
    mode: 'LIVE',
    species_lines: [],
    outcome: 'ONGOING',
    awarded_contractor: null,
    point: null,
    ...overrides,
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('apiCases', () => {
  it('posts exactly one multi-species payload to /cases', async () => {
    const fetchMock = mockFetch(() => json(caseResponse(), 201));

    await createCase({
      region_id: 'region-1',
      alert_id: 'alert-1',
      reason: 'Storm damage investigation',
      species_lines: [
        { species_id: 'sp-1', expected_volume_m3: 12.5 },
        { species_id: 'sp-2', expected_volume_m3: null },
      ],
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toContain('/cases');
    expect(init?.method).toBe('POST');
    expect(JSON.parse(String(init?.body))).toEqual({
      region_id: 'region-1',
      alert_id: 'alert-1',
      reason: 'Storm damage investigation',
      species_lines: [
        { species_id: 'sp-1', expected_volume_m3: 12.5 },
        { species_id: 'sp-2', expected_volume_m3: null },
      ],
    });
  });

  it('replaces species lines with the case version token', async () => {
    const fetchMock = mockFetch(() => json(caseResponse()));

    await updateSpeciesLines(
      'case-1',
      {
        version: 4,
        lines: [
          { id: 'line-1', species_id: 'sp-1', expected_volume_m3: 8 },
        ],
      },
      'LIVE',
    );

    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toContain('/cases/case-1/species-lines?mode=LIVE');
    expect(init?.method).toBe('PUT');
    expect(JSON.parse(String(init?.body))).toEqual({
      version: 4,
      lines: [{ id: 'line-1', species_id: 'sp-1', expected_volume_m3: 8 }],
    });
  });

  it('sets or clears the awarded contractor through the audited field route', async () => {
    const fetchMock = mockFetch(() => json(caseResponse()));

    await setAwardedContractor('case-1', { contractor_id: null, version: 2 });

    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toContain('/cases/case-1/awarded-contractor?mode=LIVE');
    expect(init?.method).toBe('PUT');
    expect(JSON.parse(String(init?.body))).toEqual({
      contractor_id: null,
      version: 2,
    });
  });

  it('surfaces SPECIES_NOT_PRESENT_IN_REGION verbatim', async () => {
    mockFetch(() =>
      json(
        {
          code: 'SPECIES_NOT_PRESENT_IN_REGION',
          message:
            'Species sp-9 has no catalogue presence row for this region.',
          request_id: 'req-422',
        },
        422,
      ),
    );

    await expect(
      createCase({
        region_id: 'region-1',
        reason: 'Manual investigation',
        species_lines: [{ species_id: 'sp-9' }],
      }),
    ).rejects.toMatchObject({
      status: 422,
      code: 'SPECIES_NOT_PRESENT_IN_REGION',
      message: 'Species sp-9 has no catalogue presence row for this region.',
      requestId: 'req-422',
    });
  });

  it('surfaces a 409 STALE_VERSION from the species-lines write', async () => {
    mockFetch(() =>
      json(
        {
          code: 'STALE_VERSION',
          message: 'The case version is stale; reload and try again.',
          request_id: 'req-409',
        },
        409,
      ),
    );

    await expect(
      updateSpeciesLines('case-1', {
        version: 1,
        lines: [{ species_id: 'sp-1' }],
      }),
    ).rejects.toMatchObject({
      status: 409,
      code: 'STALE_VERSION',
      message: 'The case version is stale; reload and try again.',
      requestId: 'req-409',
    });
  });

  it('surfaces a 403 message verbatim', async () => {
    mockFetch(() =>
      json(
        {
          code: 'FORBIDDEN',
          message:
            'Role or region scope denies creation, or the account lacks the CASE_OPEN grant',
        },
        403,
      ),
    );

    await expect(
      createCase({ region_id: 'region-1', reason: 'Manual investigation' }),
    ).rejects.toMatchObject({
      status: 403,
      message:
        'Role or region scope denies creation, or the account lacks the CASE_OPEN grant',
    });
  });
});
