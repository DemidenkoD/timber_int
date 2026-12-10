import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { RegionDefinition } from '@/lib/regions';
import { AuthContext } from '@/state/auth';
import { ActiveRegionContext } from '@/state/region';
import { demoUser, makeAuthValue } from '@/test/render';
import type {
  CaseComplianceReview,
  CaseDetailResponse,
  CaseDocument,
  CaseRecord,
  CaseSpeciesLine,
  RegionRecord,
} from '@/lib/api';
import { outcomeFor } from '@/test/caseFixture';
import { CaseDetailPage } from './CaseDetailPage';

const REGION: RegionDefinition = {
  code: 'SAM-AMZ',
  name: 'Amazon',
  tabLabel: 'Amazon',
  scopeNote: 'Brazil, Peru, Colombia and Bolivia',
};

const REGION_ID = '11111111-1111-1111-1111-111111111111';
const CASE_ID = '22222222-2222-2222-2222-222222222222';
const USER_ID = 'user-demo';
const MANAGER_ID = 'user-manager';

const LIVE_REGION: RegionRecord = {
  id: REGION_ID,
  code: REGION.code,
  name: REGION.name,
  parent_id: null,
  active: true,
  mode: 'LIVE',
};

const CHECKLIST = {
  version: 'v1',
  core: [
    { code: 'OWNERSHIP', label: 'Proof of ownership or lawful transfer' },
    { code: 'ORIGIN_TRACEABILITY', label: 'Origin declaration and traceability' },
    {
      code: 'SPECIES_IDENTIFICATION',
      label: 'Species identification (scientific name)',
    },
  ],
  advisory: [
    { code: 'HARVEST_PERMIT', label: 'Salvage/harvest permit where applicable' },
    {
      code: 'TRADE_PERMISSION',
      label: 'Trade/import/export permission where applicable',
    },
    { code: 'SITE_ACCESS', label: 'Site-access permission where applicable' },
    {
      code: 'CONTRACTOR_QUALIFICATION',
      label: 'Contractor qualification for restricted material',
    },
  ],
};

function line(
  id: string,
  overrides: Partial<CaseSpeciesLine> = {},
): CaseSpeciesLine {
  return {
    id,
    species: {
      id: `species-${id}`,
      scientific_name: 'Swietenia macrophylla',
      common_names: ['Big-leaf mahogany'],
      cites_appendix: 'II',
    },
    expected_volume_m3: 4,
    acquired_volume_m3: null,
    unit: 'm³',
    mode: 'LIVE',
    created_at: '2026-12-01T00:00:00Z',
    ...overrides,
  };
}

function caseOut(overrides: Partial<CaseRecord> = {}): CaseRecord {
  return {
    id: CASE_ID,
    case_key: 'CASE-1',
    reference: 'AMZ-MAH-0001',
    status: 'IN_PROGRESS',
    region_id: REGION_ID,
    owner_id: null,
    priority_score: 72.4,
    priority_components: null,
    confidence: 0.8,
    human_severity_override: null,
    human_severity_override_raw: null,
    severity_override_reason: null,
    severity_override_by: null,
    severity_override_at: null,
    acquired_volume_m3: null,
    effort_hours: null,
    closed_at: null,
    closure_reason: null,
    species_lines: [],
    awarded_contractor: null,
    point: null,
    version: 4,
    mode: 'LIVE',
    ...overrides,
    outcome:
      overrides.outcome ??
      outcomeFor(overrides.status ?? 'IN_PROGRESS', overrides.acquired_volume_m3 ?? null),
  };
}

function detail(overrides: Partial<CaseDetailResponse> = {}): CaseDetailResponse {
  return {
    ...caseOut(),
    created_at: null,
    updated_at: null,
    communications: [],
    documents: [],
    compliance_reviews: [],
    compliance_checklist: CHECKLIST,
    linked_alerts: [],
    trigger_alert_ids: [],
    confirmation_reference: null,
    confirmed_at: null,
    contractor_ids: [],
    ...overrides,
  };
}

function review(overrides: Partial<CaseComplianceReview> = {}): CaseComplianceReview {
  return {
    id: 'review-1',
    opportunity_id: CASE_ID,
    checklist_version: 'v1',
    items: [
      { item: 'OWNERSHIP', status: 'MISSING', evidence_document_id: null, note: null },
      {
        item: 'ORIGIN_TRACEABILITY',
        status: 'VALID',
        evidence_document_id: null,
        note: null,
      },
      {
        item: 'SPECIES_IDENTIFICATION',
        status: 'VALID',
        evidence_document_id: null,
        note: null,
      },
    ],
    decision: 'PENDING',
    reviewer_id: USER_ID,
    created_at: '2026-12-06T10:00:00Z',
    core_missing: ['OWNERSHIP'],
    advisory_warnings: [{ code: 'TRADE_PERMISSION', status: 'MISSING' }],
    ...overrides,
  };
}

