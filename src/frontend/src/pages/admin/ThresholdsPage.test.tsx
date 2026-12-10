import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { demoUser, makeAuthValue, renderWithProviders } from '@/test/render';
import { AdminThresholdsPage } from './ThresholdsPage';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

interface ThresholdRoutes {
  regions?: (url: URL) => Response;
  thresholds?: (url: URL) => Response;
  weights?: (url: URL) => Response;
}

function stubFetch(routes: ThresholdRoutes = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    if (url.pathname === '/api/v1/regions') {
      return (routes.regions ?? (() => jsonResponse(REGIONS)))(url);
    }
    if (url.pathname === '/api/v1/admin/thresholds') {
      return (routes.thresholds ?? (() => jsonResponse(THRESHOLDS_NONE)))(url);
    }
    if (url.pathname === '/api/v1/admin/priority-weights') {
      return (routes.weights ?? (() => jsonResponse(WEIGHTS)))(url);
    }
    return jsonResponse(
      { code: 'NOT_FOUND', message: `unexpected ${url.pathname}`, request_id: 'test' },
      404,
    );
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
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

const THRESHOLD = {
  id: 'threshold-1',
  mode: 'LIVE',
  region_id: 'region-1',
  rule_id: 'WIND_SPEED_HIGH',
  version: 2,
  metric: 'WIND_SPEED',
  comparator: 'GTE',
  threshold_value: 60,
  window_hours: 1,
  weather_codes: [],
  all_of_rule_ids: [],
  severity: 'HIGH',
  enabled: true,
  effective_from: '2026-12-01T00:00:00Z',
  created_by: 'user-1',
  created_at: '2026-12-01T00:00:00Z',
  note: 'seeded threshold',
};

const THRESHOLDS_NONE = {
  region_id: 'region-1',
  mode: 'LIVE',
  as_of: '2026-12-06T12:00:00Z',
  coverage: 'NONE',
  effective: [],
  history: null,
};

const WEIGHT_VALUES = {
  severity: 0.4,
  urgency: 0.3,
  stock_gap: 0.2,
  freshness: 0.1,
  sum: 1,
};

const WEIGHTS = {
  mode: 'LIVE',
  active: {
    id: 'weights-1',
    mode: 'LIVE',
    version: 1,
    weights: WEIGHT_VALUES,
    effective_from: '2026-12-01T00:00:00Z',
    created_by: null,
    created_at: '2026-12-01T00:00:00Z',
    note: 'seeded weights',
    active: true,
  },
  versions: [
    {
      id: 'weights-1',
      mode: 'LIVE',
      version: 1,
      weights: WEIGHT_VALUES,
      effective_from: '2026-12-01T00:00:00Z',
      created_by: null,
      created_at: '2026-12-01T00:00:00Z',
      note: 'seeded weights',
      active: true,
    },
  ],
  default_weights: WEIGHT_VALUES,
};

function thresholdCalls(fetchMock: ReturnType<typeof stubFetch>): URL[] {
  return fetchMock.mock.calls
    .map(([input]) => new URL(String(input), 'http://localhost'))
    .filter((url) => url.pathname === '/api/v1/admin/thresholds');
}

describe('AdminThresholdsPage', () => {
  it('shows RULE COVERAGE: NONE and never implies coverage exists', async () => {
    const fetchMock = stubFetch();

    renderWithProviders(<AdminThresholdsPage />, { auth: adminAuth() });

    expect(await screen.findByText('RULE COVERAGE: NONE')).toBeVisible();
    expect(screen.getByText('No effective threshold in force')).toBeVisible();
    expect(screen.queryByText('RULE COVERAGE: OK')).not.toBeInTheDocument();
    expect(screen.queryByText(/every required rule resolved/i)).not.toBeInTheDocument();

    const [first] = thresholdCalls(fetchMock);
    expect(first?.searchParams.get('region_id')).toBe('region-1');
    expect(first?.searchParams.get('mode')).toBe('LIVE');
    expect(first?.searchParams.get('include_history')).toBe('false');
  });

  it('describes OK coverage permissively without claiming every rule exists', async () => {
    stubFetch({
      thresholds: () =>
        jsonResponse({
          ...THRESHOLDS_NONE,
          coverage: 'OK',
          effective: [THRESHOLD],
        }),
    });

    renderWithProviders(<AdminThresholdsPage />, { auth: adminAuth() });

    expect(await screen.findByText('RULE COVERAGE: OK')).toBeVisible();
    expect(screen.getByText(/at least one enabled threshold/i)).toBeVisible();
    expect(
      screen.getByText(/does not prove that every expected rule is configured/i),
    ).toBeVisible();
    expect(screen.queryByText(/every required rule/i)).not.toBeInTheDocument();
  });

  it('clears the LIVE table before the REPLAY namespace data arrives', async () => {
    const pendingRegions: Array<{ resolve: (response: Response) => void }> = [];
    const pendingThresholds: Array<{
      url: URL;
      resolve: (response: Response) => void;
    }> = [];

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = new URL(String(input), 'http://localhost');
        if (url.pathname === '/api/v1/regions') {
          if (url.searchParams.get('mode') === 'REPLAY') {
            return new Promise<Response>((resolve) => {
              pendingRegions.push({ resolve });
            });
          }
          return Promise.resolve(jsonResponse(REGIONS));
        }
        if (url.pathname === '/api/v1/admin/thresholds') {
          if (url.searchParams.get('mode') === 'REPLAY') {
            return new Promise<Response>((resolve) => {
              pendingThresholds.push({ url, resolve });
            });
          }
          return Promise.resolve(
            jsonResponse({
              ...THRESHOLDS_NONE,
              coverage: 'OK',
              effective: [THRESHOLD],
            }),
          );
        }
        if (url.pathname === '/api/v1/admin/priority-weights') {
          return Promise.resolve(jsonResponse(WEIGHTS));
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
    renderWithProviders(<AdminThresholdsPage />, { auth: adminAuth() });
    expect(await screen.findByText('WIND_SPEED_HIGH')).toBeVisible();

    await user.selectOptions(screen.getByLabelText(/^Mode$/), 'REPLAY');

    // No cross-mode data: the LIVE table clears synchronously and no REPLAY
    // threshold read uses the previous namespace's region id before its own
    // region list arrives.
    expect(screen.queryByText('WIND_SPEED_HIGH')).not.toBeInTheDocument();
    expect(pendingThresholds).toHaveLength(0);

    await waitFor(() => expect(pendingRegions).toHaveLength(1));
    pendingRegions[0]?.resolve(jsonResponse(REGIONS));

    await waitFor(() => expect(pendingThresholds).toHaveLength(1));
    expect(pendingThresholds[0]?.url.searchParams.get('region_id')).toBe(
      'region-1',
    );
    expect(screen.queryByText('WIND_SPEED_HIGH')).not.toBeInTheDocument();

    pendingThresholds[0]?.resolve(
      jsonResponse({
        ...THRESHOLDS_NONE,
        mode: 'REPLAY',
        coverage: 'OK',
        effective: [
          {
            ...THRESHOLD,
            id: 'threshold-replay',
            mode: 'REPLAY',
            rule_id: 'REPLAY_ONLY_RULE',
          },
        ],
      }),
    );

    expect(await screen.findByText('REPLAY_ONLY_RULE')).toBeVisible();
    expect(screen.queryByText('WIND_SPEED_HIGH')).not.toBeInTheDocument();
  });

  it('hides history until the toggle is on, then requests and renders it', async () => {
    const fetchMock = stubFetch({
      thresholds: (url) =>
        jsonResponse({
          ...THRESHOLDS_NONE,
          coverage: 'OK',
          effective: [THRESHOLD],
          history:
            url.searchParams.get('include_history') === 'true'
              ? [THRESHOLD]
              : null,
        }),
    });

    const user = userEvent.setup();
    renderWithProviders(<AdminThresholdsPage />, { auth: adminAuth() });

    expect(await screen.findByText('WIND_SPEED_HIGH')).toBeVisible();
    expect(screen.queryByText('Version history')).not.toBeInTheDocument();

    await user.click(screen.getByLabelText('Include version history'));

    expect(await screen.findByText('Version history')).toBeVisible();
    expect(screen.getAllByText('WIND_SPEED_HIGH')).toHaveLength(2);

    const calls = thresholdCalls(fetchMock);
    expect(calls.some((url) => url.searchParams.get('include_history') === 'true')).toBe(
      true,
    );
  });

  it('renders the active version, version list and default weights read-only', async () => {
    stubFetch();

    renderWithProviders(<AdminThresholdsPage />, { auth: adminAuth() });

    expect(await screen.findByText('Published versions')).toBeVisible();

    const active = screen.getByRole('region', {
      name: 'Active priority weights',
    });
    expect(within(active).getByText('v1')).toBeVisible();
    expect(within(active).getByText('ACTIVE')).toBeVisible();

    const defaults = screen.getByRole('region', {
      name: 'Default priority weights',
    });
    expect(within(defaults).getByText('0.4')).toBeVisible();
    expect(within(defaults).getByText('0.1')).toBeVisible();
  });

  it('exposes no edit controls and sends only GET requests', async () => {
    const fetchMock = stubFetch();

    renderWithProviders(<AdminThresholdsPage />, { auth: adminAuth() });

    await screen.findByText('RULE COVERAGE: NONE');
    await screen.findByText('Published versions');

    expect(
      screen.queryByRole('button', { name: /publish|save|edit|update|delete/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /apply|create/i }),
    ).not.toBeInTheDocument();

    for (const [, init] of fetchMock.mock.calls) {
      expect(init?.method ?? 'GET').toBe('GET');
    }
  });

  it('renders a permission state when priority weights are not readable', async () => {
    stubFetch({
      weights: () =>
        jsonResponse(
          { code: 'FORBIDDEN', message: 'Administrators only', request_id: 'req-w' },
          403,
        ),
    });

    renderWithProviders(<AdminThresholdsPage />, { auth: adminAuth() });

    expect(await screen.findByText('Priority weights are restricted')).toBeVisible();
    expect(screen.queryByText(/Error:/)).not.toBeInTheDocument();
  });
});
