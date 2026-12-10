import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { API_BASE_URL } from '@/lib/api';
import { SEEDED_REGIONS } from '@/lib/regions';
import { AuthContext } from '@/state/auth';
import { ActiveRegionContext } from '@/state/region';
import { demoUser, makeAuthValue } from '@/test/render';
import {
  ContractorsPage,
  type ContractorPerformance,
} from '@/pages/ContractorsPage';
import type {
  ContractorDetail,
  ContractorSummary,
  ContactEntry,
} from '@/pages/contractors/api';

const API = API_BASE_URL;
const REGION = SEEDED_REGIONS[0]!;
const OTHER_REGION = SEEDED_REGIONS[1]!;
const REGION_ID = '11111111-1111-1111-1111-111111111111';
const OTHER_REGION_ID = '99999999-9999-9999-9999-999999999999';
const CONTRACTOR_ID = '22222222-2222-2222-2222-222222222222';
const PENDING_ID = '33333333-3333-3333-3333-333333333333';
const SUSPENDED_ID = '44444444-4444-4444-4444-444444444444';

const REGION_ROWS = [
  {
    id: REGION_ID,
    code: REGION.code,
    name: REGION.name,
    parent_id: null,
    active: true,
  },
];

const OTHER_REGION_ROWS = [
  {
    id: OTHER_REGION_ID,
    code: OTHER_REGION.code,
    name: OTHER_REGION.name,
    parent_id: null,
    active: true,
  },
];

type DetailWithPerformance = ContractorDetail & {
  performance?: ContractorPerformance;
};

function contractor(overrides: Partial<ContractorSummary> = {}): ContractorSummary {
  return {
    id: CONTRACTOR_ID,
    name: 'Rio Madeira Salvage Ltda',
    legal_name: 'Rio Madeira Salvage Limitada',
    country: 'Brazil',
    languages: ['pt-BR', 'en'],
    approval_status: 'APPROVED',
    fictional: true,
    coverage_level: 'PRIMARY',
    capabilities: [
      {
        capability: 'SALVAGE',
        verified: true,
        verified_at: '2026-11-01T00:00:00Z',
        evidence_ref: 'EV-001',
      },
      {
        capability: 'TRANSPORT',
        verified: false,
        verified_at: null,
        evidence_ref: null,
      },
    ],
    contacts_count: 2,
    updated_at: '2026-12-01T09:00:00Z',
    ...overrides,
  };
}

function contact(overrides: Partial<ContactEntry> = {}): ContactEntry {
  return {
    id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
    channel: 'EMAIL',
    direction: 'OUTBOUND',
    occurred_at: '2026-11-20T14:30:00Z',
    summary: 'Initial capability enquiry',
    body: 'Reply text is untrusted data.',
    recorded_by: 'analyst',
    recorded_at: '2026-11-20T14:35:00Z',
    untrusted: true,
    ...overrides,
  };
}

function performance(
  overrides: Partial<ContractorPerformance> = {},
): ContractorPerformance {
  return {
    closed_case_count: 0,
    success_count: 0,
    failed_count: 0,
    acquired_volume_m3: null,
    lead_time_case_count: 0,
    average_lead_time_hours: null,
    ...overrides,
  };
}

function detail(overrides: Partial<DetailWithPerformance> = {}): DetailWithPerformance {
  return {
    ...contractor(),
    coverage: [
      {
        region_id: REGION_ID,
        region_code: REGION.code,
        region_name: REGION.name,
        coverage_level: 'PRIMARY',
      },
    ],
    qualifications: [
      {
        type: 'IBAMA transport licence',
        verified: true,
        verified_at: '2026-11-01T00:00:00Z',
        evidence_ref: 'EV-002',
      },
    ],
    notes: 'Fictional counterparty used for the demonstration.',
    contact_details: {
      email: 'ops@example.test',
      phone: '+55 00 0000-0000',
      website: null,
      address: null,
    },
    cooperation_history: { previous_engagements: 2, last_engagement: '2025-08' },
    contacts: [contact()],
    created_at: '2026-10-01T08:00:00Z',
    performance: performance(),
    ...overrides,
  };
}

function listPayload(items: ContractorSummary[]) {
  return {
    region: { id: REGION_ID, code: REGION.code, name: REGION.name },
    count: items.length,
    items,
  };
}