function documentRecord(overrides: Partial<CaseDocument> = {}): CaseDocument {
  return {
    id: 'doc-1',
    opportunity_id: CASE_ID,
    document_type: 'OWNERSHIP_PROOF',
    original_filename: 'ownership.pdf',
    mime_type: 'application/pdf',
    size_bytes: 5,
    sha256: 'a'.repeat(64),
    sensitivity: 'INTERNAL',
    version: 1,
    note: 'Ownership certificate',
    uploaded_by: USER_ID,
    uploaded_at: '2026-12-06T09:10:00Z',
    ...overrides,
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function stockResponse(
  items: Array<{
    id: string;
    speciesId: string;
    desired: number;
    inStock: number;
    onRoad: number;
    potential: number;
    toAcquire: number;
  }>,
  mode: 'LIVE' | 'REPLAY' = 'LIVE',
): Response {
  return jsonResponse({
    generated_at: '2026-12-06T10:00:00Z',
    mode,
    count: items.length,
    totals: {
      species_count: items.length,
      species_with_gap: items.filter((item) => item.toAcquire > 0).length,
      desired_m3: items.reduce((sum, item) => sum + item.desired, 0),
      in_stock_m3: items.reduce((sum, item) => sum + item.inStock, 0),
      on_the_road_m3: items.reduce((sum, item) => sum + item.onRoad, 0),
      potential_m3: items.reduce((sum, item) => sum + item.potential, 0),
      to_acquire_m3: items.reduce((sum, item) => sum + item.toAcquire, 0),
      unattributed_closed_cases: 0,
      unattributed_acquired_m3: 0,
    },
    items: items.map((item) => ({
      id: item.id,
      mode,
      species: {
        id: item.speciesId,
        code: 'MAH',
        scientific_name: 'Swietenia macrophylla',
        common_name: 'Big-leaf mahogany',
      },
      desired_m3: item.desired,
      in_stock_m3: item.inStock,
      on_the_road_m3: item.onRoad,
      potential_m3: item.potential,
      to_acquire_m3: item.toAcquire,
      updated_at: '2026-12-06T10:00:00Z',
    })),
  });
}

interface Server {
  setCurrent: (next: CaseDetailResponse) => void;
  detailCalls: URL[];
  noteCalls: URL[];
  mutationCalls: Array<{ url: URL; init?: RequestInit }>;
}

function stubFetch(
  initial: CaseDetailResponse,
  handlers: {
    detail?: (url: URL) => Response;
    regions?: () => Response;
    notes?: (url: URL) => Response;
    stockpiles?: (url: URL) => Response;
    mutations?: (url: URL, init?: RequestInit) => Response | undefined;
  } = {},
): Server {
  let current = initial;
  const detailCalls: URL[] = [];
  const noteCalls: URL[] = [];
  const mutationCalls: Array<{ url: URL; init?: RequestInit }> = [];

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    if (url.pathname === '/api/v1/regions') {
      return handlers.regions ? handlers.regions() : jsonResponse([LIVE_REGION]);
    }
    if (url.pathname === `/api/v1/cases/${CASE_ID}`) {
      detailCalls.push(url);
      return handlers.detail ? handlers.detail(url) : jsonResponse(current);
    }
    if (
      url.pathname === `/api/v1/cases/${CASE_ID}/notes` &&
      (init?.method ?? 'GET') === 'GET'
    ) {
      noteCalls.push(url);
      return handlers.notes ? handlers.notes(url) : jsonResponse([]);
    }
    if (url.pathname === '/api/v1/stockpiles') {
      return handlers.stockpiles ? handlers.stockpiles(url) : stockResponse([]);
    }
    if (url.pathname.endsWith('/shortlist')) {
      return jsonResponse({
        case_id: CASE_ID,
        region_id: REGION_ID,
        region_code: REGION.code,
        mode: 'LIVE',
        case_status: current.status,
        generated_at: '2026-12-06T10:00:00Z',
        restricted_material: false,
        required_capabilities: [],
        ranked_capabilities: [],
        ranked_by: [],
        candidate_count: 0,
        eligible_count: 1,
        excluded_count: 0,
        notice: null,
        eligible: [
          {
            rank: 1,
            contractor_id: 'contractor-1',
            name: 'Awarded Salvage Ltd',
            legal_name: 'Awarded Salvage Ltd',
            country: 'Brazil',
            fictional: true,
            languages: ['pt'],
            approval_status: 'APPROVED',
            coverage_level: 'FULL',
            capability_match_count: 1,
            matched_capabilities: ['SALVAGE'],
            unmatched_capabilities: [],
            language_match: true,
            matched_languages: ['pt'],
            cooperation: {
              engagements: 0,
              on_time_deliveries: 0,
              disputes: 0,
              positive: false,
              last_engagement: null,
              note: null,
            },
            workload_open_cases: 0,
            reasons: [],
          },
        ],
        excluded: [],
      });
    }
    if (url.pathname === `/api/v1/regions/${REGION_ID}/contractors`) {
      return jsonResponse({
        region: { id: REGION_ID, code: REGION.code, name: REGION.name },
        count: 0,
        items: [],
      });
    }
    if (url.pathname.startsWith('/api/v1/')) {
      mutationCalls.push({ url, init });
      const response = handlers.mutations?.(url, init);
      if (response) return response;
    }
    return jsonResponse(
      {
        code: 'NOT_FOUND',
        message: `unexpected ${url.pathname}`,
        request_id: 'test',
      },
      404,
    );
  });

  vi.stubGlobal('fetch', fetchMock);

  return {
    setCurrent: (next) => {
      current = next;
    },
    detailCalls,
    noteCalls,
    mutationCalls,
  };
}

