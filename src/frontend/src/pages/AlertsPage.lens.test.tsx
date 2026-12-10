import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import { SEEDED_REGIONS } from '@/lib/regions';
import { AuthContext } from '@/state/auth';
import { ActiveRegionContext } from '@/state/region';
import { demoUser, makeAuthValue } from '@/test/render';
import { AlertsPage } from '@/pages/AlertsPage';

const REGION = SEEDED_REGIONS[0]!;
const REGION_ID = '11111111-1111-1111-1111-111111111111';
const POINT_ID = '22222222-2222-2222-2222-222222222222';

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

function internalAlert(
  id: string,
  headline: string,
  impactTier: string | undefined,
  hazard: string | undefined,
) {
  return {
    id,
    alert_type: 'WIND_GUST',
    severity: 'Severe',
    urgency: 'Immediate',
    certainty: 'Likely',
    status: 'ACTIVE',
    headline,
    description: 'Forecast gusts exceed the configured threshold.',
    point_id: POINT_ID,
    point_name: 'Manaus yard',
    rule_id: 'rule-gust-01',
    threshold_id: 'threshold-1',
    threshold_version: 3,
    hazard_class: hazard,
    impact_tier: impactTier,
    rule_facts: { wind_gust_kmh: 92 },
    valid_from: '2026-12-07T08:00:00Z',
    valid_to: null,
    fetched_at: '2026-12-07T07:00:00Z',
    provider: 'open-meteo',
    source_record_id: null,
    ingestion_run_id: 'run-1',
  };
}

function warning(
  id: string,
  headline: string,
  impactTier: string,
  category = 'MET',
) {
  return {
    id,
    source: category === 'DISASTER_OVERLAY' ? 'GDACS' : 'INMET',
    source_record_id: id,
    alert_kind: 'OFFICIAL',
    category,
    alert_type: category === 'DISASTER_OVERLAY' ? 'Earthquake' : 'Flood',
    severity: 'Severe',
    urgency: 'Immediate',
    certainty: 'Likely',
    headline,
    description: 'Provider-issued.',
    area_geojson: null,
    valid_from: '2026-12-07T00:00:00Z',
    valid_to: null,
    fetched_at: '2026-12-07T09:00:00Z',
    status: 'ACTIVE',
    mode: 'LIVE',
    latest_version: 1,
    partial: false,
    stale: false,
    expiry_unknown: true,
    state: 'ACTIVE',
    attribution: 'INMET',
    hazard_class: category === 'DISASTER_OVERLAY' ? 'OTHER' : 'FLOOD',
    impact_tier: impactTier,
  };
}

const ALERTS = [
  internalAlert('a-impact', 'Impactful gust', 'IMPACTFUL', 'WIND'),
  internalAlert('a-advisory', 'Advisory gust', 'ADVISORY', 'WIND'),
  internalAlert('a-unknown', 'Unclassified gust', undefined, undefined),
];
const WARNINGS = [
  warning('w-impact', 'Impactful flood', 'IMPACTFUL'),
  warning('w-advisory', 'Advisory flood', 'ADVISORY'),
  warning('w-context', 'Assigned overlay', 'ADVISORY', 'DISASTER_OVERLAY'),
];

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function alertDetailResponse() {
  return {
    generated_at: '2026-12-07T10:00:00Z',
    mode: 'LIVE',
    region: { id: REGION_ID, code: REGION.code, name: REGION.name },
    alert: {
      id: 'a-impact',
      alert_kind: 'INTERNAL',
      provider: 'open-meteo',
      source: 'open-meteo',
      source_record_id: null,
      category: null,
      alert_type: 'WIND_GUST',
      severity: 'Severe',
      urgency: 'Immediate',
      certainty: 'Likely',
      headline: 'Impactful gust',
      description: 'Forecast gusts exceed the configured threshold.',
      area_geojson: null,
      geometry_type: null,
      region_id: REGION_ID,
      valid_from: '2026-12-07T08:00:00Z',
      valid_to: '2026-12-07T20:00:00Z',
      fetched_at: '2026-12-07T07:00:00Z',
      status: 'ACTIVE',
      mode: 'LIVE',
      latest_version: 3,
      partial: false,
      stale: false,
      expiry_unknown: false,
      attribution: null,
      impact: {
        hazard_class: 'WIND',
        impact_tier: 'IMPACTFUL',
        classification_source: 'RULE_THRESHOLD',
        rule_id: 'rule-gust-01',
        threshold_id: 'threshold-1',
        threshold_version: 3,
        weather_evidence: {
          provider: 'open-meteo',
          source_record_id: null,
          fetched_at: '2026-12-07T07:00:00Z',
          valid_from: '2026-12-07T08:00:00Z',
          valid_to: '2026-12-07T09:00:00Z',
          point_id: POINT_ID,
          point_name: 'Manaus yard',
          values: {
            temperature_c: 30.4,
            wind_speed_kmh: 18,
            wind_gust_kmh: 92,
            precipitation_mm: 4.2,
            weather_code: 61,
          },
          ingestion_run_id: 'run-1',
        },
        candidate_species: [
          {
            species_id: 'sp-1',
            scientific_name: 'Swietenia macrophylla',
            common_name: 'Big-leaf mahogany',
            common_names: ['Big-leaf mahogany'],
            presence_status: 'NATIVE',
            susceptibility: 'HIGH',
            active_order_ids: ['demand-1'],
            region_id: REGION_ID,
          },
        ],
        matching_orders: [],
        linked_case: null,
        context_only: false,
        presence_known: true,
        excluded_unknown_presence: 0,
        excluded_unknown_susceptibility: 0,
        basis: ['THRESHOLD:v3'],
        note: 'Candidates are present in the region and in an ACTIVE order.',
      },
    },
  };
}

