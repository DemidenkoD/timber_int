import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import { SEEDED_REGIONS } from '@/lib/regions';
import { AuthContext } from '@/state/auth';
import { ActiveRegionContext } from '@/state/region';
import {
  LocationProbe,
  currentLocation,
  demoUser,
  makeAuthValue,
} from '@/test/render';
import { MapPage } from '@/map/MapPage';
import { MAP_CANVAS_HEIGHT } from '@/map/constants';

vi.mock('@/map/MapCanvas', () => ({
  MapCanvas: () => <div data-testid="map-canvas-stub" />,
}));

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
    geometry: {
      type: 'MultiPolygon',
      coordinates: [
        [
          [
            [-70, 0],
            [-60, 0],
            [-60, -10],
            [-70, -10],
            [-70, 0],
          ],
        ],
      ],
    },
    centroid: { lon: -65, lat: -5 },
    bbox: [-70, -10, -60, 0],
    geometry_note: 'Operational approximation only.',
  },
];

const POINT = {
  id: POINT_ID,
  region_id: REGION_ID,
  name: 'Manaus yard',
  lat: -3.1,
  lon: -60,
  timezone: 'America/Manaus',
  active: true,
  provider: 'open-meteo',
  last_fetched_at: '2026-12-07T09:00:00Z',
  valid_from: '2026-12-07T09:00:00Z',
  valid_to: '2026-12-10T09:00:00Z',
  freshness: 'FRESH',
  data_state: 'PRESENT',
};

function internalAlert(id: string, tier: string, headline: string) {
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
    hazard_class: 'WIND',
    impact_tier: tier,
    rule_facts: { wind_gust_kmh: 92 },
    valid_from: '2026-12-07T08:00:00Z',
    valid_to: null,
    fetched_at: '2026-12-07T07:00:00Z',
    provider: 'open-meteo',
    source_record_id: null,
    ingestion_run_id: 'run-1',
  };
}

function warning(id: string, tier: string, headline: string) {
  return {
    id,
    source: 'INMET',
    source_record_id: id,
    alert_kind: 'OFFICIAL',
    category: 'MET',
    alert_type: 'Flood',
    severity: 'Severe',
    urgency: 'Immediate',
    certainty: 'Likely',
    headline,
    description: 'Rivers are rising.',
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
    hazard_class: 'FLOOD',
    impact_tier: tier,
  };
}

function caseRecord(id: string, status: string, key: string, reference: string) {
  return {
    id,
    case_key: key,
    reference,
    status,
    region_id: REGION_ID,
    owner_id: demoUser.id,
    priority_score: 50,
    priority_components: null,
    confidence: 0,
    human_severity_override: null,
    human_severity_override_raw: null,
    severity_override_reason: null,
    severity_override_by: null,
    severity_override_at: null,
    acquired_volume_m3: null,
    effort_hours: null,
    closed_at: null,
    closure_reason: null,
    outcome: status === 'CLOSED' ? 'SUCCESS' : 'ONGOING',
    species_lines: [],
    awarded_contractor: null,
    point: null,
    version: 1,
    mode: 'LIVE',
  };
}

const ALERTS = [
  internalAlert('alert-imp', 'IMPACTFUL', 'Impactful gust alert'),
  internalAlert('alert-adv', 'ADVISORY', 'Advisory gust alert'),
];
const WARNINGS = [
  warning('warning-imp', 'IMPACTFUL', 'Impactful flood warning'),
  warning('warning-adv', 'ADVISORY', 'Advisory flood warning'),
];
const CASES = [
  caseRecord('case-open', 'OPEN', 'CASE-OPEN', 'AMZ-UNK-0007'),
  caseRecord('case-closed', 'CLOSED', 'CASE-CLOSED', 'AMZ-MAH-0008'),
];

function workspaceAlert(row: Record<string, unknown>, kind: 'INTERNAL' | 'OFFICIAL') {
  return {
    id: row.id,
    alert_kind: kind,
    hazard_class: row.hazard_class,
    impact_tier: row.impact_tier,
    classification_source: kind === 'INTERNAL' ? 'RULE_THRESHOLD' : 'EVENT_TYPE_MAP',
    provider: kind === 'INTERNAL' ? 'open-meteo' : 'INMET',
    alert_type: row.alert_type,
    headline: row.headline,
    severity: row.severity,
    status: row.status,
    valid_from: row.valid_from,
    valid_to: row.valid_to,
    geometry_type: kind === 'OFFICIAL' ? null : 'Point',
    region_id: REGION_ID,
    linked_case_id: null,
  };
}