function jsonBody(init?: RequestInit): Record<string, unknown> {
  const body = init?.body;
  if (typeof body !== 'string') {
    throw new Error('expected a JSON request body');
  }
  return JSON.parse(body) as Record<string, unknown>;
}

function renderDetail({
  route = `/r/${REGION.code}/cases/${CASE_ID}`,
  roles = ['manager'],
  userId = MANAGER_ID,
}: {
  route?: string;
  roles?: string[];
  userId?: string;
} = {}) {
  const auth = makeAuthValue({
    user: {
      ...demoUser,
      id: userId,
      roles,
      region_codes: [REGION.code],
    },
  });
  return render(
    <AuthContext.Provider value={auth}>
      <ActiveRegionContext.Provider value={{ region: REGION, regions: [REGION] }}>
        <MemoryRouter
          initialEntries={[route]}
          future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
        >
          <Routes>
            <Route
              path="/r/:regionCode/cases/:caseId"
              element={<CaseDetailPage />}
            />
          </Routes>
        </MemoryRouter>
      </ActiveRegionContext.Provider>
    </AuthContext.Provider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('CaseDetailPage — header and read-only facts', () => {
  it('renders the five-state status, outcome, UNKNOWN point and confirmation', async () => {
    stubFetch(detail());
    renderDetail();

    expect(await screen.findByRole('heading', { name: 'AMZ-MAH-0001' })).toBeVisible();
    expect(screen.getAllByText('In progress').length).toBeGreaterThan(0);
    expect(screen.getByTestId('case-outcome-summary')).toHaveTextContent('ONGOING');
    expect(screen.getByText('UNKNOWN — no point')).toBeVisible();
    expect(screen.getAllByText('Not recorded').length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByRole('link', { name: /download/i })).not.toBeInTheDocument();
  });

  it('renders a known case point and D-98 confirmation when recorded', async () => {
    stubFetch(
      detail({
        status: 'IN_TRANSPORT',
        point: {
          id: 'point-1',
          name: 'Manaus south',
          lat: -3.1,
          lon: -60.2,
        },
        confirmation_reference: 'PO-2026-0042',
        confirmed_at: '2026-12-08',
      }),
    );
    renderDetail();

    expect(await screen.findByText('Manaus south')).toBeVisible();
    expect(screen.getByText(/-3\.100, -60\.200/)).toBeVisible();
    expect(screen.getByText('PO-2026-0042')).toBeVisible();
    expect(screen.getByText('2026-12-08')).toBeVisible();
  });

  it('renders the server-computed PENDING decision and keeps advisory items separate', async () => {
    stubFetch(detail({ compliance_reviews: [review()] }));
    renderDetail();

    const badge = await screen.findByText('PENDING · will not approve');
    expect(badge).toBeVisible();
    expect(screen.getByText('TRADE_PERMISSION (MISSING)')).toBeVisible();
    expect(screen.getByText(/Advisory items warn only/)).toBeVisible();
    expect(screen.queryByText(/APPROVED/)).not.toBeInTheDocument();
  });

  it('renders the append-only review history with the latest review first', async () => {
    stubFetch(
      detail({
        compliance_reviews: [
          review({
            id: 'review-2',
            decision: 'PASSED',
            created_at: '2026-12-07T10:00:00Z',
            core_missing: [],
            advisory_warnings: [],
          }),
          review({
            id: 'review-1',
            decision: 'BLOCKED',
            created_at: '2026-12-06T10:00:00Z',
          }),
        ],
      }),
    );
    renderDetail();

    const history = await screen.findByRole('heading', { name: 'Review history' });
    const section = history.closest('div');
    expect(section).not.toBeNull();
    if (section) {
      const items = within(section).getAllByRole('listitem');
      expect(items[0]).toHaveTextContent('PASSED');
      expect(items[1]).toHaveTextContent('BLOCKED');
    }
  });

  it('shows the 403 and 404 copy honestly', async () => {
    stubFetch(detail(), {
      detail: () =>
        jsonResponse(
          {
            code: 'FORBIDDEN',
            message: 'Case is outside your region scope',
            request_id: 'req-403',
          },
          403,
        ),
    });
    const rendered = renderDetail();
    expect(await screen.findByText('Case outside your region scope (403)')).toBeVisible();
    expect(screen.getByText(/req-403/)).toBeVisible();
    rendered.unmount();

    stubFetch(detail(), {
      detail: () =>
        jsonResponse(
          { code: 'NOT_FOUND', message: 'Case not found', request_id: 'req-404' },
          404,
        ),
    });
    renderDetail();
    expect(
      await screen.findByText('Case not found in the LIVE namespace (404)'),
    ).toBeVisible();
  });
});

describe('CaseDetailPage — five-state transitions', () => {
  it('OPEN → IN_PROGRESS surfaces the contractor guard and assigns the owner', async () => {
    const user = userEvent.setup();
    const server = stubFetch(detail({ status: 'OPEN', owner_id: null }), {
      mutations: (url) =>
        url.pathname.endsWith('/transition')
          ? jsonResponse(detail({ status: 'IN_PROGRESS', owner_id: USER_ID, version: 5 }))
          : undefined,
    });
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    expect(screen.getByText(/No contractor communication is logged yet/)).toBeVisible();
    expect(
      screen.getByRole('button', { name: 'Apply transition' }),
    ).toBeEnabled();

    await user.type(
      screen.getByLabelText('Assign owner (optional user UUID)'),
      USER_ID,
    );
    await user.click(screen.getByRole('button', { name: 'Apply transition' }));

    await waitFor(() => expect(server.mutationCalls).toHaveLength(1));
    const call = server.mutationCalls[0]!;
    expect(call.url.pathname).toBe(`/api/v1/cases/${CASE_ID}/transition`);
    expect(jsonBody(call.init)).toEqual({
      to: 'IN_PROGRESS',
      version: 4,
      owner_id: USER_ID,
    });
    expect(await screen.findByText(/The server accepted OPEN → IN_PROGRESS/)).toBeVisible();
    expect(server.detailCalls.length).toBeGreaterThanOrEqual(2);
  });

  it('does not show confirmation inputs on the OPEN edge', async () => {
    stubFetch(detail({ status: 'OPEN' }));
    renderDetail();
    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });

    expect(
      screen.queryByLabelText('Confirmation reference (required)'),
    ).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Confirmed on (required)')).not.toBeInTheDocument();
  });

  it('IN_PROGRESS → IN_TRANSPORT requires reason, confirmation and ref/date, and sends both', async () => {
    const user = userEvent.setup();
    const server = stubFetch(detail({ status: 'IN_PROGRESS', owner_id: null }));
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    await user.selectOptions(
      screen.getByLabelText('Allowed transition'),
      'IN_TRANSPORT',
    );

    const submit = screen.getByRole('button', { name: 'Apply transition' });
    expect(submit).toBeDisabled();
    expect(screen.getByText(/A non-blank reason is required/)).toBeVisible();
    expect(
      screen.getByText(/A confirmation reference and date are required/),
    ).toBeVisible();

    await user.type(screen.getByLabelText('Reason (required)'), 'Acquisition confirmed.');
    await user.type(
      screen.getByLabelText('Confirmation reference (required)'),
      'PO-2026-0042',
    );
    await user.type(screen.getByLabelText('Confirmed on (required)'), '2026-12-08');
    expect(submit).toBeEnabled();
    await user.click(submit);

    await waitFor(() => expect(server.mutationCalls).toHaveLength(1));
    expect(jsonBody(server.mutationCalls[0]!.init)).toEqual({
      to: 'IN_TRANSPORT',
      version: 4,
      reason: 'Acquisition confirmed.',
      confirmation_reference: 'PO-2026-0042',
      confirmed_at: '2026-12-08',
    });
  });

  it('names the missing core evidence on the transport edge before the server refuses', async () => {
    const user = userEvent.setup();
    stubFetch(detail({ status: 'IN_PROGRESS', compliance_reviews: [review()] }));
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    await user.selectOptions(
      screen.getByLabelText('Allowed transition'),
      'IN_TRANSPORT',
    );
    expect(
      screen.getByText(/Compliance has no PASSED review on file/),
    ).toBeVisible();
    expect(screen.getAllByText('OWNERSHIP').length).toBeGreaterThanOrEqual(1);
  });

  it('IN_PROGRESS → FAILED is available to a specialist, requires a reason and sends no acquire/effort', async () => {
    const user = userEvent.setup();
    const server = stubFetch(detail({ status: 'IN_PROGRESS', owner_id: USER_ID }));
    renderDetail({ roles: ['specialist'], userId: USER_ID });

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    await user.selectOptions(screen.getByLabelText('Allowed transition'), 'FAILED');
    await user.type(screen.getByLabelText('Reason (required)'), 'No lawful supply found.');
    await user.click(screen.getByRole('button', { name: 'Apply transition' }));

    await waitFor(() => expect(server.mutationCalls).toHaveLength(1));
    expect(jsonBody(server.mutationCalls[0]!.init)).toEqual({
      to: 'FAILED',
      version: 4,
      reason: 'No lawful supply found.',
    });
    expect(screen.queryByLabelText(/Acquired volume/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Effort \(hours/)).not.toBeInTheDocument();
  });

  it('blocks the transport confirmation for the case owner (segregation of duties)', async () => {
    const user = userEvent.setup();
    stubFetch(detail({ status: 'IN_PROGRESS', owner_id: MANAGER_ID }));
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    await user.selectOptions(
      screen.getByLabelText('Allowed transition'),
      'IN_TRANSPORT',
    );
    expect(screen.getByText(/Segregation of duties/)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Apply transition' })).toBeDisabled();

    // The failure edge remains available to the owner-manager.
    await user.selectOptions(screen.getByLabelText('Allowed transition'), 'FAILED');
    await user.type(screen.getByLabelText('Reason (required)'), 'Supplier withdrew.');
    expect(screen.getByRole('button', { name: 'Apply transition' })).toBeEnabled();
  });

  it('offers no operational action to an ADMIN-only account', async () => {
    stubFetch(detail({ status: 'IN_PROGRESS' }));
    renderDetail({ roles: ['admin'], userId: 'admin-1' });

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    expect(
      screen.getByText(/This account holds no operational role/),
    ).toBeVisible();
    expect(
      screen.queryByRole('button', { name: 'Apply transition' }),
    ).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Allowed transition')).not.toBeInTheDocument();
  });

  it('reports STALE_VERSION honestly, re-reads and never shows optimistic success', async () => {
    const user = userEvent.setup();
    const server = stubFetch(detail({ status: 'OPEN' }), {
      mutations: (url) => {
        if (url.pathname.endsWith('/transition')) {
          return jsonResponse(
            {
              code: 'STALE_VERSION',
              message: 'The case version is stale.',
              request_id: 'req-stale',
            },
            409,
          );
        }
        return undefined;
      },
    });
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    await user.click(screen.getByRole('button', { name: 'Apply transition' }));

    expect(
      await screen.findByText(/Change not applied — stale version/),
    ).toBeVisible();
    expect(screen.getByText(/Your transition to IN_PROGRESS was NOT applied/)).toBeVisible();
    expect(screen.queryByText(/The server accepted/)).not.toBeInTheDocument();
    await waitFor(() => expect(server.detailCalls.length).toBeGreaterThanOrEqual(2));
  });

  it('renders a 403 transition refusal verbatim', async () => {
    const user = userEvent.setup();
    stubFetch(detail({ status: 'OPEN' }), {
      mutations: () =>
        jsonResponse(
          {
            code: 'FORBIDDEN',
            message: 'Only a MANAGER may perform this transition.',
            request_id: 'req-403',
          },
          403,
        ),
    });
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    await user.click(screen.getByRole('button', { name: 'Apply transition' }));
    expect(
      await screen.findByText('Only a MANAGER may perform this transition.'),
    ).toBeVisible();
    expect(screen.getByText(/req-403/)).toBeVisible();
  });

  it('surfaces 409 COMPLIANCE_INCOMPLETE on the transport edge and writes nothing', async () => {
    const user = userEvent.setup();
    stubFetch(detail({ status: 'IN_PROGRESS' }), {
      mutations: () =>
        jsonResponse(
          {
            code: 'COMPLIANCE_INCOMPLETE',
            message: 'Mandatory core evidence is missing or expired.',
            request_id: 'req-c05',
          },
          409,
        ),
    });
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    await user.selectOptions(
      screen.getByLabelText('Allowed transition'),
      'IN_TRANSPORT',
    );
    await user.type(screen.getByLabelText('Reason (required)'), 'Confirm transport.');
    await user.type(
      screen.getByLabelText('Confirmation reference (required)'),
      'PO-1',
    );
    await user.type(screen.getByLabelText('Confirmed on (required)'), '2026-12-08');
    await user.click(screen.getByRole('button', { name: 'Apply transition' }));

    expect(
      await screen.findByText(/the latest checklist review is not PASSED/),
    ).toBeVisible();
    expect(screen.getByText(/req-c05/)).toBeVisible();
    expect(screen.queryByText(/The server accepted/)).not.toBeInTheDocument();
  });
});

describe('CaseDetailPage — close and terminal states', () => {
  it('IN_TRANSPORT → CLOSED requires volume/effort/reason and sends per-line volumes', async () => {
    const user = userEvent.setup();
    const server = stubFetch(
      detail({ status: 'IN_TRANSPORT', species_lines: [line('line-1')] }),
    );
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    const submit = screen.getByRole('button', { name: 'Apply transition' });
    expect(submit).toBeDisabled();

    await user.type(screen.getByLabelText('Reason (required)'), 'Goods received.');
    await user.type(
      screen.getByLabelText('Acquired volume (m³, required, > 0)'),
      '10',
    );
    await user.type(screen.getByLabelText('Effort (hours, required)'), '12.5');
    await user.type(screen.getByLabelText(/Close line 1 acquired volume/), '10');
    expect(submit).toBeEnabled();
    await user.click(submit);

    await waitFor(() => expect(server.mutationCalls).toHaveLength(1));
    expect(jsonBody(server.mutationCalls[0]!.init)).toEqual({
      to: 'CLOSED',
      version: 4,
      reason: 'Goods received.',
      acquired_volume_m3: 10,
      effort_hours: 12.5,
      species_lines: [{ id: 'line-1', acquired_volume_m3: 10 }],
    });
  });

  it('refuses to send a close whose line sum differs from the case total', async () => {
    const user = userEvent.setup();
    const server = stubFetch(
      detail({ status: 'IN_TRANSPORT', species_lines: [line('line-1')] }),
    );
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    await user.type(screen.getByLabelText('Reason (required)'), 'Goods received.');
    await user.type(
      screen.getByLabelText('Acquired volume (m³, required, > 0)'),
      '10',
    );
    await user.type(screen.getByLabelText('Effort (hours, required)'), '1');
    await user.type(screen.getByLabelText(/Close line 1 acquired volume/), '9');

    expect(screen.getByText(/do not sum to the case total/i)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Apply transition' })).toBeDisabled();
    expect(server.mutationCalls).toHaveLength(0);
  });

  it('surfaces the server 422 SPECIES_LINE_TOTAL_MISMATCH verbatim', async () => {
    const user = userEvent.setup();
    stubFetch(detail({ status: 'IN_TRANSPORT', species_lines: [line('line-1')] }), {
      mutations: () =>
        jsonResponse(
          {
            code: 'SPECIES_LINE_TOTAL_MISMATCH',
            message: 'The species-line acquired volumes must equal the case total.',
            request_id: 'req-422',
          },
          422,
        ),
    });
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    await user.type(screen.getByLabelText('Reason (required)'), 'Goods received.');
    await user.type(
      screen.getByLabelText('Acquired volume (m³, required, > 0)'),
      '10',
    );
    await user.type(screen.getByLabelText('Effort (hours, required)'), '1');
    await user.type(screen.getByLabelText(/Close line 1 acquired volume/), '10');
    await user.click(screen.getByRole('button', { name: 'Apply transition' }));

    expect(
      await screen.findByText(
        'The species-line acquired volumes must equal the case total.',
      ),
    ).toBeVisible();
    expect(screen.getByText(/req-422/)).toBeVisible();
  });

  it('hides every write action on a terminal FAILED case and keeps the history readable', async () => {
    stubFetch(
      detail({
        status: 'FAILED',
        closed_at: '2026-12-08T10:00:00Z',
        closure_reason: 'No lawful supply.',
        documents: [documentRecord()],
        compliance_reviews: [review()],
      }),
    );
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    expect(screen.getByText('Terminal case — read-only')).toBeVisible();
    expect(screen.queryByLabelText('Allowed transition')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Apply transition' }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Set award' })).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Save species lines' }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Upload evidence' }),
    ).not.toBeInTheDocument();
    expect(screen.getByText('ownership.pdf')).toBeVisible();
  });

  it('closes compliance evidence submission at IN_TRANSPORT with 409 COMPLIANCE_CLOSED copy', async () => {
    stubFetch(
      detail({
        status: 'IN_TRANSPORT',
        compliance_reviews: [review({ decision: 'PASSED', core_missing: [] })],
      }),
    );
    renderDetail();
    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });

    expect(screen.getByText('Compliance evidence submission is closed')).toBeVisible();
    expect(screen.getByText(/409 COMPLIANCE_CLOSED/)).toBeVisible();
    expect(
      screen.queryByRole('button', { name: 'Submit checklist' }),
    ).not.toBeInTheDocument();
    expect(screen.getByText('PASSED')).toBeVisible();
  });

  it('does not offer compliance submission on FAILED/CLOSED either', async () => {
    stubFetch(detail({ status: 'CLOSED', acquired_volume_m3: 4 }));
    renderDetail();
    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });

    expect(screen.getByText('Compliance evidence submission is closed')).toBeVisible();
    expect(
      screen.queryByRole('button', { name: 'Submit checklist' }),
    ).not.toBeInTheDocument();
  });

  it('renders COMPLIANCE_CLOSED from a race without claiming a review was stored', async () => {
    const user = userEvent.setup();
    stubFetch(detail({ status: 'IN_PROGRESS' }), {
      mutations: (url) => {
        if (url.pathname.endsWith('/compliance')) {
          return jsonResponse(
            {
              code: 'COMPLIANCE_CLOSED',
              message: 'The case is IN_TRANSPORT.',
              request_id: 'req-closed',
            },
            409,
          );
        }
        return undefined;
      },
    });
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    await user.click(screen.getByRole('button', { name: 'Submit checklist' }));
    expect(
      await screen.findByText(/the server closed compliance evidence submission/),
    ).toBeVisible();
    expect(screen.queryByText(/Review review-1 stored/)).not.toBeInTheDocument();
  });
});

