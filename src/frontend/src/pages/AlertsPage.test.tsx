import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import type {
  InternalAlert,
  RegionAlertsResponse,
  RegionWarningsResponse,
  User,
} from '@/lib/api';
import { SEEDED_REGIONS } from '@/lib/regions';
import { AuthContext } from '@/state/auth';
import { ActiveRegionContext } from '@/state/region';
import {
  LocationProbe,
  currentLocation,
  demoUser,
  makeAuthValue,
} from '@/test/render';
import { AlertsPage } from '@/pages/AlertsPage';
import { QuickOpenDialog } from '@/alerts/QuickOpenDialog';
import type { QuickOpenEvent } from '@/alerts/quickOpen';

const REGION = SEEDED_REGIONS[0]!;
const REGION_ID = '11111111-1111-1111-1111-111111111111';
const POINT_ID = '22222222-2222-2222-2222-222222222222';
const WARNING_ID = '33333333-3333-3333-3333-333333333333';

const REGION_ROWS = [
  {
    id: REGION_ID,
    code: REGION.code,
    name: REGION.name,
    parent_id: null,
    level: 'REGION',
    timezone: 'America/Manaus',
    active: true,
    mode: 'LIVE',
    geometry: null,
    centroid: { lon: -65, lat: -5 },
    bbox: [-70, -10, -60, 0],
    geometry_note: 'Operational approximation only.',
  },
];