function alertDetailResponse() {
  return {
    generated_at: '2026-12-07T10:00:00Z',
    mode: 'LIVE',
    region: { id: REGION_ID, code: REGION.code, name: REGION.name },
    alert: {
      id: 'alert-imp',
      alert_kind: 'INTERNAL',
      provider: 'open-meteo',
      source: 'open-meteo',
      source_record_id: null,
      category: null,
      alert_type: 'WIND_GUST',
      severity: 'Severe',
      urgency: 'Immediate',
      certainty: 'Likely',
      headline: 'Impactful gust alert',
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
            active_order_ids: [],
            region_id: REGION_ID,
          },
        ],
        linked_case: null,
        context_only: false,
        presence_known: true,
        excluded_unknown_presence: 0,
        excluded_unknown_susceptibility: 0,
        basis: ['THRESHOLD:v3'],
        note: 'Candidates are present in the region and in the global stockpile plan.',
      },
    },
  };
}

function workspaceResponse(url: string) {  const params = new URL(url, 'http://localhost').searchParams;
  const tier = params.get('tier') ?? 'IMPACTFUL';
  const window = params.get('window') ?? 'now';
  const internal =
    tier === 'ALL' ? ALERTS : ALERTS.filter((row) => row.impact_tier === 'IMPACTFUL');
  const official =
    tier === 'ALL' ? WARNINGS : WARNINGS.filter((row) => row.impact_tier === 'IMPACTFUL');
  return {
    generated_at: '2026-12-07T10:00:00Z',
    mode: 'LIVE',
    region: { id: REGION_ID, code: REGION.code, name: REGION.name },
    window,
    as_of: '2026-12-07T10:00:00Z',
    impactful_alerts: [
      ...internal.map((row) => workspaceAlert(row, 'INTERNAL')),
      ...official.map((row) => workspaceAlert(row, 'OFFICIAL')),
    ],
    open_cases: [
      {
        id: 'case-open',
        case_key: 'CASE-OPEN',
        reference: 'AMZ-UNK-0007',
        title: 'Open case',
        status: 'OPEN',
        outcome: 'ONGOING',
        priority_score: 50,
        owner_id: demoUser.id,
        acquired_volume_m3: null,
        region_id: REGION_ID,
        point: null,
      },
    ],
    // Deliberately not derived from open_cases[0].status ('OPEN'): the count
    // must be the server's number, so a mismatch here would prove any client
    // derivation (D-85). Same intent as the alert discrepancy below.
    awaiting_approval: 1,
    hidden: { advisory_count: 1, context_count: 1, unknown_count: 1 },
    windows:
      window === 'next_24h'
        ? { active_now: 5, next_24h: 6, next_72h: 7, all: 8 }
        : { active_now: 1, next_24h: 2, next_72h: 3, all: 4 },
    freshness: { generated_at: '2026-12-07T10:00:00Z', providers: [] },
    orders: [],
  };
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function mockApi(options: { workspaceFailure?: boolean } = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes('/regions?')) return json(REGION_ROWS);
    if (url.includes(`/regions/${REGION_ID}/workspace?`)) {
      if (options.workspaceFailure) {
        return json(
          { code: 'UNAVAILABLE', message: 'workspace down' },
          500,
        );
      }
      return json(workspaceResponse(url));
    }
    if (url.includes(`/regions/${REGION_ID}/points`)) return json([POINT]);
    if (url.includes(`/regions/${REGION_ID}/alerts/alert-imp`)) {
      return json(alertDetailResponse());
    }
    if (url.includes(`/regions/${REGION_ID}/alerts?`)) {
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
      });
    }
    if (url.includes(`/regions/${REGION_ID}/cases?`)) {
      return json({
        region: { id: REGION_ID, code: REGION.code, name: REGION.name },
        count: CASES.length,
        items: CASES,
      });
    }
    if (url.includes(`/regions/${REGION_ID}/contractors?`)) {
      return json({
        region: { id: REGION_ID, code: REGION.code, name: REGION.name },
        count: 0,
        items: [],
      });
    }
    if (url.includes('/weather/forecast')) {
      return json({
        region_id: REGION_ID,
        mode: 'LIVE',
        at: 'now',
        target_time: '2026-12-07T10:00:00Z',
        latest_fetched_at: null,
        data_state: 'NO_DATA',
        freshness: 'UNKNOWN',
        points: [],
      });
    }
    if (url.includes('/map-tiles/owm')) {
      return json({ code: 'NOT_FOUND', message: 'not found' }, 404);
    }
    return json({ code: 'NOT_FOUND', message: 'not found' }, 404);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function renderPage({
  route = `/r/${REGION.code}/map`,
  user = demoUser,
}: {
  route?: string;
  user?: typeof demoUser;
} = {}) {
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
            <LocationProbe />
          </ActiveRegionContext.Provider>
        </MemoryRouter>
      </AuthContext.Provider>
    );
  }
  return render(<MapPage />, { wrapper: Wrapper });
}