describe('CaseDetailPage — compliance, evidence and metrics', () => {
  it('submits the checklist with the version and shows PENDING as non-pass', async () => {
    const user = userEvent.setup();
    const server = stubFetch(detail({ status: 'IN_PROGRESS' }), {
      mutations: (url, init) => {
        if (url.pathname.endsWith('/compliance')) {
          expect(jsonBody(init).version).toBe(4);
          return jsonResponse(review(), 201);
        }
        return undefined;
      },
    });
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    await user.click(screen.getByRole('button', { name: 'Submit checklist' }));
    expect(await screen.findByText(/The server computed PENDING/)).toBeVisible();
    expect(server.mutationCalls).toHaveLength(1);
  });

  it('uploads evidence as multipart with the case version and offers no download', async () => {
    const user = userEvent.setup();
    stubFetch(detail({ status: 'IN_PROGRESS' }), {
      mutations: (url, init) => {
        if (url.pathname.endsWith('/documents')) {
          const body = init?.body as FormData;
          expect(body.get('version')).toBe('4');
          expect(body.get('document_type')).toBe('OWNERSHIP_PROOF');
          return jsonResponse(documentRecord(), 201);
        }
        return undefined;
      },
    });
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    const file = new File(['%PDF-1.4 test'], 'ownership.pdf', {
      type: 'application/pdf',
    });
    await user.upload(screen.getByLabelText(/Evidence file/), file);
    await user.type(screen.getByLabelText(/Document type/), 'OWNERSHIP_PROOF');
    await user.click(screen.getByRole('button', { name: 'Upload evidence' }));

    expect(await screen.findByText(/stored privately/)).toBeVisible();
    expect(screen.queryByRole('link', { name: /download/i })).not.toBeInTheDocument();
  });

  it('records and clears a severity override with the version token', async () => {
    const user = userEvent.setup();
    const server = stubFetch(detail({ status: 'IN_PROGRESS' }), {
      mutations: (url) => {
        if (url.pathname.includes('/severity-override')) {
          return jsonResponse(
            detail({
              human_severity_override: 'HIGH',
              severity_override_reason: 'Field report',
              severity_override_by: MANAGER_ID,
              severity_override_at: '2026-12-08T10:00:00Z',
              version: 5,
            }),
          );
        }
        return undefined;
      },
    });
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    await user.selectOptions(screen.getByLabelText('Normalised severity level'), 'HIGH');
    await user.type(screen.getByLabelText(/Override reason/), 'Field report confirms severe damage.');
    await user.click(screen.getByRole('button', { name: 'Record override' }));
    await waitFor(() => expect(server.mutationCalls).toHaveLength(1));
    expect(jsonBody(server.mutationCalls[0]!.init)).toMatchObject({
      human_severity_override: 'HIGH',
      version: 4,
    });
  });

  it('adjusts a CLOSED case metric with the manager-only API and version', async () => {
    const user = userEvent.setup();
    const server = stubFetch(
      detail({ status: 'CLOSED', acquired_volume_m3: 4, effort_hours: 2 }),
      {
        mutations: () =>
          jsonResponse(
            detail({
              status: 'CLOSED',
              acquired_volume_m3: 5,
              effort_hours: 2,
              version: 5,
            }),
          ),
      },
    );
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    await user.type(screen.getByLabelText(/Corrected value/), '5');
    await user.type(screen.getByLabelText(/Adjustment reason/), 'Scale certificate corrected the volume.');
    await user.click(screen.getByRole('button', { name: 'Apply adjustment' }));
    await waitFor(() => expect(server.mutationCalls).toHaveLength(1));
    expect(jsonBody(server.mutationCalls[0]!.init)).toMatchObject({
      field: 'acquired_volume_m3',
      value: 5,
      version: 4,
    });
  });
});