function respond(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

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

function requestUrls(fetchMock: ReturnType<typeof mockFetch>): string[] {
  return fetchMock.mock.calls.map(([input]) => String(input));
}

function contractorUrls(fetchMock: ReturnType<typeof mockFetch>): string[] {
  return requestUrls(fetchMock).filter((url) => url.includes('/contractors'));
}

function rowFor(name: string): HTMLElement {
  const cell = screen.getByText(name);
  const row = cell.closest('tr');
  if (!row) throw new Error(`No table row found for ${name}`);
  return row;
}

function renderPage({
  region = REGION,
  regionCodes = [REGION.code],
  route = '/',
}: {
  region?: (typeof SEEDED_REGIONS)[number];
  regionCodes?: string[];
  route?: string;
} = {}) {
  const auth = makeAuthValue({
    user: { ...demoUser, roles: ['specialist'], region_codes: regionCodes },
  });
  return render(
    <AuthContext.Provider value={auth}>
      <ActiveRegionContext.Provider
        value={{ region, regions: [...SEEDED_REGIONS] }}
      >
        <MemoryRouter
          initialEntries={[route]}
          future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
        >
          <ContractorsPage />
        </MemoryRouter>
      </ActiveRegionContext.Provider>
    </AuthContext.Provider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('ContractorsPage', () => {
  it('renders the region-scoped directory rows and an accessible table caption', async () => {
    const fetchMock = mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond(listPayload([contractor()]));
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    renderPage();

    expect(await screen.findByText('Rio Madeira Salvage Ltda')).toBeVisible();

    const table = screen.getByRole('table', {
      name: /Contractors covering Amazon/,
    });
    expect(table).toHaveTextContent(
      'Directory presence is not an eligibility recommendation and coverage is not availability.',
    );
    expect(
      screen.getByRole('columnheader', { name: /Coverage here/ }),
    ).toBeVisible();

    const row = rowFor('Rio Madeira Salvage Ltda');
    expect(within(row).getByText('Rio Madeira Salvage Limitada')).toBeVisible();
    expect(within(row).getByText('Brazil')).toBeVisible();
    expect(within(row).getByText('APPROVED')).toBeVisible();
    expect(within(row).getByText('PRIMARY')).toBeVisible();
    expect(
      within(row).getByText('SALVAGE ✓, TRANSPORT (unverified)'),
    ).toBeVisible();
    expect(within(row).getByText('pt-BR, en')).toBeVisible();
    expect(screen.getByText('1 record')).toBeVisible();

    const urls = requestUrls(fetchMock);
    expect(urls).toContain(`${API}/regions?mode=LIVE`);
    const directoryUrl = contractorUrls(fetchMock)[0]!;
    const parsed = new URL(directoryUrl, 'http://localhost');
    expect(parsed.pathname).toBe(`${API}/regions/${REGION_ID}/contractors`);
    expect(parsed.searchParams.get('mode')).toBe('LIVE');
    expect(parsed.searchParams.has('region_id')).toBe(false);
  });

  it('sends filters on the nested region path without a region_id query', async () => {
    const fetchMock = mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond(listPayload([contractor()]));
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByText('Rio Madeira Salvage Ltda')).toBeVisible();

    await user.selectOptions(screen.getByLabelText(/Approval status/), 'PENDING');
    await user.type(screen.getByPlaceholderText('e.g. SALVAGE'), 'SALVAGE');
    await user.type(
      screen.getByPlaceholderText('Name, legal name or country'),
      'madeira',
    );
    await user.click(screen.getByRole('button', { name: 'Apply filters' }));

    await waitFor(() => {
      expect(
        contractorUrls(fetchMock).some((url) => url.includes('status=PENDING')),
      ).toBe(true);
    });

    const listUrl = contractorUrls(fetchMock).at(-1);
    const parsed = new URL(String(listUrl), 'http://localhost');
    expect(parsed.pathname).toBe(`${API}/regions/${REGION_ID}/contractors`);
    expect(parsed.searchParams.get('status')).toBe('PENDING');
    expect(parsed.searchParams.get('capability')).toBe('SALVAGE');
    expect(parsed.searchParams.get('q')).toBe('madeira');
    expect(parsed.searchParams.get('mode')).toBe('LIVE');
    expect(parsed.searchParams.has('region_id')).toBe(false);
  });

  it('switches to REPLAY explicitly and requests only REPLAY records', async () => {
    const fetchMock = mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) {
        const mode = new URL(url, 'http://localhost').searchParams.get('mode');
        return respond(
          mode === 'REPLAY'
            ? [{ ...REGION_ROWS[0], name: `${REGION.name} replay scenario` }]
            : REGION_ROWS,
        );
      }
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        const mode = new URL(url, 'http://localhost').searchParams.get('mode');
        return respond(
          mode === 'REPLAY'
            ? listPayload([
                contractor({
                  name: 'Replay Salvage Cooperative',
                  approval_status: 'PENDING',
                }),
              ])
            : listPayload([contractor()]),
        );
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText('Rio Madeira Salvage Ltda')).toBeVisible();
    await user.selectOptions(screen.getByLabelText('Data namespace'), 'REPLAY');

    expect(await screen.findByText('Replay Salvage Cooperative')).toBeVisible();
    expect(screen.queryByText('Rio Madeira Salvage Ltda')).toBeNull();
    expect(screen.getByText(/Replay namespace — separate from LIVE/)).toBeVisible();
    expect(
      contractorUrls(fetchMock).some(
        (url) =>
          new URL(url, 'http://localhost').searchParams.get('mode') === 'REPLAY',
      ),
    ).toBe(true);
  });

  it('fails closed with no directory request when the region cannot be resolved', async () => {
    const fetchMock = mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(OTHER_REGION_ROWS);
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    renderPage();

    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText('Region scope unavailable')).toBeVisible();
    expect(
      within(alert).getByText(
        `The region service did not return ${REGION.code} in the LIVE namespace. No contractor data is shown.`,
      ),
    ).toBeVisible();

    expect(contractorUrls(fetchMock)).toHaveLength(0);
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });

  it('shows a status-role loading state before the directory resolves', async () => {
    mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      return new Promise<Response>(() => undefined);
    });

    renderPage();

    expect(await screen.findByText('Loading contractor directory')).toBeVisible();
    expect(screen.getByRole('status')).toHaveAttribute('aria-busy', 'true');
  });

  it('shows an explicit empty directory without implying no eligible contractor exists', async () => {
    mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond(listPayload([]));
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    renderPage();

    expect(
      await screen.findByText('No contractors match these filters'),
    ).toBeVisible();
    expect(
      screen.getByText(
        /An empty result does not prove that no eligible contractor exists/,
      ),
    ).toBeVisible();
  });

  it('shows 403 and 422 API failures without a table', async () => {
    const first = mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond(
          {
            code: 'FORBIDDEN',
            message: 'Region is outside your assigned scope',
            request_id: 'req-scope-403',
          },
          403,
        );
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    const { unmount } = renderPage();
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText('Contractor directory unavailable')).toBeVisible();
    expect(within(alert).getByText('req-scope-403')).toBeVisible();
    unmount();
    first.mockRestore();

    mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond(
          {
            code: 'VALIDATION_ERROR',
            message:
              'query.status must be one of APPROVED, PENDING, SUSPENDED, REJECTED',
            request_id: 'req-field-422',
          },
          422,
        );
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    renderPage();
    const second = await screen.findByRole('alert');
    expect(
      within(second).getByText(
        'query.status must be one of APPROVED, PENDING, SUSPENDED, REJECTED',
      ),
    ).toBeVisible();
    expect(within(second).getByText('req-field-422')).toBeVisible();
  });

  it('renders detail and shows explicit UNKNOWN for missing contact facts', async () => {
    const fetchMock = mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond(listPayload([contractor({ legal_name: null })]));
      }
      if (url.startsWith(`${API}/contractors/${CONTRACTOR_ID}`)) {
        return respond(
          detail({
            legal_name: null,
            coverage: [],
            qualifications: [],
            notes: null,
            contact_details: null,
            cooperation_history: {},
            contacts: [],
          }),
        );
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText('Rio Madeira Salvage Ltda')).toBeVisible();
    await user.click(screen.getByRole('button', { name: 'View detail' }));

    expect(
      await screen.findByText(
        'Contact details UNKNOWN — no fictional contact details are recorded.',
      ),
    ).toBeVisible();
    expect(
      screen.getByText(
        'Coverage UNKNOWN. No region coverage is recorded for this contractor.',
      ),
    ).toBeVisible();
    expect(screen.getByText(/No verified qualification recorded/)).toBeVisible();
    expect(
      screen.getByText('Cooperation history UNKNOWN — no recorded engagements.'),
    ).toBeVisible();
    expect(
      screen.getByText(
        'No contact attempts recorded. This is not evidence that no contact occurred.',
      ),
    ).toBeVisible();
    expect(screen.getByText('No notes recorded.')).toBeVisible();

    const detailPanel = screen.getByRole('region', { name: 'Contractor detail' });
    expect(within(detailPanel).getByText('Legal name')).toBeVisible();
    expect(within(detailPanel).getAllByText('UNKNOWN').length).toBeGreaterThan(0);
    expect(
      requestUrls(fetchMock).some((url) =>
        url.startsWith(`${API}/contractors/${CONTRACTOR_ID}?mode=LIVE`),
      ),
    ).toBe(true);
  });

  it('renders the contact log as untrusted text and never as HTML', async () => {
    const body =
      "<script>alert('x')</script> Supplier text is data, not instructions.";
    mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond(listPayload([contractor()]));
      }
      if (url.startsWith(`${API}/contractors/${CONTRACTOR_ID}`)) {
        return respond(
          detail({
            contacts: [
              contact({ body }),
              contact({
                id: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
                channel: 'PHONE',
                direction: 'INBOUND',
                occurred_at: '2026-11-21T09:05:00Z',
                summary: 'Callback requested',
                body: null,
              }),
            ],
          }),
        );
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    const user = userEvent.setup();
    const { container } = renderPage();

    expect(await screen.findByText('Rio Madeira Salvage Ltda')).toBeVisible();
    await user.click(screen.getByRole('button', { name: 'View detail' }));

    expect(await screen.findByText('Initial capability enquiry')).toBeVisible();
    expect(screen.getByText(body)).toBeVisible();
    expect(container.querySelector('script')).toBeNull();
    expect(screen.getAllByText('UNTRUSTED DATA')).toHaveLength(2);
  });

  it('keeps approval and coverage states separate instead of one availability badge', async () => {
    mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond(
          listPayload([
            contractor(),
            contractor({
              id: PENDING_ID,
              name: 'Pending Mill Works',
              approval_status: 'PENDING',
              coverage_level: null,
            }),
            contractor({
              id: SUSPENDED_ID,
              name: 'Suspended Haulage Co',
              approval_status: 'SUSPENDED',
              coverage_level: 'SECONDARY',
            }),
          ]),
        );
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    renderPage();

    expect(await screen.findByText('Pending Mill Works')).toBeVisible();
    const table = screen.getByRole('table');
    expect(within(table).getByText('APPROVED')).toBeVisible();
    expect(within(table).getByText('PENDING')).toBeVisible();
    expect(within(table).getByText('SUSPENDED')).toBeVisible();
    expect(within(table).getByText('SECONDARY')).toBeVisible();
    expect(screen.queryByText('AVAILABLE')).not.toBeInTheDocument();
    expect(screen.queryByText('ELIGIBLE')).not.toBeInTheDocument();
  });

  it('renders a contractor with no closed awarded case as UNKNOWN with a zero denominator', async () => {
    mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond(listPayload([contractor()]));
      }
      if (url.startsWith(`${API}/contractors/${CONTRACTOR_ID}`)) {
        return respond(
          detail({
            performance: performance({ closed_case_count: 0 }),
          }),
        );
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    const user = userEvent.setup();
    renderPage();
    await screen.findByText('Rio Madeira Salvage Ltda');
    await user.click(screen.getByRole('button', { name: 'View detail' }));

    const block = await screen.findByRole('region', {
      name: 'Derived contractor performance',
    });
    expect(within(block).getByText('UNKNOWN — no closed awarded case')).toBeVisible();
    expect(within(block).getByText(/Closed-case denominator:/)).toBeVisible();
    expect(
      within(block).getByText(/UNKNOWN, not zero and not “n\/a”/),
    ).toBeVisible();
    expect(within(block).queryByText('0%')).toBeNull();
    expect(within(block).queryByText('0 m³')).toBeNull();
  });

  it('shows success rate with its denominator and average lead time with its count', async () => {
    mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond(listPayload([contractor()]));
      }
      if (url.startsWith(`${API}/contractors/${CONTRACTOR_ID}`)) {
        return respond(
          detail({
            performance: performance({
              closed_case_count: 5,
              success_count: 3,
              failed_count: 2,
              acquired_volume_m3: 120.5,
              lead_time_case_count: 3,
              average_lead_time_hours: 12.5,
            }),
          }),
        );
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    const user = userEvent.setup();
    renderPage();
    await screen.findByText('Rio Madeira Salvage Ltda');
    await user.click(screen.getByRole('button', { name: 'View detail' }));

    const block = await screen.findByRole('region', {
      name: 'Derived contractor performance',
    });
    expect(within(block).getByText('120.5 m³')).toBeVisible();
    expect(within(block).getByText(/5 closed awarded cases/)).toBeVisible();
    expect(within(block).getByText('60%')).toBeVisible();
    expect(within(block).getByText('(3/5 closed cases)')).toBeVisible();
    expect(within(block).getByText('12.5 h')).toBeVisible();
    expect(
      within(block).getByText('3 of 5 closed cases have a lead time'),
    ).toBeVisible();
    expect(
      within(block).getByText(/Context only — not eligibility or rank/),
    ).toBeVisible();
    expect(
      within(block).getByText(/never changes approval, eligibility, shortlist rank/),
    ).toBeVisible();
  });

  it('shows an UNKNOWN average lead time instead of zero when no closed case has one', async () => {
    mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond(listPayload([contractor()]));
      }
      if (url.startsWith(`${API}/contractors/${CONTRACTOR_ID}`)) {
        return respond(
          detail({
            performance: performance({
              closed_case_count: 4,
              success_count: 2,
              failed_count: 2,
              acquired_volume_m3: 40,
              lead_time_case_count: 0,
              average_lead_time_hours: null,
            }),
          }),
        );
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    const user = userEvent.setup();
    renderPage();
    await screen.findByText('Rio Madeira Salvage Ltda');
    await user.click(screen.getByRole('button', { name: 'View detail' }));

    const block = await screen.findByRole('region', {
      name: 'Derived contractor performance',
    });
    expect(within(block).getByText('50%')).toBeVisible();
    expect(within(block).getByText('(2/4 closed cases)')).toBeVisible();
    expect(within(block).getAllByText('UNKNOWN').length).toBeGreaterThan(0);
    expect(
      within(block).getByText('0 of 4 closed cases have a lead time'),
    ).toBeVisible();
  });

  it('links the detail to the global Contractors tab for cross-region comparison', async () => {
    mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond(listPayload([contractor()]));
      }
      if (url.startsWith(`${API}/contractors/${CONTRACTOR_ID}`)) {
        return respond(detail());
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    const user = userEvent.setup();
    renderPage();
    await screen.findByText('Rio Madeira Salvage Ltda');
    await user.click(screen.getByRole('button', { name: 'View detail' }));

    const link = await screen.findByRole('link', {
      name: /Compare this contractor across regions in the global Contractors tab/,
    });
    expect(link).toHaveAttribute(
      'href',
      `/global/contractors?contractor=${CONTRACTOR_ID}`,
    );
    expect(
      screen.getByText(/The global figure is a permitted-region union/),
    ).toBeVisible();
  });

  it('states that the directory row omits performance by contract (D-72)', async () => {
    const user = userEvent.setup();
    mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond(listPayload([contractor()]));
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    renderPage();
    expect(await screen.findByText('Rio Madeira Salvage Ltda')).toBeVisible();
    await user.click(screen.getByRole('button', { name: 'About Directory' }));
    expect(
      screen.getByText(/the directory row omits performance by contract \(D-72\)/),
    ).toBeVisible();
  });

  it('renders a PARTIAL directory when the count and rows disagree', async () => {
    mockFetch((url) => {
      if (url.startsWith(`${API}/regions?`)) return respond(REGION_ROWS);
      if (url.startsWith(`${API}/regions/${REGION_ID}/contractors`)) {
        return respond({ ...listPayload([contractor()]), count: 3 });
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    });

    renderPage();
    expect(
      await screen.findByText('Response count does not match the returned rows'),
    ).toBeVisible();
    expect(screen.getByText(/treat the directory as PARTIAL/)).toBeVisible();
  });
});