function mockApi(
  options: { alertsStatus?: number; warningsStatus?: number } = {},
) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes('/regions?')) return json(REGION_ROWS);
    if (url.includes(`/regions/${REGION_ID}/alerts/a-impact`)) {
      return json(alertDetailResponse());
    }
    if (url.includes(`/regions/${REGION_ID}/alerts?`)) {
      if (options.alertsStatus) {
        return json(
          { code: 'UNAVAILABLE', message: 'alert feed down' },
          options.alertsStatus,
        );
      }
      return json({
        region_id: REGION_ID,
        region_code: REGION.code,
        mode: 'LIVE',
        generated_at: '2026-12-07T10:00:00Z',
        count: ALERTS.length,
        items: ALERTS,
      });
    }
    if (url.includes(`/regions/${REGION_ID}/warnings?`)) {
      if (options.warningsStatus) {
        return json(
          { code: 'UNAVAILABLE', message: 'warning feed down' },
          options.warningsStatus,
        );
      }
      return json({
        region_id: REGION_ID,
        region_code: REGION.code,
        mode: 'LIVE',
        generated_at: '2026-12-07T10:00:00Z',
        coverage_state: 'OK',
        coverage_banner: 'Coverage OK.',
        coverage: [],
        gaps: [],
        stale_after_minutes: 360,
        warnings: WARNINGS,
        overlay: {
          provider: 'gdacs',
          total: 1,
          assigned_this_region: 1,
          unassigned_placed: 1,
          unassigned_unplaced: 0,
          events: [
            warning(
              'w-overlay-unassigned',
              'Unassigned overlay event',
              'ADVISORY',
              'DISASTER_OVERLAY',
            ),
          ],
          events_truncated: false,
          note: 'One unassigned overlay event.',
        },
      });
    }
    return json({ code: 'NOT_FOUND', message: 'not found' }, 404);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function renderPage(
  user = { ...demoUser, effective_permissions: ['CASE_OPEN'] },
  route = `/r/${REGION.code}/alerts`,
) {
  const auth = makeAuthValue({ user });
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
          </ActiveRegionContext.Provider>
        </MemoryRouter>
      </AuthContext.Provider>
    );
  }
  return render(<AlertsPage />, { wrapper: Wrapper });
}

function internalRowIds(): string[] {
  return Array.from(
    document.querySelectorAll('tr[data-alert-id]'),
  ).map((row) => row.getAttribute('data-alert-id') ?? '');
}