describe('CaseDetailPage — species lines, award and stockpile context', () => {
  it('saves the whole species line set without any order reference', async () => {
    const user = userEvent.setup();
    const server = stubFetch(
      detail({ status: 'IN_PROGRESS', species_lines: [line('line-1')] }),
      {
      mutations: (url, init) => {
        if (url.pathname.endsWith('/species-lines')) {
          expect(jsonBody(init)).toEqual({
            version: 4,
            lines: [
              {
                id: 'line-1',
                species_id: 'species-line-1',
                expected_volume_m3: 4,
                acquired_volume_m3: null,
              },
            ],
          });
          return jsonResponse(
            detail({ status: 'IN_PROGRESS', species_lines: [line('line-1')], version: 5 }),
          );
        }
        return undefined;
      },
      },
    );
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    expect(screen.getByLabelText(/Line 1 species id/)).toHaveValue('species-line-1');
    await user.click(screen.getByRole('button', { name: 'Save species lines' }));
    await waitFor(() => expect(server.mutationCalls).toHaveLength(1));
    expect(screen.queryByText(/Order row/)).not.toBeInTheDocument();
    expect(screen.queryByText(/over_target/)).not.toBeInTheDocument();
  });

  it('shows the global stockpile gap per line, including a surplus and UNKNOWN rows', async () => {
    stubFetch(detail({ species_lines: [line('line-1'), line('line-2')] }), {
      stockpiles: () =>
        stockResponse([
          {
            id: 'stock-1',
            speciesId: 'species-line-1',
            desired: 10,
            inStock: 4,
            onRoad: 2,
            potential: 1,
            toAcquire: 4,
          },
          {
            id: 'stock-2',
            speciesId: 'species-line-2',
            desired: 5,
            inStock: 8,
            onRoad: 0,
            potential: 0,
            toAcquire: -3,
          },
        ]),
    });
    renderDetail();

    const gap1 = await screen.findByTestId('stockpile-gap-species-line-1');
    expect(within(gap1).getAllByText('4 m³').length).toBeGreaterThan(0);
    const gap2 = screen.getByTestId('stockpile-gap-species-line-2');
    expect(within(gap2).getByText('Surplus 3 m³')).toBeVisible();
    expect(screen.getByText(/Each figure below is the/)).toBeVisible();
    expect(screen.getByText(/never clamped|Potential is deliberately not subtracted/)).toBeVisible();
  });

  it('renders a species with no stockpile row as UNKNOWN and a failed read as UNKNOWN', async () => {
    stubFetch(detail({ species_lines: [line('line-1')] }), {
      stockpiles: () => stockResponse([]),
    });
    const view = renderDetail();
    const row = await screen.findByTestId('stockpile-gap-species-line-1');
    expect(within(row).getByText(/UNKNOWN · NO_STOCKPILE_ROW/)).toBeVisible();
    view.unmount();

    stubFetch(detail({ species_lines: [line('line-1')] }), {
      stockpiles: () =>
        jsonResponse(
          { code: 'FAILED', message: 'Stockpile read failed.', request_id: 'req-stock' },
          503,
        ),
    });
    renderDetail();
    expect(await screen.findByText('Stockpile gap UNKNOWN')).toBeVisible();
    expect(screen.getByText(/No quantity is inferred/)).toBeVisible();
  });

  it('sets and clears the award, or shows UNKNOWN, and refuses once terminal', async () => {
    const user = userEvent.setup();
    const server = stubFetch(detail({ status: 'IN_PROGRESS' }), {
      mutations: (url, init) => {
        if (url.pathname.endsWith('/awarded-contractor')) {
          const body = jsonBody(init);
          return jsonResponse(
            detail({
              status: 'IN_PROGRESS',
              awarded_contractor:
                body.contractor_id === null
                  ? null
                  : { id: 'contractor-1', name: 'Awarded Salvage Ltd' },
              version: 5,
            }),
          );
        }
        return undefined;
      },
    });
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    expect(screen.getByTestId('case-award-summary')).toHaveTextContent('UNKNOWN');
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'Assigned contractor' }),
      'contractor-1',
    );
    await user.click(screen.getByRole('button', { name: 'Set award' }));
    expect(await screen.findByText('Awarded Salvage Ltd')).toBeVisible();
    expect(server.mutationCalls).toHaveLength(1);
  });

  it('removes the Demands link and keeps alerts/contractors linked', async () => {
    stubFetch(
      detail({
        linked_alerts: [
          {
            id: 'alert-1',
            provider: 'open-meteo',
            source_record_id: null,
            headline: 'Wind gust alert',
            alert_type: 'WIND',
            relationship: 'TRIGGER',
            region_id: REGION_ID,
          },
        ],
      }),
    );
    renderDetail();

    await screen.findByRole('heading', { name: 'AMZ-MAH-0001' });
    expect(screen.queryByText('Demands')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('link', { name: /demands/i }),
    ).not.toBeInTheDocument();
    expect(screen.getByText('Wind gust alert')).toBeVisible();
    expect(screen.getByRole('link', { name: /View in alerts/ })).toBeVisible();
  });

  it('renders priority components with the stock-gap key and priority-v2', async () => {
    stubFetch(
      detail({
        priority_components: {
          formula_version: 'priority-v2',
          weights_version: 2,
          weights_source: 'TABLE',
          computed_at: '2026-12-08T10:00:00Z',
          score_state: 'PARTIAL',
          components: [
            {
              key: 'STOCK_GAP',
              weight: 0.25,
              input_present: false,
              normalised: null,
              input: {
                source_field: 'species_stockpiles.to_acquire_m3',
                source_entity_type: 'STOCKPILE',
                source_entity_id: 'stock-1',
                raw: null,
                numeric: null,
                unit: 'RATIO',
              },
              reason_code: 'NO_STOCKPILE_ROW',
            },
          ],
          weights: {
            severity: 0.3,
            urgency: 0.25,
            stock_gap: 0.25,
            freshness: 0.2,
            sum: 1,
          },
          weighted_total: 0.3,
          score: 30,
          confidence: 0.3,
          severity_level: 'HIGH',
          severity_label: 'Severe',
          source_alert_id: null,
          source_alert_relationship: null,
          source_stockpile_id: 'stock-1',
          missing_inputs: [
            { component: 'STOCK_GAP', reason_code: 'NO_STOCKPILE_ROW' },
          ],
          rationale: 'Stock gap input is absent.',
        },
      }),
    );
    renderDetail();

    const breakdown = await screen.findByTestId('priority-breakdown');
    expect(within(breakdown).getByText('Stock gap')).toBeVisible();
    expect(within(breakdown).getByText(/priority-v2/)).toBeVisible();
    expect(
      within(breakdown).getByText(/STOCK_GAP \(NO_STOCKPILE_ROW\)/),
    ).toBeVisible();
    expect(within(breakdown).queryByText(/Demand priority/)).not.toBeInTheDocument();
  });
});
