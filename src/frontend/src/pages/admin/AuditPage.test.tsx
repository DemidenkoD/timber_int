import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { setAccessToken } from '@/lib/api';
import { demoUser, makeAuthValue, renderWithProviders } from '@/test/render';
import { AdminAuditPage } from './AuditPage';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

interface AuditRoutes {
  audit?: (url: URL) => Response;
  regions?: (url: URL) => Response;
  cases?: (url: URL, init?: RequestInit) => Response;
}

function stubFetch(routes: AuditRoutes = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    if (url.pathname === '/api/v1/admin/audit') {
      return (routes.audit ?? (() => emptyAudit()))(url);
    }
    if (url.pathname === '/api/v1/regions') {
      return (routes.regions ?? (() => jsonResponse(REGIONS)))(url);
    }
    if (url.pathname === '/api/v1/export/cases') {
      return (routes.cases ?? (() => jsonResponse(EXPORT_JSON)))(url, init);
    }
    return jsonResponse(
      { code: 'NOT_FOUND', message: `unexpected ${url.pathname}`, request_id: 'test' },
      404,
    );
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function emptyAudit() {
  return jsonResponse({
    generated_at: '2026-12-06T12:00:00Z',
    count: 0,
    next_offset: null,
    items: [],
  });
}

const createObjectUrlDescriptor = Object.getOwnPropertyDescriptor(
  URL,
  'createObjectURL',
);
const revokeObjectUrlDescriptor = Object.getOwnPropertyDescriptor(
  URL,
  'revokeObjectURL',
);

function stubObjectUrls() {
  const createObjectURL = vi.fn((_blob: Blob) => 'blob:case-export');
  const revokeObjectURL = vi.fn();
  Object.defineProperty(URL, 'createObjectURL', {
    configurable: true,
    writable: true,
    value: createObjectURL,
  });
  Object.defineProperty(URL, 'revokeObjectURL', {
    configurable: true,
    writable: true,
    value: revokeObjectURL,
  });
  return { createObjectURL, revokeObjectURL };
}

function restoreObjectUrls() {
  if (createObjectUrlDescriptor) {
    Object.defineProperty(URL, 'createObjectURL', createObjectUrlDescriptor);
  } else {
    Reflect.deleteProperty(URL, 'createObjectURL');
  }
  if (revokeObjectUrlDescriptor) {
    Object.defineProperty(URL, 'revokeObjectURL', revokeObjectUrlDescriptor);
  } else {
    Reflect.deleteProperty(URL, 'revokeObjectURL');
  }
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
  restoreObjectUrls();
});

function adminAuth() {
  return makeAuthValue({ user: { ...demoUser, roles: ['admin'] } });
}

const REGIONS = [
  {
    id: 'region-1',
    code: 'SAM-AMZ',
    name: 'Amazon',
    parent_id: null,
    active: true,
  },
];

function auditRow(overrides: Record<string, unknown> = {}) {
  return {
    id: 'audit-1',
    created_at: '2026-12-06T10:00:00Z',
    actor_type: 'USER',
    actor_id: 'user-1',
    actor_username: 'analyst',
    action: 'case.created',
    entity_type: 'case',
    entity_id: 'case-1',
    before: null,
    after: { status: 'DETECTED' },
    request_id: 'req-1',
    mode: 'LIVE',
    region_id: 'region-1',
    ...overrides,
  };
}

const EXPORT_JSON = {
  generated_at: '2026-12-06T12:00:00Z',
  mode: 'LIVE',
  items: [
    {
      case_id: 'case-1',
      case_key: 'CASE-1',
      reference: 'AMZ-MAH-0001',
      region_id: 'region-1',
      status: 'CLOSED',
      conversion_bucket: 'ACQUIRED',
      created_at: '2026-12-01T10:00:00Z',
      closed_at: '2026-12-02T10:00:00Z',
      lead_time_hours: 24,
      lead_time_basis: 'TRIGGER_ALERT_FETCHED_AT',
      acquired_volume_m3: 12.5,
      effort_hours: 3,
      human_severity_override: null,
      human_severity_override_raw: null,
      severity_override_history: [],
      mode: 'LIVE',
    },
  ],
  aggregate: {
    cohort_size: 1,
    buckets: {
      ACQUIRED: 1,
      CLOSED_WITHOUT_ACQUISITION: 0,
      FAILED: 0,
      IN_PROGRESS: 0,
    },
    closed_cohort_size: 1,
    // Null because the denominator is zero on other rows; it must stay `—`.
    conversion_rate: null,
    lead_time_hours_count: 1,
    lead_time_hours_mean: null,
    acquired_volume_m3_total: 12.5,
    effort_hours_total: 3,
  },
};