function featureIds(): string[] {
  return Array.from(document.querySelectorAll('[data-feature-id]'))
    .map((element) => element.getAttribute('data-feature-id') ?? '')
    .sort();
}

function calledUrls(fetchMock: ReturnType<typeof mockApi>): string[] {
  return fetchMock.mock.calls.map(([input]) => String(input));
}

beforeEach(() => {
  vi.stubGlobal('WebGL2RenderingContext', class {});
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('MapPage workspace lens', () => {
  it('defaults to warning zones, alert zones and case points, and offers no removed layers', async () => {
    mockApi();
    renderPage();

    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    await waitFor(() => {
      expect(featureIds()).toEqual([
        'alert-alert-imp',
        'case-case-open',
        'warning-warning-imp',
      ]);
    });

    for (const removed of [
      'Region geometry',
      'Monitoring points',
      'Species presence',
      'Contractor coverage',
    ]) {
      expect(
        screen.queryByRole('button', { name: new RegExp(removed) }),
      ).not.toBeInTheDocument();
    }
    expect(
      screen.getByRole('button', { name: /Internal alerts/ }),
    ).toHaveAttribute('aria-pressed', 'true');
    expect(
      screen.getByRole('button', { name: /Official warnings/ }),
    ).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: /^Cases/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
  });

  it('keeps layer toggles session-only and reset returns to the default drawing set', async () => {
    const fetchMock = mockApi();
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('button', { name: 'List' }));
    await waitFor(() => expect(featureIds()).toHaveLength(3));
    const callsBefore = fetchMock.mock.calls.length;

    await user.click(screen.getByRole('button', { name: /Official warnings/ }));
    await waitFor(() =>
      expect(featureIds()).not.toContain('warning-warning-imp'),
    );
    expect(fetchMock.mock.calls.length).toBe(callsBefore);

    await user.click(screen.getByRole('button', { name: 'Reset layers' }));
    await waitFor(() =>
      expect(
        screen.getByRole('button', { name: /Official warnings/ }),
      ).toHaveAttribute('aria-pressed', 'true'),
    );
    await waitFor(() => expect(featureIds()).toHaveLength(3));
    expect(fetchMock.mock.calls.length).toBe(callsBefore);
  });

  it('puts the full-width map and legend first, then the stacked alert and case lists', async () => {
    mockApi();
    renderPage();

    const mapPanel = document.querySelector('#map-canvas-panel');
    const legend = screen.getByTestId('workspace-legend');
    const acquisition = screen.getByRole('region', {
      name: 'Acquisition window and impact lens',
    });
    const board = screen.getByTestId('workspace-board');
    const alertsSection = screen.getByTestId('workspace-alerts-section');
    const casesSection = screen.getByTestId('workspace-cases-section');

    await within(alertsSection).findByRole('button', {
      name: /Impactful gust alert/,
    });

    expect(mapPanel).not.toBeNull();
    expect(legend).toBeVisible();
    // D-78 page order: map → legend strip → acquisition bar → alerts → cases.
    const before = (first: Element, second: Element) =>
      Boolean(
        first.compareDocumentPosition(second) &
          Node.DOCUMENT_POSITION_FOLLOWING,
      );
    expect(before(mapPanel!, legend)).toBe(true);
    expect(before(legend, acquisition)).toBe(true);
    expect(before(acquisition, alertsSection)).toBe(true);
    expect(before(alertsSection, casesSection)).toBe(true);
    expect(before(mapPanel!, board)).toBe(true);

    // One board, two stacked full-width sections — never a two-column grid.
    expect(alertsSection.parentElement).toBe(board);
    expect(casesSection.parentElement).toBe(board);
    expect(alertsSection.className).not.toContain('grid-cols');
    expect(casesSection.className).not.toContain('grid-cols');

    // The canvas is the dominant surface and uses the single clamped constant.
    const frame = screen.getByTestId('map-canvas-frame');
    expect(frame).toBeVisible();
    expect(frame.style.height).toBe(MAP_CANVAS_HEIGHT);
    const clamp = MAP_CANVAS_HEIGHT.match(/clamp\((\d+)px, [^,]+, (\d+)px\)/);
    expect(clamp).not.toBeNull();
    expect(Number(clamp![1])).toBeGreaterThanOrEqual(520);
    expect(Number(clamp![2])).toBeLessThanOrEqual(760);

    // The forecast-horizon selector is gone; freshness lives in the header and
    // the inspector, not in a time control.
    expect(
      screen.queryByRole('region', { name: 'Time selector' }),
    ).not.toBeInTheDocument();

    // The board carries the same records as the map/table.
    const alertRow = within(alertsSection).getByRole('button', {
      name: /Impactful gust alert/,
    });
    expect(alertRow).toBeVisible();
    expect(
      within(casesSection).getByRole('button', { name: /AMZ-UNK-0007/ }),
    ).toBeVisible();
    // D-81: the short reference is the primary label; the internal case_key is
    // available in the row tooltip and is never the visible primary text.
    expect(within(casesSection).queryByRole('button', { name: /CASE-OPEN/ })).toBeNull();
    expect(within(casesSection).getByTitle('CASE-OPEN')).toBeInTheDocument();

    // Selecting a board row selects the mapped feature.
    await userEvent.click(alertRow);
    await waitFor(() =>
      expect(
        screen.getByRole('region', { name: 'Selected feature inspector' }),
      ).toBeVisible(),
    );
  });

  it('states the server counts in the header above the map without re-deriving them', async () => {
    mockApi();
    renderPage();

    const counts = screen.getByRole('group', { name: 'Workspace counts' });
    await waitFor(() =>
      expect(
        within(counts).getByTestId('workspace-count-impactful'),
      ).toHaveTextContent('1'),
    );
    expect(counts).toBeVisible();
    // The fixture's `windows.active_now` is 1 while two impactful alerts are in
    // the response, so a re-derived count would be wrong on its face.
    expect(within(counts).getByTestId('workspace-count-impactful')).toHaveTextContent(
      '1',
    );
    expect(
      within(counts).getByTestId('workspace-count-open-cases'),
    ).toHaveTextContent('1');
    expect(
      within(counts).getByTestId('workspace-count-awaiting-approval'),
    ).toHaveTextContent('1');
    expect(within(counts).getByRole('link', { name: 'Work queue →' })).toHaveAttribute(
      'href',
      `/r/${REGION.code}/cases`,
    );

    const mapPanel = document.querySelector('#map-canvas-panel');
    expect(mapPanel).not.toBeNull();
    expect(
      counts.compareDocumentPosition(mapPanel!) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it('keeps explanations behind the ? while counts, state and attribution stay visible', async () => {
    mockApi();
    renderPage();

    await waitFor(() =>
      expect(screen.getByTestId('hidden-counts')).toHaveTextContent(
        '1 advisory · 1 context · 1 unknown',
      ),
    );

    // D-79: the Workspace header no longer repeats the map explanation.
    expect(
      screen.queryByText(/Map leads with warning zones/i),
    ).not.toBeInTheDocument();

    const mapHelp = screen.getByRole('button', {
      name: 'About Workspace map',
    });
    expect(mapHelp).toHaveAttribute('aria-expanded', 'false');
    // D-86: the explanation is not in the DOM until the tip is opened.
    expect(
      screen.queryByText(/Official warning areas are drawn as zones/i),
    ).not.toBeInTheDocument();
    await userEvent.click(mapHelp);
    expect(mapHelp).toHaveAttribute('aria-expanded', 'true');
    expect(
      screen.getByText(/Official warning areas are drawn as zones/i),
    ).toBeVisible();

    // The board's design commentary is deleted, not hidden behind a tip. The
    // record-parity statement and each section's no-all-clear clause stay
    // visible; the remaining explanation is behind the section `?`.
    expect(screen.queryByText(/stacked full width/i)).not.toBeInTheDocument();
    expect(
      screen.getByText(/Both lists carry the same records as the map above/),
    ).toBeVisible();
    expect(
      screen.getByText(/A quiet list is not an all-clear/),
    ).toBeVisible();
    expect(
      screen.getByText(/An empty list is not a hazard statement/),
    ).toBeVisible();

    // Current truth never hides behind the tip: counts, lens control,
    // attribution and layer state remain visible while it is open.
    expect(screen.getByTestId('hidden-counts')).toHaveTextContent(
      '1 advisory · 1 context · 1 unknown',
    );
    expect(screen.getByRole('button', { name: 'Show all' })).toBeVisible();
    expect(screen.getAllByText(/OpenFreeMap/).length).toBeGreaterThan(0);
    expect(screen.getAllByText('Official warnings').length).toBeGreaterThan(0);
  });

  it('re-queries only the workspace when the acquisition window changes', async () => {
    const fetchMock = mockApi();
    const user = userEvent.setup();
    renderPage();

    await waitFor(() =>
      expect(calledUrls(fetchMock).some((url) => url.includes('/workspace?'))).toBe(
        true,
      ),
    );

    await user.click(screen.getByRole('button', { name: /Next 24h/ }));

    await waitFor(() => {
      expect(
        calledUrls(fetchMock).some((url) => url.includes('window=next_24h')),
      ).toBe(true);
    });
    expect(currentLocation()).toContain('window=next_24h');
    // The response's per-window counts drive the selector labels.
    expect(
      within(screen.getByRole('button', { name: /Active now/ })).getByText('(5)'),
    ).toBeVisible();
  });

  it('sends as_of only after the user picks a reference instant', async () => {
    const fetchMock = mockApi();
    renderPage();

    await waitFor(() =>
      expect(calledUrls(fetchMock).some((url) => url.includes('/workspace?'))).toBe(
        true,
      ),
    );
    expect(calledUrls(fetchMock).every((url) => !url.includes('as_of='))).toBe(true);

    fireEvent.change(screen.getByLabelText('Reference time (optional)'), {
      target: { value: '2026-12-08T12:00' },
    });

    await waitFor(() => {
      expect(
        calledUrls(fetchMock).some(
          (url) => url.includes('as_of=') && url.includes('2026-12-08'),
        ),
      ).toBe(true);
    });
    expect(currentLocation()).toContain('as_of=');
  });

  it('renders hidden counts and Show all re-queries with tier=ALL', async () => {
    const fetchMock = mockApi();
    const user = userEvent.setup();
    renderPage();

    await waitFor(() =>
      expect(screen.getByTestId('hidden-counts')).toHaveTextContent(
        '1 advisory · 1 context · 1 unknown',
      ),
    );

    await user.click(screen.getByRole('button', { name: 'Show all' }));

    await waitFor(() => {
      expect(
        calledUrls(fetchMock).some((url) => url.includes('tier=ALL')),
      ).toBe(true);
    });
    await user.click(screen.getByRole('button', { name: 'List' }));
    await waitFor(() => {
      expect(featureIds()).toContain('alert-alert-adv');
      expect(featureIds()).toContain('warning-warning-adv');
    });
    expect(screen.getByRole('button', { name: 'Show impactful only' })).toBeVisible();
  });

  it('opens the alert detail popup from a focused map alert inside a unified inspector', async () => {
    mockApi();
    renderPage({ route: `/r/${REGION.code}/map?focus=alert-alert-imp` });

    const inspector = await screen.findByRole('region', {
      name: 'Selected feature inspector',
    });
    expect(
      await within(inspector).findByRole('region', { name: 'Alert detail' }),
    ).toBeVisible();
    expect(
      await within(inspector).findByText('Swietenia macrophylla'),
    ).toBeVisible();
    expect(within(inspector).getByText(/Weather evidence/)).toBeVisible();
    expect(
      within(inspector).getAllByText(/rule-gust-01/).length,
    ).toBeGreaterThan(0);
    // Embedded AlertDetailPanel owns the single case action; no duplicate Open case button.
    expect(
      within(inspector).queryByRole('button', { name: 'Open case' }),
    ).not.toBeInTheDocument();
  });

  it('renders a workspace failure as an error state, not an empty board', async () => {
    mockApi({ workspaceFailure: true });
    renderPage();

    expect(
      await screen.findByText('Workspace lens unavailable'),
    ).toBeVisible();
    expect(screen.getAllByText(/not an all-clear/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/workspace down/i)).toBeVisible();
    expect(screen.getByTestId('hidden-counts')).toHaveTextContent(
      'UNKNOWN',
    );
    // D-85: a failed workspace reads UNKNOWN for every number, never 0.
    const counts = screen.getByRole('group', { name: 'Workspace counts' });
    for (const testId of [
      'workspace-count-impactful',
      'workspace-count-open-cases',
      'workspace-count-awaiting-approval',
    ]) {
      expect(within(counts).getByTestId(testId)).toHaveTextContent('UNKNOWN');
    }
  });

  it('gates the top-level Create case control on CASE_OPEN without pretending to authorize', async () => {
    mockApi();
    const { unmount } = renderPage({
      user: { ...demoUser, effective_permissions: [] },
    });
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Create case' })).toBeDisabled(),
    );
    unmount();

    mockApi();
    renderPage({
      user: { ...demoUser, effective_permissions: ['CASE_OPEN'] },
    });
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Create case' })).toBeEnabled(),
    );
  });

  it('passes mode=REPLAY to workspace requests and disables Create case in REPLAY', async () => {
    const fetchMock = mockApi();
    renderPage({
      route: `/r/${REGION.code}/workspace?mode=REPLAY`,
      user: { ...demoUser, effective_permissions: ['CASE_OPEN'] },
    });

    await waitFor(() => {
      expect(
        calledUrls(fetchMock).some(
          (url) => url.includes('/workspace?') && url.includes('mode=REPLAY'),
        ),
      ).toBe(true);
    });
    expect(
      screen.getByRole('button', { name: 'Create case' }),
    ).toBeDisabled();
  });

  it('reloads the workspace when CreateCaseDialog creates a case', async () => {
    const baseFetch = mockApi();
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/species')) {
        return json({
          items: [
            {
              id: 'sp-1',
              scientific_name: 'Swietenia macrophylla',
              common_names: ['Big-leaf mahogany'],
              presence: { status: 'NATIVE' },
            },
          ],
        });
      }
      if (url.endsWith('/cases') && init?.method === 'POST') {
        return json(
          {
            id: 'case-created-1',
            case_key: 'CASE-CREATED-1',
            reference: 'AMZ-MAH-0099',
            status: 'OPEN',
            species_lines: [{ species_id: 'sp-1' }],
            over_target: false,
            warnings: [],
          },
          201,
        );
      }
      return baseFetch(input);
    });
    vi.stubGlobal('fetch', fetchMock);

    const user = userEvent.setup();
    renderPage({
      user: { ...demoUser, effective_permissions: ['CASE_OPEN'] },
    });

    const createBtn = await screen.findByRole('button', {
      name: 'Create case',
    });
    await waitFor(() => expect(createBtn).toBeEnabled());
    await user.click(createBtn);

    const dialog = await screen.findByRole('dialog', {
      name: 'Create a multi-species case',
    });
    const workspaceCallsBefore = calledUrls(fetchMock).filter((url) =>
      url.includes('/workspace?'),
    ).length;

    await waitFor(() =>
      expect(
        within(dialog).getByRole('option', { name: /Swietenia macrophylla/ }),
      ).toBeInTheDocument(),
    );
    await user.selectOptions(
      within(dialog).getByLabelText('Species for line 1'),
      'sp-1',
    );
    await user.type(
      within(dialog).getByLabelText(/^Reason/),
      'Manual case creation from workspace test.',
    );
    await user.click(
      within(dialog).getByRole('button', { name: 'Create case' }),
    );

    await waitFor(() => {
      const workspaceCallsAfter = calledUrls(fetchMock).filter((url) =>
        url.includes('/workspace?'),
      ).length;
      expect(workspaceCallsAfter).toBeGreaterThan(workspaceCallsBefore);
    });
  });
});
