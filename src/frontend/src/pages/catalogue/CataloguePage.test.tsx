import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { render } from '@testing-library/react';
import { SEEDED_REGIONS } from '@/lib/regions';
import { AuthContext } from '@/state/auth';
import { ActiveRegionContext } from '@/state/region';
import { demoUser, makeAuthValue } from '@/test/render';
import { CataloguePage } from '@/pages/CataloguePage';

const REGION = SEEDED_REGIONS[0]!;
const REGION_ID = '11111111-1111-1111-1111-111111111111';

const REGION_ROWS = [
  {
    id: REGION_ID,
    code: REGION.code,
    name: REGION.name,
    parent_id: null,
    active: true,
  },
];

const LIST = {
  mode: 'LIVE',
  region: {
    id: REGION_ID,
    code: REGION.code,
    name: REGION.name,
  },
  notice:
    'Catalogue presence is not supply and not legal eligibility. Broad regional distribution never implies an exact specimen location.',
  total: 1,
  page: 1,
  page_size: 20,
  count: 1,
  items: [
    {
      id: '22222222-2222-2222-2222-222222222222',
      scientific_name: 'Swietenia macrophylla',
      common_names: ['Big-leaf mahogany'],
      family: 'Meliaceae',
      description: 'Fictional record.',
      uses: ['furniture'],
      cites_appendix: 'II',
      conservation_status: null,
      conservation_sources: [],
      last_reviewed_at: null,
      presence: {
        scope: 'ACTIVE_REGION',
        region_id: REGION_ID,
        region_code: REGION.code,
        region_name: REGION.name,
        status: 'UNKNOWN',
        recorded: true,
        source: null,
        source_url: null,
        accessed_at: null,
        source_note: null,
        last_reviewed_at: null,
        note: 'Regional presence only.',
      },
      supply: {
        status: 'NOT_ASSESSED',
        note: 'Catalogue presence is not commercial availability.',
      },
      legal_eligibility: {
        status: 'NOT_ASSESSED',
        note: 'Legal eligibility is decided by a human compliance review.',
      },
      regulatory_references: [],
    },
  ],
};

function respond(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function mockFetch(handler: (url: string) => Response) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) =>
    handler(String(input)),
  );
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function renderPage(auth = makeAuthValue({ user: { ...demoUser, roles: ['specialist'] } })) {
  return render(
    <AuthContext.Provider value={auth}>
      <ActiveRegionContext.Provider
        value={{ region: REGION, regions: [...SEEDED_REGIONS] }}
      >
        <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
          <CataloguePage />
        </MemoryRouter>
      </ActiveRegionContext.Provider>
    </AuthContext.Provider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('CataloguePage', () => {
  it('calls the nested region path and renders UNKNOWN explicitly', async () => {
    const fetchMock = mockFetch((url) => {
      if (url.includes('/regions?')) return respond(REGION_ROWS);
      if (url.includes(`/regions/${REGION_ID}/species?`)) return respond(LIST);
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    renderPage();

    expect(
      await screen.findByText('Swietenia macrophylla'),
    ).toBeVisible();
    expect(
      screen.getAllByText(/Catalogue presence ≠ supply ≠ legal eligibility/).length,
    ).toBeGreaterThan(0);
    expect(screen.getAllByText('UNKNOWN').length).toBeGreaterThan(0);
    expect(
      screen.getByText(/Import is restricted to administrators and managers/i),
    ).toBeVisible();

    const urls = fetchMock.mock.calls.map(([input]) => String(input));
    expect(
      urls.some((url) => url.includes(`/regions/${REGION_ID}/species?mode=LIVE`)),
    ).toBe(true);
    expect(urls.some((url) => url.includes('/catalogue?'))).toBe(false);
  });

  it('shows an explicit region-scope error instead of an empty catalogue', async () => {
    mockFetch(() =>
      respond(
        { code: 'FORBIDDEN', message: 'Region is outside your assigned scope' },
        403,
      ),
    );

    renderPage();

    expect(await screen.findByText('Region scope unavailable')).toBeVisible();
    expect(
      screen.queryByText(/No species match these filters/),
    ).not.toBeInTheDocument();
  });

  it('exposes the dry-run import panel only to admin/manager', async () => {
    mockFetch((url) => {
      if (url.includes('/regions?')) return respond(REGION_ROWS);
      if (url.includes('/species')) return respond(LIST);
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    renderPage(makeAuthValue({ user: { ...demoUser, roles: ['manager'] } }));

    expect(await screen.findByText('Run dry run')).toBeVisible();
    expect(
      screen.queryByText(/Import is restricted to administrators and managers/i),
    ).not.toBeInTheDocument();
  });
});