function auditCalls(fetchMock: ReturnType<typeof stubFetch>): URL[] {
  return fetchMock.mock.calls
    .map(([input]) => new URL(String(input), 'http://localhost'))
    .filter((url) => url.pathname === '/api/v1/admin/audit');
}

describe('AdminAuditPage', () => {
  it('requests one LIVE namespace page by default with no empty filters', async () => {
    const fetchMock = stubFetch({
      audit: () =>
        jsonResponse({
          generated_at: '2026-12-06T12:00:00Z',
          count: 1,
          next_offset: null,
          items: [auditRow()],
        }),
    });

    renderWithProviders(<AdminAuditPage />, { auth: adminAuth() });

    expect(await screen.findByText('case.created')).toBeVisible();

    const [first] = auditCalls(fetchMock);
    expect(first).toBeDefined();
    const params = first?.searchParams;
    expect(params?.get('mode')).toBe('LIVE');
    expect(params?.get('limit')).toBe('50');
    expect(params?.get('offset')).toBe('0');
    for (const key of ['action', 'actor_type', 'entity_type', 'since', 'until']) {
      expect(params?.has(key)).toBe(false);
    }

    expect(first?.searchParams.get('action')).toBeNull();
    expect(screen.getByText(/Page of 1 entries/)).toBeVisible();
    expect(screen.queryByText(/1 total/i)).not.toBeInTheDocument();
  });

  it('refetches when Apply is pressed without changing any filter', async () => {
    const fetchMock = stubFetch();
    const user = userEvent.setup();
    renderWithProviders(<AdminAuditPage />, { auth: adminAuth() });

    await screen.findByText(/No audit entries in this page/);
    await user.click(screen.getByRole('button', { name: 'Apply filters' }));

    // A no-op Apply must still reload; otherwise beginLoad would leave the
    // loading skeleton on screen forever.
    await waitFor(() => expect(auditCalls(fetchMock)).toHaveLength(2));
    expect(await screen.findByText(/No audit entries in this page/)).toBeVisible();
  });

  it('submits filters as query parameters and marks a REPLAY namespace', async () => {
    const fetchMock = stubFetch({
      audit: () =>
        jsonResponse({
          generated_at: '2026-12-06T12:00:00Z',
          count: 0,
          next_offset: null,
          items: [],
        }),
    });

    const user = userEvent.setup();
    renderWithProviders(<AdminAuditPage />, { auth: adminAuth() });

    await waitFor(() => expect(auditCalls(fetchMock)).toHaveLength(1));

    fireEvent.change(screen.getByLabelText(/^Action$/), {
      target: { value: 'case.created' },
    });
    await user.selectOptions(screen.getByLabelText(/^Actor type$/), 'SYSTEM');
    fireEvent.change(screen.getByLabelText(/^Entity type$/), {
      target: { value: 'case' },
    });
    await user.selectOptions(screen.getByLabelText(/^Mode$/), 'REPLAY');
    // Before Apply the badge must still describe the rows on screen (LIVE).
    expect(screen.getByTitle('Live operational namespace')).toBeVisible();
    fireEvent.change(screen.getByLabelText(/^Since/), {
      target: { value: '2026-12-01T10:00' },
    });
    fireEvent.change(screen.getByLabelText(/^Until/), {
      target: { value: '2026-12-02T11:30' },
    });
    await user.selectOptions(screen.getByLabelText(/^Page size$/), '100');

    await user.click(screen.getByRole('button', { name: 'Apply filters' }));

    await waitFor(() => expect(auditCalls(fetchMock)).toHaveLength(2));

    const applied = auditCalls(fetchMock)[1];
    const params = applied?.searchParams;
    expect(params?.get('action')).toBe('case.created');
    expect(params?.get('actor_type')).toBe('SYSTEM');
    expect(params?.get('entity_type')).toBe('case');
    expect(params?.get('mode')).toBe('REPLAY');
    expect(params?.get('limit')).toBe('100');
    expect(params?.get('offset')).toBe('0');
    expect(params?.get('since')).toBe(
      new Date('2026-12-01T10:00').toISOString(),
    );
    expect(params?.get('until')).toBe(
      new Date('2026-12-02T11:30').toISOString(),
    );

    expect(
      await screen.findByText('Replay namespace — not production history.'),
    ).toBeVisible();
    expect(screen.getByTitle(/Replay namespace/)).toBeVisible();
  });

  it('ignores a stale namespace response that resolves after a newer one', async () => {
    const pending: Array<{ resolve: (response: Response) => void }> = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = new URL(String(input), 'http://localhost');
        if (url.pathname === '/api/v1/regions') {
          return Promise.resolve(jsonResponse(REGIONS));
        }
        if (url.pathname === '/api/v1/admin/audit') {
          return new Promise<Response>((resolve) => {
            pending.push({ resolve });
          });
        }
        return Promise.resolve(
          jsonResponse(
            { code: 'NOT_FOUND', message: 'unexpected', request_id: 'test' },
            404,
          ),
        );
      }),
    );

    const user = userEvent.setup();
    renderWithProviders(<AdminAuditPage />, { auth: adminAuth() });
    await waitFor(() => expect(pending).toHaveLength(1));

    await user.selectOptions(screen.getByLabelText(/^Mode$/), 'REPLAY');
    // The submit button is disabled while the first page is in flight, so use
    // the form's submit event directly: overlapping requests are exactly what
    // the stale-response guard must survive.
    const filterForm = screen.getByLabelText(/^Mode$/).closest('form');
    expect(filterForm).not.toBeNull();
    fireEvent.submit(filterForm as HTMLFormElement);
    await waitFor(() => expect(pending).toHaveLength(2));

    // The newer REPLAY request settles first and renders.
    pending[1]?.resolve(
      jsonResponse({
        generated_at: '2026-12-06T12:00:00Z',
        count: 1,
        next_offset: null,
        items: [
          auditRow({ id: 'replay-1', action: 'replay.event', mode: 'REPLAY' }),
        ],
      }),
    );
    expect(await screen.findByText('replay.event')).toBeVisible();

    // The older LIVE request is stale and must never replace the replay page.
    pending[0]?.resolve(
      jsonResponse({
        generated_at: '2026-12-06T12:00:00Z',
        count: 1,
        next_offset: null,
        items: [auditRow({ id: 'live-1', action: 'stale.live.event' })],
      }),
    );
    expect(screen.getByText('replay.event')).toBeVisible();
    // Let the stale promise flush before asserting its absence; a waitFor that
    // runs before the flush would pass vacuously.
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.queryByText('stale.live.event')).not.toBeInTheDocument();
    expect(screen.getByText('replay.event')).toBeVisible();
  });

  it('drops the previous page synchronously when a new namespace is applied', async () => {    const pending: Array<{ resolve: (response: Response) => void }> = [];
    let auditCall = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = new URL(String(input), 'http://localhost');
        if (url.pathname === '/api/v1/regions') {
          return Promise.resolve(jsonResponse(REGIONS));
        }
        if (url.pathname === '/api/v1/admin/audit') {
          auditCall += 1;
          if (auditCall === 1) {
            return Promise.resolve(
              jsonResponse({
                generated_at: '2026-12-06T12:00:00Z',
                count: 1,
                next_offset: null,
                items: [auditRow({ action: 'live.visible' })],
              }),
            );
          }
          return new Promise<Response>((resolve) => {
            pending.push({ resolve });
          });
        }
        return Promise.resolve(
          jsonResponse(
            { code: 'NOT_FOUND', message: 'unexpected', request_id: 'test' },
            404,
          ),
        );
      }),
    );

    const user = userEvent.setup();
    renderWithProviders(<AdminAuditPage />, { auth: adminAuth() });
    expect(await screen.findByText('live.visible')).toBeVisible();

    await user.selectOptions(screen.getByLabelText(/^Mode$/), 'REPLAY');
    await user.click(screen.getByRole('button', { name: 'Apply filters' }));

    // beginLoad runs in the same event: no LIVE row survives under REPLAY.
    expect(screen.queryByText('live.visible')).not.toBeInTheDocument();
    expect(screen.getByText('Loading audit entries')).toBeVisible();

    await waitFor(() => expect(pending).toHaveLength(1));
    pending[0]?.resolve(
      jsonResponse({
        generated_at: '2026-12-06T12:00:00Z',
        count: 1,
        next_offset: null,
        items: [
          auditRow({ id: 'replay-2', action: 'replay.visible', mode: 'REPLAY' }),
        ],
      }),
    );
    expect(await screen.findByText('replay.visible')).toBeVisible();
  });

  it('pages only with next_offset and keeps the filters applied', async () => {
    const fetchMock = stubFetch({
      audit: (url) => {
        const offset = url.searchParams.get('offset');
        if (offset === '2') {
          return jsonResponse({
            generated_at: '2026-12-06T12:00:00Z',
            count: 1,
            next_offset: null,
            items: [auditRow({ id: 'audit-3', action: 'case.updated' })],
          });
        }
        return jsonResponse({
          generated_at: '2026-12-06T12:00:00Z',
          count: 2,
          next_offset: 2,
          items: [
            auditRow(),
            auditRow({ id: 'audit-2', action: 'case.assigned' }),
          ],
        });
      },
    });

    const user = userEvent.setup();
    renderWithProviders(<AdminAuditPage />, { auth: adminAuth() });

    expect(await screen.findByText('case.assigned')).toBeVisible();
    expect(screen.getByText(/Page of 2 entries/)).toBeVisible();

    await user.click(screen.getByRole('button', { name: 'Next page' }));

    expect(await screen.findByText('case.updated')).toBeVisible();
    expect(screen.getByText(/Page of 1 entries/)).toBeVisible();
    expect(screen.getByText(/last page reached/)).toBeVisible();

    const calls = auditCalls(fetchMock);
    expect(calls).toHaveLength(2);
    expect(calls[1]?.searchParams.get('offset')).toBe('2');
    expect(calls[1]?.searchParams.get('mode')).toBe('LIVE');
    expect(
      screen.getByRole('button', { name: 'Next page' }),
    ).toBeDisabled();
  });

  it('uses the required empty-state wording', async () => {
    stubFetch();

    renderWithProviders(<AdminAuditPage />, { auth: adminAuth() });

    expect(await screen.findByText('No audit entries in this page')).toBeVisible();
    expect(
      screen.getByText('An empty log is not evidence that no actions occurred.'),
    ).toBeVisible();
  });

  it('renders a permission state on 403', async () => {
    stubFetch({
      audit: () =>
        jsonResponse(
          { code: 'FORBIDDEN', message: 'Administrators only', request_id: 'req-403' },
          403,
        ),
    });

    renderWithProviders(<AdminAuditPage />, { auth: adminAuth() });

    expect(await screen.findByText('Audit log is restricted')).toBeVisible();
    expect(screen.queryByText(/Error:/)).not.toBeInTheDocument();
    // The export panel remains available to managers even when the audit read
    // is denied.
    expect(screen.getByText('Case export')).toBeVisible();
  });

  it('renders before/after payloads as inert text', async () => {
    stubFetch({
      audit: () =>
        jsonResponse({
          generated_at: '2026-12-06T12:00:00Z',
          count: 1,
          next_offset: null,
          items: [
            auditRow({
              before: { status: 'DETECTED', password: 'never-shown' },
              after: {
                status: 'UNDER_REVIEW',
                html: "<script>alert('x')</script>",
              },
            }),
          ],
        }),
    });

    const user = userEvent.setup();
    const { container } = renderWithProviders(<AdminAuditPage />, {
      auth: adminAuth(),
    });

    await screen.findByText('case.created');
    await user.click(screen.getByRole('button', { name: 'Details' }));

    const before = screen.getByRole('region', { name: 'Before' });
    const after = screen.getByRole('region', { name: 'After' });
    expect(before.querySelector('pre')?.textContent).toContain(
      '"password": "never-shown"',
    );
    expect(after.querySelector('pre')?.textContent).toContain('<script>');
    expect(after.querySelector('script')).toBeNull();
    expect(container.querySelector('script')).toBeNull();
  });

  it('renders the JSON aggregate honestly with all four buckets', async () => {
    stubFetch();

    const user = userEvent.setup();
    renderWithProviders(<AdminAuditPage />, { auth: adminAuth() });

    await screen.findByText(/No audit entries in this page/);
    await user.click(screen.getByRole('button', { name: 'Run export' }));

    const aggregate = await screen.findByRole('region', {
      name: 'Export aggregate',
    });

    for (const bucket of [
      'ACQUIRED',
      'CLOSED_WITHOUT_ACQUISITION',
      'FAILED',
      'IN_PROGRESS',
    ]) {
      expect(within(aggregate).getByText(bucket)).toBeVisible();
    }

    const conversion = within(aggregate).getByText('Conversion rate').closest('div');
    expect(conversion?.querySelector('dd')?.textContent).toBe('—');

    const leadMean = within(aggregate)
      .getByText('Lead time mean (h)')
      .closest('div');
    expect(leadMean?.querySelector('dd')?.textContent).toBe('—');

    expect(within(aggregate).getByText('Cohort size').closest('div')).toHaveTextContent(
      '1',
    );
    expect(screen.getByText('CASE-1')).toBeVisible();
  });

  it('renders a missing aggregate or bucket value as an em dash, not zero', async () => {
    stubFetch({
      cases: () =>
        jsonResponse({
          ...EXPORT_JSON,
          aggregate: {
            ...EXPORT_JSON.aggregate,
            cohort_size: null,
            buckets: {
              ...EXPORT_JSON.aggregate.buckets,
              FAILED: null,
            },
          },
        }),
    });

    const user = userEvent.setup();
    renderWithProviders(<AdminAuditPage />, { auth: adminAuth() });

    await screen.findByText(/No audit entries in this page/);
    await user.click(screen.getByRole('button', { name: 'Run export' }));

    const aggregate = await screen.findByRole('region', {
      name: 'Export aggregate',
    });

    const cohort = within(aggregate).getByText('Cohort size').closest('div');
    expect(cohort?.querySelector('dd')?.textContent).toBe('—');

    const failed = within(aggregate).getByText('FAILED').closest('div');
    expect(failed?.querySelector('dd')?.textContent).toBe('—');
    expect(failed?.querySelector('dd')?.textContent).not.toBe('0');

    // A real zero stays a zero.
    const acquired = within(aggregate).getByText('ACQUIRED').closest('div');
    expect(acquired?.querySelector('dd')?.textContent).toBe('1');
  });

  it('renders severity override history as inert text with em dashes for nulls', async () => {
    stubFetch({
      cases: () =>
        jsonResponse({
          ...EXPORT_JSON,
          items: [
            {
              ...(EXPORT_JSON.items[0] ?? {}),
              severity_override_history: [
                {
                  level: 'HIGH',
                  raw: 'Severe',
                  reason: 'storm damage',
                  actor_id: 'user-1',
                  at: '2026-12-03T09:00:00Z',
                  action: 'SET',
                },
                {
                  level: null,
                  raw: null,
                  reason: 'restored',
                  actor_id: null,
                  at: null,
                  action: 'CLEARED',
                },
              ],
            },
          ],
        }),
    });

    const user = userEvent.setup();
    renderWithProviders(<AdminAuditPage />, {
      auth: adminAuth(),
    });

    await screen.findByText(/No audit entries in this page/);
    await user.click(screen.getByRole('button', { name: 'Run export' }));

    expect(
      await screen.findByRole('region', { name: 'Exported case rows' }),
    ).toBeVisible();
    const historyCell = screen.getByRole('cell', {
      name: /HIGH · SET · 2026-12-03 09:00:00 UTC/,
    });
    expect(historyCell).toBeVisible();
    expect(historyCell.textContent).toContain('— · CLEARED · —');
    expect(historyCell.querySelector('script')).toBeNull();
  });

  it('downloads CSV with the bearer header, text/csv and a revoked object URL', async () => {
    const { createObjectURL, revokeObjectURL } = stubObjectUrls();
    let clickedAnchors: HTMLAnchorElement[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(
      function (this: HTMLAnchorElement) {
        clickedAnchors = [...clickedAnchors, this];
      },
    );

    const fetchMock = stubFetch({
      cases: (url) => {
        if (url.searchParams.get('format') === 'csv') {
          return new Response('case_id,case_key\ncase-1,CASE-1\n', {
            status: 200,
            headers: { 'content-type': 'text/csv; charset=utf-8' },
          });
        }
        return jsonResponse(EXPORT_JSON);
      },
    });

    setAccessToken('csv-token');
    const user = userEvent.setup();
    renderWithProviders(<AdminAuditPage />, { auth: adminAuth() });

    await screen.findByText(/No audit entries in this page/);
    await user.selectOptions(screen.getByLabelText(/^Format$/), 'csv');
    fireEvent.change(screen.getByLabelText(/^From/), {
      target: { value: '2026-12-01' },
    });
    fireEvent.change(screen.getByLabelText(/^To/), {
      target: { value: '2026-12-05' },
    });

    await user.click(screen.getByRole('button', { name: 'Download CSV' }));

    await waitFor(() => expect(createObjectURL).toHaveBeenCalledTimes(1));
    const downloadedBlob = createObjectURL.mock.calls[0]?.[0];
    expect(downloadedBlob?.type).toContain('text/csv');

    const csvCall = fetchMock.mock.calls.find(([input]) => {
      const url = String(input);
      return url.includes('/export/cases') && url.includes('format=csv');
    });
    expect(csvCall).toBeTruthy();
    const [rawUrl, init] = csvCall ?? [];
    expect(String(rawUrl)).not.toContain('csv-token');
    expect(new Headers(init?.headers).get('authorization')).toBe(
      'Bearer csv-token',
    );
    expect(new Headers(init?.headers).get('accept')).toBe('text/csv');

    expect(revokeObjectURL).toHaveBeenCalledWith('blob:case-export');
    expect(clickedAnchors).toHaveLength(1);
    expect(clickedAnchors[0]?.download).toBe(
      'cases-2026-12-01-2026-12-05.csv',
    );
    expect(
      await screen.findByText(/case\.exported audit entry/),
    ).toBeVisible();
    expect(screen.queryByText(/download started/i)).not.toBeInTheDocument();
  });

  it('discards an older export that resolves after a newer one', async () => {
    const { createObjectURL, revokeObjectURL } = stubObjectUrls();
    const pending: Array<{ format: string; resolve: (response: Response) => void }> = [];

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = new URL(String(input), 'http://localhost');
        if (url.pathname === '/api/v1/regions') {
          return Promise.resolve(jsonResponse(REGIONS));
        }
        if (url.pathname === '/api/v1/admin/audit') {
          return Promise.resolve(emptyAudit());
        }
        if (url.pathname === '/api/v1/export/cases') {
          const format = url.searchParams.get('format') ?? 'json';
          return new Promise<Response>((resolve) => {
            pending.push({ format, resolve });
          });
        }
        return Promise.resolve(
          jsonResponse(
            { code: 'NOT_FOUND', message: 'unexpected', request_id: 'test' },
            404,
          ),
        );
      }),
    );

    const user = userEvent.setup();
    renderWithProviders(<AdminAuditPage />, { auth: adminAuth() });
    await screen.findByText(/No audit entries in this page/);

    const exportForm = screen.getByLabelText(/^Format$/).closest('form');
    expect(exportForm).not.toBeNull();

    // Export 1: CSV, left pending.
    await user.selectOptions(screen.getByLabelText(/^Format$/), 'csv');
    await user.click(screen.getByRole('button', { name: 'Download CSV' }));
    await waitFor(() => expect(pending).toHaveLength(1));
    expect(pending[0]?.format).toBe('csv');

    // Export 2: JSON, submitted while the CSV export is in flight.
    await user.selectOptions(screen.getByLabelText(/^Format$/), 'json');
    fireEvent.submit(exportForm as HTMLFormElement);
    await waitFor(() => expect(pending).toHaveLength(2));
    expect(pending[1]?.format).toBe('json');

    // The newer export settles first and renders.
    pending[1]?.resolve(jsonResponse(EXPORT_JSON));
    await screen.findByRole('region', { name: 'Export aggregate' });
    expect(screen.getByText('CASE-1')).toBeVisible();
    expect(screen.getByText('AMZ-MAH-0001')).toBeVisible();
    expect(screen.getByText(/Export generated\. A case\.exported/)).toBeVisible();

    // The older CSV finishes late: no object URL, no CSV notice, no repaint of
    // the stale run over the current JSON result.
    pending[0]?.resolve(
      new Response('case_id,case_key\nstale,CASE-STALE\n', {
        status: 200,
        headers: { 'content-type': 'text/csv; charset=utf-8' },
      }),
    );
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(createObjectURL).not.toHaveBeenCalled();
    expect(revokeObjectURL).not.toHaveBeenCalled();
    expect(screen.queryByText(/CSV generated in your browser/)).not.toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Export aggregate' })).toBeVisible();
    expect(screen.getByText('CASE-1')).toBeVisible();
    expect(screen.queryByText('CASE-STALE')).not.toBeInTheDocument();
  });

  it('shows the specialist export message on 403', async () => {
    stubFetch({
      cases: () =>
        jsonResponse(
          {
            code: 'FORBIDDEN',
            message: 'Export is available to administrators and managers',
            request_id: 'req-export',
          },
          403,
        ),
    });

    const user = userEvent.setup();
    renderWithProviders(<AdminAuditPage />, { auth: adminAuth() });

    await screen.findByText(/No audit entries in this page/);
    await user.click(screen.getByRole('button', { name: 'Run export' }));

    expect(
      await screen.findByText('Export is limited to administrators and managers.'),
    ).toBeVisible();
  });
});