function warningRowIds(): string[] {
  return Array.from(
    document.querySelectorAll('tr[data-warning-id]'),
  ).map((row) => row.getAttribute('data-warning-id') ?? '');
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('AlertsPage impact lens', () => {
  it('renders no numeric hidden count while the feeds are loading', () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => new Promise<Response>(() => {})),
    );
    renderPage();

    const line = screen.getByTestId('alerts-hidden-counts');
    expect(line).toHaveTextContent(/loading/i);
    expect(line).not.toHaveTextContent(/0 advisory/);
  });

  it('says UNKNOWN, never 0, when a feed fails', async () => {
    mockApi({ alertsStatus: 503, warningsStatus: 503 });
    renderPage();

    await waitFor(() =>
      expect(screen.getByTestId('alerts-hidden-counts')).toHaveTextContent(
        'UNKNOWN',
      ),
    );
    expect(screen.getByTestId('alerts-hidden-counts')).not.toHaveTextContent(
      /0 advisory/,
    );
  });

  it('defaults to IMPACTFUL and shows the hidden advisory/context/unknown counts', async () => {
    mockApi();
    renderPage();

    await waitFor(() => expect(internalRowIds()).toEqual(['a-impact']));
    expect(warningRowIds()).toEqual(['w-impact']);
    expect(screen.getByTestId('alerts-hidden-counts')).toHaveTextContent(
      '2 advisory · 2 context · 1 unknown',
    );
    expect(screen.getAllByText(/not an all-clear/i).length).toBeGreaterThan(0);
  });

  it('reveals advisory, context and UNKNOWN rows in place with Show all', async () => {
    mockApi();
    const user = userEvent.setup();
    renderPage();

    await waitFor(() => expect(internalRowIds()).toEqual(['a-impact']));

    await user.click(screen.getByRole('button', { name: 'Show all' }));

    await waitFor(() => {
      expect(internalRowIds()).toEqual(['a-impact', 'a-advisory', 'a-unknown']);
      expect(warningRowIds()).toEqual(['w-impact', 'w-advisory', 'w-context']);
    });
    expect(
      screen.getByRole('button', { name: 'Show impactful only' }),
    ).toBeVisible();
  });

  it('never drops an UNKNOWN classification: it is counted and visible under Show all', async () => {
    mockApi();
    const user = userEvent.setup();
    renderPage();

    await waitFor(() =>
      expect(screen.getByTestId('alerts-hidden-counts')).toHaveTextContent(
        '1 unknown',
      ),
    );

    await user.click(screen.getByRole('button', { name: 'Show all' }));

    const alertsTable = await screen.findByRole('table', {
      name: new RegExp(`Internal rule alerts for ${REGION.name}`, 'i'),
    });
    const row = alertsTable.querySelector('tr[data-alert-id="a-unknown"]');
    expect(row).not.toBeNull();
    expect(
      within(row as HTMLElement).getAllByText('UNKNOWN').length,
    ).toBeGreaterThan(0);
    expect(
      within(row as HTMLElement).getByText('Unclassified gust'),
    ).toBeVisible();
  });

  it('renders hazard class and derived impact tier columns for both alert kinds', async () => {
    mockApi();
    renderPage();

    const alertsTable = await screen.findByRole('table', {
      name: new RegExp(`Internal rule alerts for ${REGION.name}`, 'i'),
    });
    expect(
      within(alertsTable).getByRole('columnheader', { name: 'Hazard class' }),
    ).toBeVisible();
    expect(
      within(alertsTable).getByRole('columnheader', { name: 'Impact tier' }),
    ).toBeVisible();
    expect(within(alertsTable).getByText('WIND')).toBeVisible();
    expect(within(alertsTable).getAllByText('IMPACTFUL').length).toBeGreaterThan(0);

    const warningsTable = screen.getByRole('table', {
      name: new RegExp(`Official warnings for ${REGION.name}`, 'i'),
    });
    expect(
      within(warningsTable).getByRole('columnheader', { name: 'Hazard class' }),
    ).toBeVisible();
    expect(within(warningsTable).getByText('FLOOD')).toBeVisible();
  });

  it('opens the alert popup from a selected Alerts row', async () => {
    mockApi();
    renderPage(undefined, `/r/${REGION.code}/alerts?alert=a-impact`);

    expect(
      await screen.findByRole('region', { name: 'Alert detail' }),
    ).toBeVisible();
    expect(await screen.findByText('Swietenia macrophylla')).toBeVisible();
    expect(screen.getByText(/Weather evidence/)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Create case' })).toBeEnabled();
  });
});