function respond(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function internalAlert(
  overrides: Partial<InternalAlert & {
    hazard_class: string;
    impact_tier: string;
  }> = {},
): InternalAlert & { hazard_class: string; impact_tier: string } {
  return {
    id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
    alert_type: 'WIND_GUST',
    severity: 'Severe',
    urgency: 'Immediate',
    certainty: 'Likely',
    status: 'ACTIVE',
    headline: 'Gust threshold exceeded at Manaus yard',
    description: 'Forecast gusts exceed the configured threshold.',
    point_id: POINT_ID,
    point_name: 'Manaus yard',
    rule_id: 'rule-gust-01',
    threshold_id: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
    threshold_version: 3,
    hazard_class: 'WIND',
    impact_tier: 'IMPACTFUL',
    rule_facts: { wind_gust_kmh: 92 },
    valid_from: '2026-12-06T08:00:00Z',
    valid_to: null,
    fetched_at: '2026-12-06T07:00:00Z',
    provider: 'open-meteo',
    source_record_id: 'rec-1',
    ingestion_run_id: 'cccccccc-cccc-cccc-cccc-cccccccccccc',
    ...overrides,
  };
}

function alertsResponse(
  overrides: Partial<RegionAlertsResponse> = {},
): RegionAlertsResponse {
  return {
    region_id: REGION_ID,
    region_code: REGION.code,
    mode: 'LIVE',
    generated_at: '2026-12-06T09:30:00Z',
    count: 1,
    items: [internalAlert()],
    ...overrides,
  };
}

function warning(
  overrides: Partial<
    RegionWarningsResponse['warnings'][number] & {
      hazard_class: string;
      impact_tier: string;
    }
  > = {},
): RegionWarningsResponse['warnings'][number] & {
  hazard_class: string;
  impact_tier: string;
} {
  return {
    id: WARNING_ID,
    source: 'INMET',
    source_record_id: 'INMET-1',
    alert_kind: 'OFFICIAL' as const,
    category: 'MET',
    alert_type: 'Flood',
    severity: 'Severe',
    urgency: 'Immediate',
    certainty: 'Likely',
    headline: 'Flood warning for the Amazon basin',
    description: 'Rivers are rising.',
    area_geojson: null,
    valid_from: '2026-12-06T00:00:00Z',
    valid_to: null,
    fetched_at: '2026-12-06T09:00:00Z',
    status: 'ACTIVE',
    mode: 'LIVE',
    latest_version: 2,
    partial: true,
    stale: true,
    expiry_unknown: true,
    state: 'ACTIVE',
    attribution: 'INMET',
    hazard_class: 'FLOOD',
    impact_tier: 'IMPACTFUL',
    ...overrides,
  };
}

function warningsResponse(
  overrides: Partial<RegionWarningsResponse> = {},
): RegionWarningsResponse {
  return {
    region_id: REGION_ID,
    region_code: REGION.code,
    mode: 'LIVE',
    generated_at: '2026-12-06T09:00:00Z',
    coverage_state: 'OK',
    coverage_banner: 'National coverage OK for INMET.',
    coverage: [
      {
        provider: 'INMET',
        status: 'OK',
        national: true,
        reason: null,
        attribution: 'INMET',
        last_attempt_at: '2026-12-06T09:00:00Z',
        last_success_at: '2026-12-06T09:00:00Z',
        last_run_status: 'SUCCESS',
        age_minutes: 10,
        records_in: 1,
        open_warnings: 1,
        banner: 'INMET coverage OK.',
      },
      {
        provider: 'GDACS',
        status: 'UNKNOWN',
        national: false,
        reason: 'Overlay not configured',
        attribution: 'GDACS',
        last_attempt_at: null,
        last_success_at: null,
        last_run_status: null,
        age_minutes: null,
        records_in: 0,
        open_warnings: 0,
        banner: 'GDACS overlay state UNKNOWN.',
      },
    ],
    gaps: [
      {
        country: 'Brazil',
        provider: 'INMET',
        status: 'STALE',
        reason: 'No update for 12 hours',
        banner: 'INMET coverage is stale; this is not an all-clear.',
      },
    ],
    stale_after_minutes: 360,
    warnings: [warning()],
    ...overrides,
  };
}

function overlayEvent(
  overrides: Partial<RegionWarningsResponse['warnings'][number]> = {},
) {
  return warning({
    id: '44444444-4444-4444-4444-444444444444',
    source: 'GDACS',
    source_record_id: 'EQ-900003',
    category: 'DISASTER_OVERLAY',
    alert_type: 'Earthquake',
    headline: 'Earthquake outside every operational region',
    severity: 'Orange',
    area_geojson: { type: 'Point', coordinates: [-66.243, 7.036] },
    geometry_type: 'Point',
    region_id: null,
    partial: false,
    stale: false,
    expiry_unknown: false,
    ...overrides,
  });
}

function overlayPopulation(
  overrides: Partial<NonNullable<RegionWarningsResponse['overlay']>> = {},
): NonNullable<RegionWarningsResponse['overlay']> {
  return {
    provider: 'gdacs',
    total: 4,
    assigned_this_region: 0,
    unassigned_placed: 2,
    unassigned_unplaced: 2,
    events: [overlayEvent()],
    events_truncated: false,
    note: 'Global disaster overlay: 2 unassigned event(s) are outside this region; absence of data is not an all-clear.',
    ...overrides,
  };
}

interface ManualCasePost {
  url: string;
  body: unknown;
}

interface Handlers {
  alerts?: () => Response;
  warnings?: () => Response;
  manualCase?: (post: ManualCasePost) => Response;
}

function mockApi(handlers: Handlers = {}) {
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === 'POST' && url.endsWith('/cases')) {
        const body = JSON.parse(String(init.body ?? '{}')) as unknown;
        return (
          handlers.manualCase?.({ url, body }) ??
          respond({ id: 'created-case-id' }, 201)
        );
      }
      if (url.includes('/regions?')) return respond(REGION_ROWS);
      if (url.includes(`/regions/${REGION_ID}/alerts`)) {
        return handlers.alerts?.() ?? respond(alertsResponse());
      }
      if (url.includes(`/regions/${REGION_ID}/warnings`)) {
        return handlers.warnings?.() ?? respond(warningsResponse());
      }
      return respond({ code: 'NOT_FOUND', message: 'not found' }, 404);
    },
  );
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function renderPage(
  roles: string[] = ['specialist'],
  route = `/r/${REGION.code}/alerts`,
): ReturnType<typeof render> {
  const auth = makeAuthValue({
    user: { ...demoUser, roles } as User,
  });
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <AuthContext.Provider value={auth}>
        <MemoryRouter
          initialEntries={[route]}
          future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
        >
          <ActiveRegionContext.Provider
            value={{ region: REGION, regions: [...SEEDED_REGIONS] }}
          >
            {children}
            <LocationProbe />
          </ActiveRegionContext.Provider>
        </MemoryRouter>
      </AuthContext.Provider>
    );
  }
  return render(<AlertsPage />, { wrapper: Wrapper });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('AlertsPage', () => {
  it('requests ACTIVE + UPDATED internal alerts and renders real row provenance', async () => {
    const fetchMock = mockApi();

    renderPage();

    const alertsTable = await screen.findByRole('table', {
      name: new RegExp(`Internal rule alerts for ${REGION.name}`, 'i'),
    });
    const row = within(alertsTable)
      .getAllByRole('row')
      .find((candidate) => candidate.getAttribute('data-alert-id'));
    expect(row).toBeDefined();

    // Raw provider severity label, not a guessed classification.
    expect(within(row!).getByText('Severe')).toBeVisible();
    expect(within(row!).getByText('Manaus yard')).toBeVisible();
    expect(within(row!).getByText('open-meteo')).toBeVisible();
    expect(within(row!).getByText('rule-gust-01 · v3')).toBeVisible();
    expect(within(row!).getByText('2026-12-06 07:00 UTC')).toBeVisible();
    // valid_to null is UNKNOWN, never a guessed expiry.
    expect(row!.querySelector('[data-column="end"]')).toHaveTextContent(
      'UNKNOWN',
    );

    expect(screen.getByText(/Generated 2026-12-06 09:30 UTC/)).toBeVisible();

    const urls = fetchMock.mock.calls.map(([input]) => String(input));
    expect(
      urls.some((url) =>
        url.includes(
          `/regions/${REGION_ID}/alerts?status=ACTIVE&status=UPDATED&mode=LIVE`,
        ),
      ),
    ).toBe(true);
    await waitFor(() => {
      expect(currentLocation()).toContain('status=ACTIVE');
      expect(currentLocation()).toContain('status=UPDATED');
    });
  });

  it('updates the status filter in the URL and refetches by keyboard', async () => {
    const fetchMock = mockApi();
    const user = userEvent.setup();

    renderPage();

    await screen.findByRole('table', {
      name: new RegExp(`Internal rule alerts for ${REGION.name}`, 'i'),
    });

    const cancelled = screen.getByRole('checkbox', { name: 'CANCELLED' });
    cancelled.focus();
    expect(cancelled).toHaveFocus();
    await user.keyboard(' ');

    await waitFor(() => {
      expect(currentLocation()).toContain('status=CANCELLED');
    });
    await waitFor(() => {
      const urls = fetchMock.mock.calls.map(([input]) => String(input));
      expect(
        urls.some((url) =>
          url.includes(
            `/regions/${REGION_ID}/alerts?status=ACTIVE&status=UPDATED&status=CANCELLED&mode=LIVE`,
          ),
        ),
      ).toBe(true);
    });
    expect(cancelled).toBeChecked();

    // The last selected status cannot be removed, so the query never silently
    // becomes "all statuses".
    await user.click(screen.getByRole('checkbox', { name: 'ACTIVE' }));
    await user.click(screen.getByRole('checkbox', { name: 'UPDATED' }));
    await user.click(cancelled);
    expect(cancelled).toBeChecked();
  });

  it('distinguishes an empty internal list from a failed fetch', async () => {
    mockApi({
      alerts: () => respond(alertsResponse({ count: 0, items: [] })),
    });
    const view = renderPage();

    expect(
      await screen.findByText(
        new RegExp(`No active internal alerts for ${REGION.name}`, 'i'),
      ),
    ).toBeVisible();
    expect(
      screen.getByText(/absence of alerts is not evidence of safe conditions/i),
    ).toBeVisible();
    expect(screen.queryByText(/Internal alerts UNKNOWN/i)).not.toBeInTheDocument();

    view.unmount();
    vi.unstubAllGlobals();

    mockApi({
      alerts: () =>
        respond({ code: 'UNAVAILABLE', message: 'Alert feed unavailable' }, 503),
    });
    renderPage();

    expect(await screen.findByText(/Internal alerts UNKNOWN/i)).toBeVisible();
    expect(
      screen.getByText(/This is UNKNOWN, not zero alerts/i),
    ).toBeVisible();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeVisible();
    expect(
      screen.queryByText(
        new RegExp(`No active internal alerts for ${REGION.name}`, 'i'),
      ),
    ).not.toBeInTheDocument();
  });

  it('renders official coverage, gaps and warning flags distinctly', async () => {
    mockApi();
    const user = userEvent.setup();
    renderPage();

    const panel = await screen.findByRole('region', {
      name: 'Official warnings',
    });

    expect(
      within(panel).getByText('National coverage OK for INMET.'),
    ).toBeVisible();
    expect(within(panel).getByText('Coverage FRESH')).toBeVisible();
    expect(within(panel).getByText('Coverage gaps')).toBeVisible();
    expect(within(panel).getByText(/Brazil/)).toBeVisible();
    expect(within(panel).getByText(/No update for 12 hours/)).toBeVisible();

    await within(panel).findByText('Flood warning for the Amazon basin');
    expect(within(panel).getAllByText('EXPIRY UNKNOWN').length).toBeGreaterThan(0);
    expect(within(panel).getByText('STALE')).toBeVisible();
    expect(within(panel).getByText('PARTIAL')).toBeVisible();
    expect(within(panel).getByText('v2')).toBeVisible();

    // Official warnings remain visually and semantically distinct.
    expect(
      within(panel).getAllByText(/Official warning/).length,
    ).toBeGreaterThan(0);
    await user.click(
      within(panel).getByRole('button', { name: 'About Official warnings' }),
    );
    expect(
      within(panel).getByText(
        /never converted into internal alerts without a separate, audited correlation step/i,
      ),
    ).toBeVisible();
  });

  it('never claims FRESH when either feed is UNKNOWN', async () => {
    mockApi({
      warnings: () =>
        respond(
          warningsResponse({
            coverage_state: 'UNKNOWN',
            coverage_banner: 'No provider has reported coverage.',
            coverage: [],
            gaps: [],
            warnings: [],
          }),
        ),
    });

    renderPage();

    await screen.findByText('No provider has reported coverage.');

    // The page's own coverage badge states UNKNOWN, and the single header
    // health label (no shell strip in this render) is UNKNOWN too — never
    // Actual.
    expect(screen.getByText('Coverage UNKNOWN')).toBeVisible();
    expect(screen.getByTitle(/Integration health: UNKNOWN/)).toBeVisible();
    expect(screen.queryByTitle('Integration health: Actual')).not.toBeInTheDocument();
  });

  it('never claims FRESH even when both feeds load', async () => {
    mockApi();
    renderPage();

    await screen.findByRole('table', {
      name: new RegExp(`Internal rule alerts for ${REGION.name}`, 'i'),
    });

    // Official warnings state their own coverage only…
    expect(screen.getByText('Coverage FRESH')).toBeVisible();
    expect(screen.getByText('National coverage OK for INMET.')).toBeVisible();
    // …while the internal-alert feed publishes no freshness field.
    expect(screen.getByText('Internal feed')).toBeVisible();
    // D-82: the page's single health label (header, because no shell strip
    // renders here) combines both feeds and is PARTIAL, never Actual.
    expect(screen.getByTitle('Integration health: PARTIAL')).toBeVisible();
    expect(screen.queryByTitle('Integration health: Actual')).not.toBeInTheDocument();
  });

  it('exposes table semantics and labelled filters for keyboard use', async () => {
    mockApi();
    renderPage();

    const table = await screen.findByRole('table', {
      name: new RegExp(`Internal rule alerts for ${REGION.name}`, 'i'),
    });
    for (const header of within(table).getAllByRole('columnheader')) {
      expect(header).toHaveAttribute('scope', 'col');
    }
    expect(screen.getByRole('group', { name: 'Status filter' })).toBeVisible();
  });

  it('shows the global overlay as context and never as this region’s coverage', async () => {
    mockApi({
      warnings: () =>
        respond(
          warningsResponse({ warnings: [], overlay: overlayPopulation() }),
        ),
    });
    renderPage();

    const panel = await screen.findByRole('region', {
      name: 'Official warnings',
    });
    const overlay = await within(panel).findByTestId('alerts-overlay-context');

    expect(within(overlay).getByText(/gdacs/)).toBeVisible();
    expect(within(overlay).getByText(/4 event\(s\) in this mode/)).toBeVisible();
    expect(within(overlay).getByText(/0 assigned to/)).toBeVisible();
    expect(within(overlay).getByText(/2 unassigned with a location/)).toBeVisible();
    expect(within(overlay).getByText(/2 unassigned with no location/)).toBeVisible();
    expect(
      within(overlay).getByText(/absence of data is not an all-clear/),
    ).toBeVisible();
    expect(
      within(overlay).getByText('Earthquake outside every operational region'),
    ).toBeVisible();
    expect(
      within(overlay).getByText(
        /never counted in this region.*national coverage/i,
      ),
    ).toBeVisible();

    // The overlay event is not a regional warning row: the national warning
    // table has no row for it, and the coverage table is unchanged.
    expect(panel.querySelector('[data-warning-id="44444444-4444-4444-4444-444444444444"]')).toBeNull();
    expect(
      within(panel).getByRole('table', {
        name: 'Unassigned global overlay events',
      }),
    ).toBeVisible();
    expect(
      within(panel).getByText(/global disaster overlay holds 4 event\(s\)/i),
    ).toBeVisible();
    // The empty regional list does not render "No official warnings".
    expect(
      within(panel).getByText(
        'No regional warning rows — global overlay events exist',
      ),
    ).toBeVisible();
    expect(
      within(panel).queryByText('No official warnings in this response'),
    ).not.toBeInTheDocument();
  });

  it('labels an assigned disaster overlay as context, not an official warning', async () => {
    mockApi({
      warnings: () =>
        respond(
          warningsResponse({
            warnings: [
              warning({
                category: 'DISASTER_OVERLAY',
                source: 'GDACS',
                source_record_id: 'EQ-1',
                alert_type: 'Earthquake',
                headline: 'Assigned earthquake point event',
                area_geojson: { type: 'Point', coordinates: [-66.243, 7.036] },
                geometry_type: 'Point',
                region_id: REGION_ID,
                partial: false,
              }),
            ],
          }),
        ),
    });
    renderPage();

    const panel = await screen.findByRole('region', {
      name: 'Official warnings',
    });
    const row = await within(panel).findByText('Assigned earthquake point event');
    const tableRow = row.closest('tr');
    expect(tableRow).not.toBeNull();

    expect(
      within(tableRow as HTMLElement).getByText(
        /Earthquake · Disaster overlay \(assigned\) · context/,
      ),
    ).toBeVisible();
    expect(
      within(tableRow as HTMLElement).queryByText(/· Official warning/),
    ).not.toBeInTheDocument();
    // The point-location wording is unchanged.
    expect(
      within(tableRow as HTMLElement).getByText(/provider point location/),
    ).toBeVisible();
  });

  it('opens a manual case from a warning row and posts exactly the frozen payload', async () => {
    const posts: ManualCasePost[] = [];
    mockApi({
      warnings: () =>
        respond(
          warningsResponse({
            warnings: [warning({ region_id: REGION_ID, partial: true })],
          }),
        ),
      manualCase: (post) => {
        posts.push(post);
        return respond({ id: 'created-case-id' }, 201);
      },
    });
    const user = userEvent.setup();
    renderPage();

    const panel = await screen.findByRole('region', {
      name: 'Official warnings',
    });
    await user.click(
      within(panel).getByRole('button', {
        name: 'Open case from Flood warning for the Amazon basin',
      }),
    );

    const dialog = await screen.findByRole('dialog', {
      name: 'Open a manual case from this event',
    });
    await user.click(
      within(dialog).getByRole('button', { name: /About Open a manual case/ }),
    );
    expect(
      within(dialog).getByText(
        /linked as official context only.*does not set priority, eligibility or compliance/i,
      ),
    ).toBeVisible();

    const reason = within(dialog).getByLabelText(/Reason/) as HTMLTextAreaElement;
    expect(reason.value).toBe('Flood: Flood warning for the Amazon basin');

    // The stored assignment is prefilled and read-only.
    const region = within(dialog).getByLabelText(/Region/) as HTMLInputElement;
    expect(region).toHaveValue(REGION.name);
    expect(region).toHaveAttribute('readonly');

    await user.click(within(dialog).getByRole('button', { name: 'Open case' }));

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]!.url).toContain('/api/v1/cases');
    expect(posts[0]!.body).toEqual({
      region_id: REGION_ID,
      alert_id: WARNING_ID,
      reason: 'Flood: Flood warning for the Amazon basin',
    });
    // Exactly the frozen payload: no relationship, priority or compliance field.
    expect(Object.keys(posts[0]!.body as Record<string, unknown>)).toEqual([
      'region_id',
      'alert_id',
      'reason',
    ]);

    await waitFor(() => {
      expect(currentLocation()).toContain('/cases/created-case-id');
    });
    expect(currentLocation()).toContain(`/r/${REGION.code}/cases/`);
  });

  it('requires an explicit region for an unassigned overlay and shows a 422 message verbatim', async () => {
    const serverMessage = 'Overlay alert is not visible in the requested region.';
    const posts: ManualCasePost[] = [];
    mockApi({
      warnings: () =>
        respond(
          warningsResponse({ warnings: [], overlay: overlayPopulation() }),
        ),
      manualCase: (post) => {
        posts.push(post);
        return respond(
          { code: 'ALERT_REGION_MISMATCH', message: serverMessage },
          422,
        );
      },
    });
    const user = userEvent.setup();
    renderPage();

    const panel = await screen.findByRole('region', {
      name: 'Official warnings',
    });
    await within(panel).findByTestId('alerts-overlay-context');
    await user.click(
      within(panel).getByRole('button', {
        name: 'Open case from Earthquake outside every operational region',
      }),
    );

    const dialog = await screen.findByRole('dialog');
    const regionSelect = within(dialog).getByLabelText(
      /Region/,
    ) as HTMLSelectElement;
    expect(regionSelect).toHaveValue('');
    expect(regionSelect).toBeRequired();
    // No default: the permitted regions load but the select stays empty.
    await waitFor(() => {
      expect(
        within(regionSelect).getByRole('option', {
          name: new RegExp(REGION.name),
        }),
      ).toBeInTheDocument();
    });
    expect(regionSelect).toHaveValue('');

    await user.click(within(dialog).getByRole('button', { name: 'Open case' }));

    expect(within(dialog).getByText('Select a region for this case.')).toBeVisible();
    expect(posts).toHaveLength(0);

    await user.selectOptions(regionSelect, REGION_ID);
    await user.click(within(dialog).getByRole('button', { name: 'Open case' }));

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]!.body).toEqual({
      region_id: REGION_ID,
      alert_id: '44444444-4444-4444-4444-444444444444',
      reason: 'Earthquake: Earthquake outside every operational region',
    });
    // Server message verbatim; no optimistic case and no retry loop.
    expect(within(dialog).getByRole('alert')).toHaveTextContent(serverMessage);
    expect(within(dialog).getByRole('button', { name: 'Open case' })).toBeEnabled();
    expect(posts).toHaveLength(1);
    expect(currentLocation()).not.toContain('/cases/');
  });

  it('blocks a short reason and a missing region locally, without a request', async () => {
    const posts: ManualCasePost[] = [];
    mockApi({
      manualCase: (post) => {
        posts.push(post);
        return respond({ id: 'created-case-id' }, 201);
      },
    });
    const user = userEvent.setup();
    renderPage();

    const panel = await screen.findByRole('region', {
      name: 'Official warnings',
    });
    await user.click(
      within(panel).getByRole('button', {
        name: 'Open case from Flood warning for the Amazon basin',
      }),
    );
    const dialog = await screen.findByRole('dialog');
    const reason = within(dialog).getByLabelText(/Reason/) as HTMLTextAreaElement;

    await user.clear(reason);
    await user.type(reason, 'short');
    await user.click(within(dialog).getByRole('button', { name: 'Open case' }));

    expect(
      within(dialog).getByText(
        /Enter a reason of at least 10 non-blank characters/,
      ),
    ).toBeVisible();
    // The fixture warning is unassigned, so the region is also required.
    expect(within(dialog).getByText('Select a region for this case.')).toBeVisible();
    expect(posts).toHaveLength(0);
  });

  it('shows a 403 refusal verbatim and leaves the dialog open', async () => {
    const posts: ManualCasePost[] = [];
    mockApi({
      warnings: () =>
        respond(
          warningsResponse({
            warnings: [warning({ region_id: REGION_ID })],
          }),
        ),
      manualCase: (post) => {
        posts.push(post);
        return respond(
          {
            code: 'FORBIDDEN',
            message: 'You cannot open a case in this region.',
          },
          403,
        );
      },
    });
    const user = userEvent.setup();
    renderPage();

    const panel = await screen.findByRole('region', {
      name: 'Official warnings',
    });
    await user.click(
      within(panel).getByRole('button', {
        name: 'Open case from Flood warning for the Amazon basin',
      }),
    );
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Open case' }));

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(within(dialog).getByRole('alert')).toHaveTextContent(
      'You cannot open a case in this region.',
    );
    expect(currentLocation()).not.toContain('/cases/');
  });

  it('hides the quick-open action from roles the API does not allow', async () => {
    mockApi();
    renderPage(['viewer']);

    const panel = await screen.findByRole('region', {
      name: 'Official warnings',
    });
    await within(panel).findByText('Flood warning for the Amazon basin');

    expect(
      within(panel).queryByRole('button', { name: /Open case from/ }),
    ).not.toBeInTheDocument();
  });

  it('disables the quick-open dialog in REPLAY with an explicit LIVE-only note', async () => {
    const event: QuickOpenEvent = {
      alertId: 'overlay-event-replay',
      alertType: 'Earthquake',
      headline: 'Replay overlay event',
      regionId: null,
      globalOverlay: true,
    };

    render(
      <MemoryRouter
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <QuickOpenDialog event={event} mode="REPLAY" onClose={() => undefined} />
      </MemoryRouter>,
    );

    const dialog = screen.getByRole('dialog', {
      name: 'Open a manual case from this event',
    });
    expect(
      within(dialog).getByText(/Manual cases are LIVE only/),
    ).toBeVisible();
    expect(
      within(dialog).queryByRole('button', { name: 'Open case' }),
    ).not.toBeInTheDocument();
    expect(within(dialog).queryByRole('textbox')).not.toBeInTheDocument();
    expect(within(dialog).queryByRole('combobox')).not.toBeInTheDocument();
  });

  it('provides Show on map links on internal alerts, official warnings, and placed global overlays', async () => {
    mockApi({
      warnings: () =>
        respond(
          warningsResponse({
            overlay: overlayPopulation(),
          }),
        ),
    });
    renderPage();

    const alertLink = await screen.findByRole('link', {
      name: 'Show Gust threshold exceeded at Manaus yard on map',
    });
    expect(alertLink).toHaveAttribute(
      'href',
      `/r/${REGION.code}/workspace?focus=alert-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa`,
    );

    const warningLink = screen.getByRole('link', {
      name: 'Show Flood warning for the Amazon basin on map',
    });
    expect(warningLink).toHaveAttribute(
      'href',
      `/r/${REGION.code}/workspace?focus=warning-${WARNING_ID}`,
    );

    const overlayLink = screen.getByRole('link', {
      name: 'Show Earthquake outside every operational region on map',
    });
    expect(overlayLink).toHaveAttribute(
      'href',
      `/r/${REGION.code}/workspace?focus=overlay-44444444-4444-4444-4444-444444444444`,
    );
  });

  it('opens inline alarm details for a ?alert=... deep-link and handles missing ids honestly', async () => {
    mockApi();
    renderPage(['viewer'], `/r/${REGION.code}/alerts?alert=aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa`);

    const detailPanel = await screen.findByRole('region', {
      name: 'Selected alarm details',
    });
    expect(
      within(detailPanel).getByText('Gust threshold exceeded at Manaus yard'),
    ).toBeVisible();
    expect(within(detailPanel).getByText('wind_gust_kmh')).toBeVisible();
    expect(within(detailPanel).getByText('92')).toBeVisible();
    expect(
      within(detailPanel).getByRole('link', { name: 'Follow on map' }),
    ).toHaveAttribute(
      'href',
      `/r/${REGION.code}/workspace?focus=alert-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa`,
    );
    expect(
      within(detailPanel).queryByRole('button', { name: 'Open case' }),
    ).not.toBeInTheDocument();

    await userEvent.click(
      within(detailPanel).getByRole('button', { name: 'Close alarm details' }),
    );
    expect(
      screen.queryByRole('region', { name: 'Selected alarm details' }),
    ).not.toBeInTheDocument();
  });

  it('shows a dismissible notice when ?alert=... is not in the loaded rows', async () => {
    mockApi();
    renderPage(['specialist'], `/r/${REGION.code}/alerts?alert=missing-alert-id`);

    expect(
      await screen.findByText(/is not in the active\/filtered rows/i),
    ).toBeVisible();
    expect(screen.getByText('missing-alert-id')).toBeVisible();
  });

  it('sorts leads EXTREME -> HIGH -> MEDIUM -> LOW -> UNKNOWN, renders group headers, and flags AREA UNKNOWN', async () => {
    mockApi({
      alerts: () =>
        respond(
          alertsResponse({
            count: 5,
            items: [
              internalAlert({
                id: 'a-low',
                severity: 'Minor',
                headline: 'Minor gust lead',
              }),
              internalAlert({
                id: 'a-unknown',
                severity: null,
                headline: 'Unclassified severity lead',
              }),
              internalAlert({
                id: 'a-extreme',
                severity: 'Extreme',
                headline: 'Extreme storm lead',
              }),
              internalAlert({
                id: 'a-medium',
                severity: 'Moderate',
                headline: 'Moderate rain lead',
              }),
              internalAlert({
                id: 'a-high',
                severity: 'Severe',
                headline: 'Severe wind lead',
              }),
            ],
          }),
        ),
      warnings: () =>
        respond(
          warningsResponse({
            warnings: [
              warning({
                id: 'w-low',
                severity: 'Minor',
                headline: 'Minor official watch',
                area_geojson: { type: 'Point', coordinates: [-60, -3] },
              }),
              warning({
                id: 'w-extreme',
                severity: 'Extreme',
                headline: 'Extreme official flood',
                area_geojson: null,
              }),
            ],
          }),
        ),
    });

    const user = userEvent.setup();
    renderPage();

    const alertsTable = await screen.findByRole('table', {
      name: new RegExp(`Internal rule alerts for ${REGION.name}`, 'i'),
    });
    const alertIds = Array.from(
      alertsTable.querySelectorAll('tr[data-alert-id]'),
    ).map((row) => row.getAttribute('data-alert-id'));
    expect(alertIds).toEqual([
      'a-extreme',
      'a-high',
      'a-medium',
      'a-low',
      'a-unknown',
    ]);

    const groupTiers = Array.from(
      alertsTable.querySelectorAll('tr[data-severity-group]'),
    ).map((row) => row.getAttribute('data-severity-group'));
    expect(groupTiers).toEqual(['EXTREME', 'HIGH', 'MEDIUM', 'LOW', 'UNKNOWN']);

    const warningsTable = screen.getByRole('table', {
      name: new RegExp(`Official warnings for ${REGION.name}`, 'i'),
    });
    const extremeWarningRow = warningsTable.querySelector(
      'tr[data-warning-id="w-extreme"]',
    );
    expect(extremeWarningRow).not.toBeNull();
    expect(
      within(extremeWarningRow as HTMLElement).getAllByText('AREA UNKNOWN').length,
    ).toBeGreaterThanOrEqual(2);

    // Filter by Extreme tier pill.
    const tierGroup = screen.getByRole('group', { name: 'Filter by severity tier' });
    await user.click(within(tierGroup).getByRole('button', { name: /Extreme/i }));
    expect(alertsTable.querySelectorAll('tr[data-alert-id]')).toHaveLength(1);
    expect(within(alertsTable).getByText('Extreme storm lead')).toBeVisible();
    expect(within(alertsTable).queryByText('Minor gust lead')).not.toBeInTheDocument();
  });
});
