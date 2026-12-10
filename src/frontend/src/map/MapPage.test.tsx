import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import { SEEDED_REGIONS } from '@/lib/regions';
import { AuthContext } from '@/state/auth';
import { ActiveRegionContext } from '@/state/region';
import { LocationProbe, demoUser, makeAuthValue } from '@/test/render';
import { MapPage } from '@/map/MapPage';

const fake = vi.hoisted(() => {
  const maps: Array<Record<string, unknown>> = [];
  return { maps };
});

vi.mock('maplibre-gl', () => {
  class FakeMap {
    options: Record<string, unknown>;
    sources = new Map<string, Record<string, unknown>>();
    layers = new Map<string, Record<string, unknown>>();
    layout = new Map<string, unknown>();
    paint = new Map<string, unknown>();
    handlers = new Map<string, Array<(payload?: unknown) => void>>();
    fitBoundsCalls: Array<{ bounds: unknown; options?: unknown }> = [];
    flyToCalls: Array<unknown> = [];
    canvasStyle = { cursor: '' };
    removed = false;
    queryHits: Array<{ layer?: { id?: string }; properties?: Record<string, unknown> }> = [];
    queryCalls: Array<{ target: unknown; options?: unknown }> = [];

    constructor(options: Record<string, unknown>) {
      this.options = options;
      fake.maps.push(this as unknown as Record<string, unknown>);
    }

    on(event: string, listener: (payload?: unknown) => void) {
      const list = this.handlers.get(event) ?? [];
      list.push(listener);
      this.handlers.set(event, list);
      if (event === 'load') listener();
      return this;
    }

    addSource(id: string, source: Record<string, unknown>) {
      const stored: Record<string, unknown> = {
        ...source,
        setData: (data: unknown) => {
          stored.data = data;
        },
      };
      this.sources.set(id, stored);
      return this;
    }

    getSource(id: string) {
      return this.sources.get(id);
    }

    removeSource(id: string) {
      this.sources.delete(id);
    }

    addLayer(layer: Record<string, unknown>) {
      this.layers.set(String(layer.id), layer);
    }

    getLayer(id: string) {
      return this.layers.get(id);
    }

    removeLayer(id: string) {
      this.layers.delete(id);
    }

    setLayoutProperty(id: string, name: string, value: unknown) {
      this.layout.set(`${id}:${name}`, value);
    }

    setPaintProperty(id: string, name: string, value: unknown) {
      this.paint.set(`${id}:${name}`, value);
    }

    fitBounds(bounds: unknown, options?: unknown) {
      this.fitBoundsCalls.push({ bounds, options });
    }

    flyTo(options: unknown) {
      this.flyToCalls.push(options);
    }

    getCanvas() {
      return { style: this.canvasStyle };
    }

    queryRenderedFeatures(point: unknown, options?: unknown) {
      this.queryCalls.push({ target: point, options });
      return this.queryHits;
    }

    remove() {
      this.removed = true;
    }
  }

  return {
    Map: FakeMap,
    setWorkerUrl: vi.fn(),
    GPUInitializationError: class extends Error {},
  };
});

vi.mock('@/map/worker', () => ({
  getMapWorkerUrl: () => '/maplibre-worker.js',
}));

const REGION = SEEDED_REGIONS[0]!;
const REGION_ID = '11111111-1111-1111-1111-111111111111';
const POINT_1 = '22222222-2222-2222-2222-222222222222';
const POINT_2 = '33333333-3333-3333-3333-333333333333';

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
    geometry_note:
      'Operational approximation only — not a legal, cadastral or jurisdictional boundary.',
  },
];

const POINTS = [
  {
    id: POINT_1,
    region_id: REGION_ID,
    name: 'Manaus yard',
    lat: -3.1,
    lon: -60.0,
    timezone: 'America/Manaus',
    active: true,
    provider: 'open-meteo',
    last_fetched_at: '2026-12-06T09:00:00Z',
    valid_from: '2026-12-06T09:00:00Z',
    valid_to: '2026-12-09T09:00:00Z',
    freshness: 'FRESH',
    data_state: 'PRESENT',
  },
  {
    id: POINT_2,
    region_id: REGION_ID,
    name: 'Rio Negro station',
    lat: -2.5,
    lon: -61.2,
    timezone: 'America/Manaus',
    active: true,
    provider: null,
    last_fetched_at: null,
    valid_from: null,
    valid_to: null,
    freshness: 'UNKNOWN',
    data_state: 'NO_DATA',
  },
];

function warning(overrides: Record<string, unknown> = {}) {
  return {
    id: '44444444-4444-4444-4444-444444444444',
    source: 'INMET',
    source_record_id: 'INMET-1',
    alert_kind: 'OFFICIAL',
    category: 'MET',
    alert_type: 'Flood',
    severity: 'Severe',
    urgency: 'Immediate',
    certainty: 'Likely',
    headline: 'Flood warning with a provider area',
    description: 'Rivers are rising.',
    area_geojson: {
      type: 'Polygon',
      coordinates: [
        [
          [-66, -6],
          [-64, -6],
          [-64, -4],
          [-66, -4],
          [-66, -6],
        ],
      ],
    },
    valid_from: '2026-12-06T00:00:00Z',
    valid_to: '2026-12-07T00:00:00Z',
    fetched_at: '2026-12-06T09:00:00Z',
    status: 'ACTIVE',
    mode: 'LIVE',
    latest_version: 1,
    partial: false,
    stale: false,
    expiry_unknown: false,
    state: 'ACTIVE',
    attribution: 'INMET',
    ...overrides,
  };
}

function warningsResponse(overrides: Record<string, unknown> = {}) {
  return {
    region_id: REGION_ID,
    region_code: REGION.code,
    mode: 'LIVE',
    generated_at: '2026-12-06T09:00:00Z',
    coverage_state: 'OK',
    coverage_banner: 'National coverage OK.',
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
    ],
    gaps: [],
    stale_after_minutes: 360,
    warnings: [
      warning(),
      warning({
        id: '55555555-5555-5555-5555-555555555555',
        headline: 'Flood warning without provider geometry',
        source_record_id: 'INMET-2',
        area_geojson: null,
      }),
    ],
    ...overrides,
  };
}

function warningOverlay(overrides: Record<string, unknown> = {}) {
  return {
    provider: 'gdacs',
    total: 4,
    assigned_this_region: 0,
    unassigned_placed: 2,
    unassigned_unplaced: 2,
    events: [
      warning({
        id: 'overlay-event-1',
        source: 'GDACS',
        source_record_id: 'EQ-900003',
        category: 'DISASTER_OVERLAY',
        alert_type: 'Earthquake',
        headline: 'Earthquake outside every operational region',
        area_geojson: { type: 'Point', coordinates: [39.5, 6.5] },
        geometry_type: 'Point',
        region_id: null,
        partial: false,
        stale: false,
        expiry_unknown: false,
      }),
    ],
    events_truncated: true,
    note: 'Global disaster overlay: 2 unassigned event(s) are placed outside this region; absence of data is not an all-clear.',
    ...overrides,
  };
}

function internalAlert(overrides: Record<string, unknown> = {}) {
  return {
    id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
    alert_type: 'WIND_GUST',
    severity: 'Severe',
    urgency: 'Immediate',
    certainty: 'Likely',
    status: 'ACTIVE',
    headline: 'Gust threshold exceeded at Manaus yard',
    description: 'Forecast gusts exceed the configured threshold.',
    point_id: POINT_1,
    point_name: 'Manaus yard',
    rule_id: 'rule-gust-01',
    threshold_id: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
    threshold_version: 3,
    rule_facts: { wind_gust_kmh: 92 },
    valid_from: '2026-12-06T08:00:00Z',
    valid_to: '2026-12-06T20:00:00Z',
    fetched_at: '2026-12-06T07:00:00Z',
    provider: 'open-meteo',
    source_record_id: null,
    ingestion_run_id: 'cccccccc-cccc-cccc-cccc-cccccccccccc',
    ...overrides,
  };
}

function alertsResponse(overrides: Record<string, unknown> = {}) {
  return {
    region_id: REGION_ID,
    region_code: REGION.code,
    mode: 'LIVE',
    generated_at: '2026-12-06T09:30:00Z',
    count: 0,
    items: [],
    ...overrides,
  };
}

function makeCase(overrides: Record<string, unknown> = {}) {
  return {
    id: '66666666-6666-6666-6666-666666666666',
    case_key: 'CASE-COMPUTED',
    reference: 'AMZ-MAH-0001',
    status: 'OPEN',
    region_id: REGION_ID,
    owner_id: demoUser.id,
    priority_score: 82.4,
    priority_components: {
      formula_version: 'priority-v2',
      weights_version: 1,
      weights_source: 'TABLE',
      computed_at: '2026-12-06T08:00:00Z',
      score_state: 'COMPUTED',
      components: [],
      weights: {
        severity: 0.3,
        urgency: 0.25,
        stock_gap: 0.25,
        freshness: 0.2,
        sum: 1,
      },
      weighted_total: 0.824,
      score: 82.4,
      confidence: 1,
      severity_level: 'HIGH',
      severity_label: 'Severe',
      source_alert_id: null,
      source_alert_relationship: 'TRIGGER',
      source_stockpile_id: null,
      missing_inputs: [],
      rationale: 'All four inputs are present.',
    },
    confidence: 1,
    human_severity_override: null,
    human_severity_override_raw: null,
    severity_override_reason: null,
    severity_override_by: null,
    severity_override_at: null,
    acquired_volume_m3: null,
    effort_hours: null,
    closed_at: null,
    closure_reason: null,
    outcome: 'ONGOING',
    species_lines: [],
    awarded_contractor: null,
    point: null,
    version: 1,
    mode: 'LIVE',
    created_at: '2026-12-01T00:00:00Z',
    ...overrides,
  };
}

function manifest(overrides: Record<string, unknown> = {}, health: Record<string, unknown> = {}) {
  return {
    provider: 'openweathermap',
    product: 'weather-maps-1.0',
    layers: ['precipitation_new', 'clouds_new', 'wind_new'],
    tile_url_template: '/api/v1/map-tiles/owm/{layer}/{z}/{x}/{y}.png',
    tile_size: 256,
    min_zoom: 0,
    max_zoom: 12,
    attribution: 'Weather data © OpenWeather',
    attribution_url: 'https://openweathermap.org',
    cache_ttl_seconds: 10800,
    health: {
      provider: 'openweathermap',
      product: 'weather-maps-1.0',
      state: 'OK',
      configured: true,
      layers: ['precipitation_new'],
      tile_size: 256,
      min_zoom: 0,
      max_zoom: 12,
      attribution: 'Weather data © OpenWeather',
      attribution_url: 'https://openweathermap.org',
      cache_ttl_seconds: 10800,
      last_success_at: '2026-12-06T09:00:00Z',
      last_error_at: null,
      last_error_class: null,
      last_status_code: 200,
      generated_at: '2026-12-06T09:00:00Z',
      ...health,
    },
    ...overrides,
  };
}

interface Handlers {
  manifest?: () => Response;
  forecast?: (at: string) => unknown;
  forecastFailure?: () => Response;
  alerts?: () => Response | Promise<Response>;
  warnings?: () => Response;
  points?: () => Response;
  cases?: (url: string) => Response;
  workspace?: () => Response;
}

const forecastRequests: string[] = [];

function forecastPoint(
  pointId: string,
  pointName: string,
  latitude: number,
  longitude: number,
  temperatureC: number | null,
) {
  const present = temperatureC !== null;
  return {
    point_id: pointId,
    point_name: pointName,
    latitude,
    longitude,
    valid_from: present ? '2026-12-07T10:00:00+00:00' : null,
    valid_to: present ? '2026-12-07T11:00:00+00:00' : null,
    temperature_c: temperatureC,
    wind_speed_kmh: present ? 18.0 : null,
    wind_gust_kmh: present ? 31.2 : null,
    precipitation_mm: present ? 0.0 : null,
    weather_code: present ? 61 : null,
    provider: present ? 'open-meteo' : null,
    source_record_id: present ? 'rec-1' : null,
    fetched_at: present ? '2026-12-06T10:20:00+00:00' : null,
    ingestion_run_id: present ? 'run-1' : null,
    freshness: present ? 'FRESH' : 'UNKNOWN',
    data_state: present ? 'PRESENT' : 'NO_DATA',
  };
}

function forecastPayload(at: string, temperatureC: number) {
  return {
    region_id: REGION_ID,
    mode: 'LIVE',
    at,
    target_time:
      at === '+48h' ? '2026-12-08T10:00:00+00:00' : '2026-12-07T10:00:00+00:00',
    latest_fetched_at: '2026-12-06T10:20:00+00:00',
    data_state: 'PRESENT',
    freshness: 'FRESH',
    points: [
      forecastPoint(POINT_1, 'Manaus yard', -3.1, -60.0, temperatureC),
      forecastPoint(POINT_2, 'Rio Negro station', -2.5, -61.2, null),
    ],
  };
}

function noDataForecast(at: string) {
  return {
    region_id: REGION_ID,
    mode: 'LIVE',
    at,
    target_time: '2026-12-07T10:00:00+00:00',
    latest_fetched_at: null,
    data_state: 'NO_DATA',
    freshness: 'UNKNOWN',
    points: [
      forecastPoint(POINT_1, 'Manaus yard', -3.1, -60.0, null),
      forecastPoint(POINT_2, 'Rio Negro station', -2.5, -61.2, null),
    ],
  };
}

function mockApi(handlers: Handlers = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes('/regions?')) return json(REGION_ROWS);
    if (url.includes(`/regions/${REGION_ID}/workspace`)) {
      // Without an explicit stub the workspace projection is unavailable and
      // the page exercises its documented fallback (no silent filtering).
      return handlers.workspace
        ? handlers.workspace()
        : json({ code: 'NOT_FOUND', message: 'not found' }, 404);
    }
    if (url.includes(`/regions/${REGION_ID}/points`)) {
      return handlers.points ? handlers.points() : json(POINTS);
    }
    if (url.includes(`/regions/${REGION_ID}/alerts`)) {
      return handlers.alerts ? handlers.alerts() : json(alertsResponse());
    }
    if (url.includes(`/regions/${REGION_ID}/warnings`)) {
      return handlers.warnings ? handlers.warnings() : json(warningsResponse());
    }
    if (url.includes(`/regions/${REGION_ID}/cases`)) {
      if (handlers.cases) return handlers.cases(url);
      return json({
        region: { id: REGION_ID, code: REGION.code, name: REGION.name },
        count: 2,
        items: [
          makeCase(),
          makeCase({
            id: '77777777-7777-7777-7777-777777777777',
            case_key: 'CASE-UNKNOWN',
            reference: 'AMZ-UNK-0002',
            priority_score: 0,
            confidence: 0,
            priority_components: {
              ...makeCase().priority_components,
              score_state: 'UNKNOWN',
              score: 0,
              confidence: 0,
              severity_level: null,
              severity_label: null,
              missing_inputs: [],
            },
          }),
        ],
      });
    }
    if (url.includes(`/regions/${REGION_ID}/contractors`)) {
      return json({
        region: { id: REGION_ID, code: REGION.code, name: REGION.name },
        count: 2,
        items: [
          {
            id: '88888888-8888-8888-8888-888888888888',
            name: 'Rio Madeira Salvage Ltda',
            approval_status: 'APPROVED',
            coverage_level: 'PRIMARY',
            updated_at: '2026-12-01T00:00:00Z',
          },
          {
            id: '99999999-9999-9999-9999-999999999999',
            name: 'Manaus Timber Transport',
            approval_status: 'PENDING',
            coverage_level: 'SECONDARY',
            updated_at: '2026-12-02T00:00:00Z',
          },
        ],
      });
    }
    if (url.includes('/weather/forecast')) {
      forecastRequests.push(url);
      const at = new URL(url, 'http://localhost').searchParams.get('at') ?? 'now';
      if (handlers.forecastFailure) return handlers.forecastFailure();
      if (handlers.forecast) return json(handlers.forecast(at));
      const temperature = at === '+24h' ? 26.4 : at === '+48h' ? 18.2 : at === '+72h' ? 12.9 : 30.4;
      return json(forecastPayload(at, temperature));
    }
    if (url.includes('/map-tiles/owm')) {
      return handlers.manifest ? handlers.manifest() : json(manifest());
    }
    return json({ code: 'NOT_FOUND', message: 'not found' }, 404);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function workspaceWithCases(
  openCases: Array<Record<string, unknown>>,
): Record<string, unknown> {
  return {
    generated_at: '2026-12-07T10:00:00Z',
    mode: 'LIVE',
    region: { id: REGION_ID, code: REGION.code, name: REGION.name },
    window: 'now',
    as_of: '2026-12-07T10:00:00Z',
    impactful_alerts: [],
    open_cases: openCases,
    awaiting_approval: 0,
    hidden: { advisory_count: 0, context_count: 0, unknown_count: 0 },
    windows: { active_now: 0, next_24h: 0, next_72h: 0, all: 0 },
    freshness: { generated_at: '2026-12-07T10:00:00Z', providers: [] },
    orders: [],
  };
}

function workspaceCase(
  id: string,
  overrides: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    id,
    case_key: `CASE-${id.toUpperCase()}`,
    reference: 'AMZ-UNK-0007',
    title: 'Open case',
    status: 'OPEN',
    outcome: 'ONGOING',
    priority_score: 50,
    owner_id: demoUser.id,
    acquired_volume_m3: null,
    region_id: REGION_ID,
    point: null,
    ...overrides,
  };
}

/**
 * The OWM controls live in a compact disclosure inside the map panel (D-78).
 * Opening it is a click on the summary button; the behaviour inside is
 * unchanged.
 */
async function openOverlayDisclosure(): Promise<void> {
  await userEvent.click(
    screen.getByRole('button', { name: /^Weather overlay/ }),
  );
}

function renderPage(
  route = `/r/${REGION.code}/map`,
  roles: string[] = ['specialist'],
): ReturnType<typeof render> {
  const auth = makeAuthValue({ user: { ...demoUser, roles } });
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

interface FakeSource {
  type?: string;
  tileSize?: number;
  tiles?: string[];
  minzoom?: number;
  maxzoom?: number;
  data?: {
    features?: Array<{
      id: string;
      geometry?: unknown;
      properties?: Record<string, unknown>;
    }>;
  };
}

interface FakeMapInstance {
  sources: Map<string, FakeSource>;
  layers: Map<string, Record<string, unknown>>;
  layout: Map<string, unknown>;
  paint: Map<string, unknown>;
  options: Record<string, unknown>;
  handlers: Map<string, Array<(payload?: unknown) => void>>;
  fitBoundsCalls: Array<{ bounds: unknown; options?: unknown }>;
  flyToCalls: Array<{ center?: [number, number]; zoom?: number }>;
  queryCalls: Array<{ target: unknown; options?: unknown }>;
}

async function waitForMap(): Promise<FakeMapInstance> {
  await waitFor(() => {
    expect(fake.maps.length).toBe(1);
  });
  return fake.maps[0] as unknown as FakeMapInstance;
}

function mapFeatureIds(map: FakeMapInstance): string[] {
  const ids: string[] = [];
  for (const [sourceId, source] of map.sources) {
    if (sourceId === 'owm-overlay-source') continue;
    for (const feature of source.data?.features ?? []) ids.push(feature.id);
  }
  return ids.sort();
}

function tableFeatureIds(): string[] {
  return Array.from(document.querySelectorAll('[data-feature-id]'))
    .map((element) => element.getAttribute('data-feature-id') ?? '')
    .sort();
}

beforeEach(() => {
  fake.maps.length = 0;
  forecastRequests.length = 0;
  vi.stubGlobal('WebGL2RenderingContext', class {});
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('MapPage', () => {
  it('adds only the warning-zone, alert-zone and case layers and keeps the table identical to the visible map features', async () => {
    mockApi();
    renderPage();

    const map = await waitForMap();

    await waitFor(() => {
      expect(map.sources.get('warnings-source')?.data).toBeDefined();
      expect(map.sources.get('cases-source')?.data).toBeDefined();
    });

    // D-75 drawing model: zone layers plus case points. No region polygon, no
    // monitoring-point marker, no contractor-coverage area.
    expect(map.layers.has('warnings-fill')).toBe(true);
    expect(map.layers.has('warnings-outline')).toBe(true);
    expect(map.layers.has('warnings-ring-outline')).toBe(true);
    expect(map.layers.has('warnings-area-unknown')).toBe(true);
    expect(map.layers.has('warnings-area-unknown-count')).toBe(true);
    expect(map.layers.has('internal-alert-zone-fill')).toBe(true);
    expect(map.layers.has('internal-alert-zone-outline')).toBe(true);
    expect(map.layers.has('cases-circles')).toBe(true);
    for (const removed of [
      'region-fill',
      'region-outline',
      'points-circles',
      'points-selected-ring',
      'contractor-coverage-fill',
      'contractor-coverage-outline',
      'warnings-point',
      'internal-alert-circles',
    ]) {
      expect(map.layers.has(removed)).toBe(false);
    }
    expect(map.sources.get('region-source')).toBeUndefined();
    expect(map.sources.get('points-source')).toBeUndefined();
    expect(map.sources.get('contractor-source')).toBeUndefined();
    expect(map.options.style).toBe('https://tiles.openfreemap.org/styles/liberty');

    // 2 warning zones + 2 case points = 4 rows; the alert feed is empty.
    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    await waitFor(() => {
      expect(document.querySelectorAll('[data-feature-id]')).toHaveLength(4);
    });
    expect(map.layout.get('cases-circles:visibility')).toBe('visible');

    // Keyboard toggle: Space on the Cases legend item hides the case points in
    // both the canvas and the accessible table.
    const casesToggle = screen.getByRole('button', { name: /^Cases/ });
    expect(casesToggle).toHaveAttribute('aria-pressed', 'true');
    act(() => casesToggle.focus());
    expect(casesToggle).toHaveFocus();
    await userEvent.keyboard(' ');
    await waitFor(() => {
      expect(map.layout.get('cases-circles:visibility')).toBe('none');
    });
    await waitFor(() => {
      expect(map.sources.get('cases-source')?.data).toBeDefined();
    });
    await userEvent.click(screen.getByRole('button', { name: 'List' }));

    await waitFor(() => {
      expect(document.querySelectorAll('[data-feature-id]')).toHaveLength(2);
    });
    expect(casesToggle).toHaveAttribute('aria-pressed', 'false');

    await userEvent.click(casesToggle);
    await waitFor(() => {
      expect(map.layout.get('cases-circles:visibility')).toBe('visible');
    });
    await waitFor(() => {
      expect(document.querySelectorAll('[data-feature-id]')).toHaveLength(4);
    });
    expect(mapFeatureIds(map)).toEqual(tableFeatureIds());

    // Score state is carried as data, not recovered by parsing a label.
    const caseStates = (map.sources.get('cases-source')?.data?.features ?? []).map(
      (feature) => feature.properties?.score_state,
    );
    expect(caseStates).toContain('COMPUTED');
    expect(caseStates).toContain('UNKNOWN');

    // The warning without provider geometry becomes a labelled region-level
    // marker, never a fake polygon.
    const warnings = map.sources.get('warnings-source')!.data as {
      features: Array<{ id: string; geometry: { type: string }; properties: Record<string, unknown> }>;
    };
    const areaUnknown = warnings.features.find(
      (feature) => feature.properties.area_unknown === true,
    );
    expect(areaUnknown).toBeDefined();
    expect(areaUnknown!.geometry.type).toBe('Point');
    expect(
      screen.getByText('Official warning (AREA UNKNOWN)'),
    ).toBeVisible();
    expect(screen.getByText(/AREA UNKNOWN and marked AREA UNKNOWN|marked AREA UNKNOWN/i)).toBeVisible();

    // The only Point geometries in the polygon layer sources belong to cases
    // and to labelled AREA UNKNOWN region-level markers.
    const alertPointFeatures = (map.sources.get('alerts-source')?.data?.features ?? []).filter(
      (feature) => (feature.geometry as { type?: string } | undefined)?.type === 'Point',
    );
    expect(alertPointFeatures).toHaveLength(0);
  });

  it('draws co-located AREA UNKNOWN warnings as one counted marker while the table and legend count every record', async () => {
    mockApi({
      warnings: () =>
        json(
          warningsResponse({
            warnings: [
              warning({
                id: 'null-a',
                headline: 'No-geometry warning A',
                severity: 'Minor',
                area_geojson: null,
              }),
              warning({
                id: 'null-b',
                headline: 'No-geometry warning B',
                severity: 'Extreme',
                area_geojson: null,
              }),
            ],
          }),
        ),
    });
    renderPage();

    const map = await waitForMap();
    await waitFor(() => {
      expect(map.sources.get('warnings-source')?.data).toBeDefined();
    });

    // The count badge layer exists with the documented text expression/filter.
    const countLayer = map.layers.get('warnings-area-unknown-count');
    expect(countLayer).toBeDefined();
    expect(countLayer!.type).toBe('symbol');
    expect(countLayer!.filter).toEqual([
      'all',
      ['==', ['geometry-type'], 'Point'],
      ['==', ['get', 'area_unknown'], true],
      ['>', ['get', 'group_count'], 1],
    ]);
    expect(countLayer!.layout).toMatchObject({
      'text-field': ['to-string', ['get', 'group_count']],
      'text-font': ['Noto Sans Bold'],
      'text-size': 11,
      'text-allow-overlap': true,
      'text-ignore-placement': true,
    });

    // One presentation marker at the region centroid, not one per record and
    // not an offset ring.
    const source = map.sources.get('warnings-source')!.data as {
      features: Array<{
        id: string;
        geometry: { type: string; coordinates?: unknown };
        properties: Record<string, unknown>;
      }>;
    };
    const unknownMarkers = source.features.filter(
      (feature) => feature.properties.area_unknown === true,
    );
    expect(source.features).toHaveLength(1);
    expect(unknownMarkers).toHaveLength(1);
    expect(unknownMarkers[0]!.id).toBe('warning-group-area-unknown');
    expect(unknownMarkers[0]!.geometry).toEqual({
      type: 'Point',
      coordinates: [-65, -5],
    });
    expect(unknownMarkers[0]!.properties.group_count).toBe(2);
    expect(unknownMarkers[0]!.properties.member_ids).toEqual([
      'warning-null-a',
      'warning-null-b',
    ]);
    expect(unknownMarkers[0]!.properties.group_lead_id).toBe('warning-null-b');

    // The table still lists every warning and the legend counts records.
    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    await waitFor(() => {
      expect(
        document.querySelectorAll('[data-layer="officialWarnings"]'),
      ).toHaveLength(2);
    });
    expect(screen.getByText('No-geometry warning A')).toBeVisible();
    expect(screen.getByText('No-geometry warning B')).toBeVisible();
    expect(
      screen.getByTestId('legend-count-officialWarnings'),
    ).toHaveTextContent('2');
    expect(
      screen.getByText(
        /2 official warnings have no area geometry and are grouped into one labelled region-level AREA UNKNOWN marker/i,
      ),
    ).toBeVisible();
    expect(screen.getByText(/table below still lists every warning/i)).toBeVisible();

    // Clicking the grouped marker resolves to the deterministic lead warning
    // and rings the group's selected layer.
    const clickHandler = map.handlers.get('click')?.[0];
    expect(clickHandler).toBeDefined();
    (
      map as unknown as {
        queryHits: Array<{ layer?: { id?: string }; properties?: Record<string, unknown> }>;
      }
    ).queryHits = [
      {
        layer: { id: 'warnings-area-unknown-count' },
        properties: {
          id: 'warning-group-area-unknown',
          group_lead_id: 'warning-null-b',
        },
      },
    ];
    act(() => {
      clickHandler?.({ point: { x: 120, y: 160 } });
    });

    const inspector = await screen.findByRole('region', {
      name: 'Selected feature inspector',
    });
    expect(within(inspector).getByText('No-geometry warning B')).toBeVisible();
    expect(
      within(inspector).getByText(
        /AREA UNKNOWN — one of 2 official warnings grouped on the labelled region-level marker/,
      ),
    ).toBeVisible();
    await waitFor(() => {
      const group = map.sources
        .get('warnings-source')
        ?.data?.features?.find(
          (feature) => feature.id === 'warning-group-area-unknown',
        );
      expect(group?.properties?.selected).toBe(true);
    });
  });

  it('draws only in-lens alerts and open cases when the workspace projection loads', async () => {
    mockApi({
      workspace: () =>
        json({
          generated_at: '2026-12-07T10:00:00Z',
          mode: 'LIVE',
          region: { id: REGION_ID, code: REGION.code, name: REGION.name },
          window: 'now',
          as_of: '2026-12-07T10:00:00Z',
          impactful_alerts: [
            {
              id: 'in-window',
              alert_kind: 'INTERNAL',
              hazard_class: 'WIND',
              impact_tier: 'IMPACTFUL',
              classification_source: 'RULE_THRESHOLD',
              provider: 'open-meteo',
              alert_type: 'WIND_GUST',
              headline: 'In-window alert',
              severity: 'Severe',
              status: 'ACTIVE',
              valid_from: '2026-12-07T08:00:00Z',
              valid_to: null,
              geometry_type: 'Point',
              region_id: REGION_ID,
              linked_case_id: null,
            },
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
          awaiting_approval: 1,
          hidden: { advisory_count: 1, context_count: 0, unknown_count: 0 },
          windows: { active_now: 1, next_24h: 2, next_72h: 3, all: 4 },
          freshness: { generated_at: '2026-12-07T10:00:00Z', providers: [] },
          orders: [],
        }),
      alerts: () =>
        json(
          alertsResponse({
            count: 2,
            items: [
              internalAlert({
                id: 'in-window',
                headline: 'In-window alert',
                impact_tier: 'IMPACTFUL',
              }),
              internalAlert({
                id: 'out-of-window',
                headline: 'Out-of-window advisory alert',
                impact_tier: 'ADVISORY',
              }),
            ],
          }),
        ),
      cases: () =>
        json({
          region: { id: REGION_ID, code: REGION.code, name: REGION.name },
          count: 2,
          items: [
            makeCase({ id: 'case-open', case_key: 'CASE-OPEN', reference: 'AMZ-UNK-0007' }),
            makeCase({
              id: 'case-closed',
              case_key: 'CASE-CLOSED',
              reference: 'AMZ-MAH-0008',
              status: 'CLOSED',
            }),
          ],
        }),
    });
    renderPage();

    await waitForMap();
    await userEvent.click(screen.getByRole('button', { name: 'List' }));

    await waitFor(() => {
      expect(document.querySelectorAll('[data-feature-id]')).toHaveLength(2);
    });
    const ids = tableFeatureIds();
    expect(ids).toContain('alert-in-window');
    expect(ids).toContain('case-case-open');
    expect(ids).not.toContain('alert-out-of-window');
    expect(ids).not.toContain('case-case-closed');
  });

  it('keeps the explicit fallback when the workspace projection is unavailable', async () => {
    mockApi();
    renderPage();

    await waitForMap();
    expect(
      await screen.findByText('Workspace lens unavailable'),
    ).toBeVisible();
    expect(screen.getByTestId('hidden-counts')).toHaveTextContent('UNKNOWN');
  });

  it('draws internal alerts as approximate zones around the sampled location and keeps list parity', async () => {
    mockApi({
      alerts: () =>
        json(
          alertsResponse({
            count: 2,
            items: [
              internalAlert({
                id: 'alert-known',
                point_id: POINT_1,
                severity: 'Severe',
                status: 'ACTIVE',
                valid_to: null,
              }),
              internalAlert({
                id: 'alert-unknown-severity',
                point_id: POINT_2,
                severity: null,
                status: 'UPDATED',
                headline: 'Alert with no provider severity',
              }),
            ],
          }),
        ),
    });
    renderPage();

    const map = await waitForMap();

    await waitFor(() => {
      expect(map.sources.get('alerts-source')?.data).toBeDefined();
    });

    const source = map.sources.get('alerts-source')!.data as {
      features: Array<{
        id: string;
        geometry: { type: string; coordinates?: unknown };
        properties: Record<string, unknown>;
      }>;
    };
    expect(source.features).toHaveLength(2);

    const known = source.features.find((feature) => feature.id === 'alert-alert-known');
    expect(known).toBeDefined();
    // A polygon zone, not a point marker at the monitoring station.
    expect(known!.geometry.type).toBe('Polygon');
    expect(known!.properties.approx_zone).toBe(true);
    expect(known!.properties.zone_radius_km).toBe(15);
    expect(known!.properties.severity_class).toBe('HIGH');
    // The ring encloses the sampled coordinates without drawing them.
    const ring = (known!.geometry.coordinates as number[][][])[0]!;
    const lons = ring.map((point) => point[0]!);
    const lats = ring.map((point) => point[1]!);
    expect(Math.min(...lons)).toBeLessThan(-60);
    expect(Math.max(...lons)).toBeGreaterThan(-60);
    expect(Math.min(...lats)).toBeLessThan(-3.1);
    expect(Math.max(...lats)).toBeGreaterThan(-3.1);

    const unknown = source.features.find(
      (feature) => feature.id === 'alert-alert-unknown-severity',
    );
    expect(unknown!.properties.severity_class).toBe('UNKNOWN');
    expect(unknown!.geometry.type).toBe('Polygon');

    await userEvent.click(screen.getByRole('button', { name: 'List' }));

    // A null valid_to is rendered as UNKNOWN, never a guessed instant.
    expect(screen.getByText(/EXPIRY UNKNOWN/)).toBeVisible();

    await waitFor(() => {
      expect(document.querySelectorAll('[data-layer="internalAlerts"]')).toHaveLength(
        2,
      );
    });
    // Every remaining layer is visible by default, so table and map agree.
    await waitFor(() => {
      expect(document.querySelectorAll('[data-feature-id]')).toHaveLength(6);
    });
    expect(mapFeatureIds(map)).toEqual(tableFeatureIds());

    // The layer toggle works and removes the same rows from the table.
    const toggle = screen.getByRole('button', { name: /Internal alerts/ });
    expect(toggle).not.toHaveAttribute('aria-disabled');
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(toggle);
    await waitFor(() => {
      expect(map.layout.get('internal-alert-zone-fill:visibility')).toBe('none');
    });
    expect(document.querySelectorAll('[data-layer="internalAlerts"]')).toHaveLength(
      0,
    );
    await userEvent.click(toggle);
    await waitFor(() => {
      expect(map.layout.get('internal-alert-zone-fill:visibility')).toBe('visible');
    });
    expect(document.querySelectorAll('[data-layer="internalAlerts"]')).toHaveLength(
      2,
    );
  });

  it('disables the internal-alert layer and reports FAILED when the feed fails', async () => {
    mockApi({
      alerts: () =>
        json({ code: 'UNAVAILABLE', message: 'Alert feed down' }, 503),
    });
    renderPage();

    await waitForMap();

    const legend = await screen.findByRole('region', {
      name: 'Map layers and legend',
    });
    const toggle = within(legend).getByRole('button', {
      name: /Internal alerts/,
    });
    expect(toggle).toHaveAttribute('aria-disabled', 'true');
    expect(toggle).toHaveAttribute('aria-pressed', 'false');
    expect(within(legend).getAllByText('FAILED').length).toBeGreaterThan(0);
    // A failed read is UNKNOWN, never 0 records.
    expect(
      within(legend).getByTestId('legend-count-internalAlerts'),
    ).toHaveTextContent('UNKNOWN');

    // The FAILED note is in the tooltip and opens on keyboard focus, so the
    // failure stays reachable without a click.
    fireEvent.focus(toggle);
    const tooltip = await within(legend).findByRole('tooltip');
    expect(tooltip).toHaveTextContent(
      /Source unavailable: this layer is UNKNOWN, not empty\./i,
    );
    expect(tooltip).toHaveTextContent(/Internal alerts: FAILED — Alert feed down/i);
    expect(
      screen.getAllByText(/Internal alerts: FAILED — Alert feed down/i).length,
    ).toBeGreaterThan(0);
  });

  it('reads the current server horizon and ignores a legacy ?at= parameter', async () => {
    mockApi();
    renderPage(`/r/${REGION.code}/map?at=%2B48h`);

    const map = await waitForMap();
    expect(map).toBeDefined();

    await waitFor(() => {
      expect(forecastRequests.length).toBeGreaterThan(0);
    });
    // D-78: the workspace has no forecast-horizon selector and always asks for
    // the current server horizon, whatever legacy parameter is in the URL.
    expect(forecastRequests.every((url) => url.includes('at=now'))).toBe(true);
    expect(forecastRequests.some((url) => url.includes('%2B48h'))).toBe(false);
    expect(
      screen.queryByRole('region', { name: 'Time selector' }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('group', { name: 'Forecast time' }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: '+48h' })).not.toBeInTheDocument();
  });

  it('keeps a failed forecast read as UNKNOWN in the page state and list notes, never FRESH', async () => {
    mockApi({
      forecastFailure: () =>
        json({ code: 'NOT_FOUND', message: 'not found' }, 404),
    });
    renderPage(`/r/${REGION.code}/map`);

    await waitForMap();
    await waitFor(() => expect(forecastRequests.length).toBeGreaterThan(0));
    await userEvent.click(screen.getByRole('button', { name: 'List' }));

    // The removed horizon panel had a labelled browser-clock fallback. It is
    // gone with the panel; the failure is stated, never papered over.
    expect(screen.queryByText(/Browser-clock fallback/i)).not.toBeInTheDocument();
    // D-82: with no shell strip in this render the header carries the single
    // health label; the failed read is ERROR, never Actual.
    expect(screen.getByTitle('Integration health: ERROR')).toBeVisible();
    expect(screen.queryByTitle('Integration health: Actual')).not.toBeInTheDocument();
    expect(
      screen.getAllByText(
        /Forecast \(server NOW horizon\): the endpoint is not available in this build \(404\)\./i,
      ).length,
    ).toBeGreaterThan(0);
    expect(
      screen.getAllByText(/Point weather values are UNKNOWN for this horizon\./i)
        .length,
    ).toBeGreaterThan(0);
    expect(forecastRequests.every((url) => url.includes('at=now'))).toBe(true);
  });

  it('renders NO DATA/UNKNOWN verbatim for the sampled-location forecast, never PARTIAL', async () => {
    mockApi({
      forecast: (at) => noDataForecast(at),
      alerts: () =>
        json(
          alertsResponse({
            count: 1,
            items: [
              internalAlert({
                id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
                point_id: POINT_1,
              }),
            ],
          }),
        ),
    });
    renderPage(
      `/r/${REGION.code}/map?focus=alert-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa`,
    );

    await waitForMap();

    const inspector = await screen.findByRole('region', {
      name: 'Selected feature inspector',
    });
    expect(await within(inspector).findByText('NO DATA')).toBeVisible();
    expect(
      within(inspector).getByText(/Sampled-location forecast evidence \(NOW\)/),
    ).toBeVisible();
    expect(within(inspector).queryByText('PARTIAL')).not.toBeInTheDocument();
    expect(screen.queryByText(/0 of 2 point\(s\)/i)).not.toBeInTheDocument();
    expect(screen.getAllByText('UNKNOWN').length).toBeGreaterThan(0);
    // NO DATA must not be upgraded into an Actual/FRESH header claim.
    expect(screen.getByTitle('Integration health: ERROR')).toBeVisible();
    expect(screen.queryByTitle('Integration health: Actual')).not.toBeInTheDocument();
  });

  it('adds the OWM overlay only through the proxied manifest tiles and updates opacity', async () => {
    mockApi();
    renderPage();

    const map = await waitForMap();
    await openOverlayDisclosure();
    const overlayToggle = await screen.findByRole('checkbox', {
      name: 'Weather raster overlay',
    });
    await waitFor(() => expect(overlayToggle).toBeEnabled());
    // D-79: the proxy/no-key explanation sits behind the `?` beside the
    // control; the attribution line below stays permanently visible.
    const overlayNoteHelp = screen.getByRole('button', {
      name: 'About Weather raster overlay',
    });
    expect(
      screen.queryByText(/same-origin server proxy/i),
    ).not.toBeInTheDocument();
    await userEvent.click(overlayNoteHelp);
    expect(screen.getByText(/same-origin server proxy/i)).toBeVisible();

    await userEvent.click(overlayToggle);

    await waitFor(() => {
      expect(map.sources.get('owm-overlay-source')).toBeDefined();
    });
    const overlay = map.sources.get('owm-overlay-source')!;
    expect(overlay.type).toBe('raster');
    expect(overlay.tileSize).toBe(256);
    expect(overlay.minzoom).toBe(0);
    expect(overlay.maxzoom).toBe(12);
    expect(overlay.tiles).toEqual([
      '/api/v1/map-tiles/owm/precipitation_new/{z}/{x}/{y}.png',
    ]);
    const serialized = JSON.stringify(overlay);
    expect(serialized).not.toMatch(/appid|api_key|apikey/i);
    expect(serialized).not.toContain('openweathermap.org');
    expect(map.layers.has('owm-overlay')).toBe(true);

    const layerSelect = screen.getByLabelText('Overlay layer');
    await userEvent.selectOptions(layerSelect, 'clouds_new');
    await waitFor(() => {
      const rebuilt = map.sources.get('owm-overlay-source');
      expect(rebuilt?.tiles).toEqual([
        '/api/v1/map-tiles/owm/clouds_new/{z}/{x}/{y}.png',
      ]);
    });

    const opacity = screen.getByLabelText(/Opacity/);
    fireEvent.change(opacity, { target: { value: '30' } });
    await waitFor(() => {
      expect(map.paint.get('owm-overlay:raster-opacity')).toBe(0.3);
    });

    expect(screen.getAllByText(/Weather data © OpenWeather/).length).toBeGreaterThan(0);
  });

  it('refetches the overlay manifest after enabling so the badge cannot stay UNKNOWN', async () => {
    let manifestCalls = 0;
    mockApi({
      manifest: () => {
        manifestCalls += 1;
        return manifestCalls === 1
          ? json(
              manifest(
                {},
                {
                  state: 'UNKNOWN',
                  last_success_at: null,
                  last_error_at: null,
                },
              ),
            )
          : json(
              manifest(
                {},
                {
                  state: 'OK',
                  last_success_at: '2026-12-06T09:10:00Z',
                },
              ),
            );
      },
    });
    renderPage();

    await waitForMap();
    await openOverlayDisclosure();
    const overlayToggle = await screen.findByRole('checkbox', {
      name: 'Weather raster overlay',
    });
    await waitFor(() => expect(overlayToggle).toBeEnabled());

    const overlayPanel = screen.getByRole('region', { name: 'Weather overlay' });
    expect(within(overlayPanel).getByText('UNKNOWN')).toBeVisible();

    await userEvent.click(overlayToggle);

    await waitFor(() => expect(manifestCalls).toBeGreaterThanOrEqual(2));
    await waitFor(() =>
      expect(within(overlayPanel).getByText('FRESH')).toBeVisible(),
    );
  });

  it('attributes raster tile errors to the overlay, not to the base map', async () => {
    mockApi();
    renderPage();

    const map = await waitForMap();
    await openOverlayDisclosure();
    const overlayToggle = await screen.findByRole('checkbox', {
      name: 'Weather raster overlay',
    });
    await waitFor(() => expect(overlayToggle).toBeEnabled());
    await userEvent.click(overlayToggle);
    await waitFor(() => {
      expect(map.sources.get('owm-overlay-source')).toBeDefined();
    });

    const errorHandler = map.handlers.get('error')?.[0];
    expect(errorHandler).toBeDefined();
    act(() => {
      errorHandler?.({
        error: {
          url: 'http://127.0.0.1:5173/api/v1/map-tiles/owm/precipitation_new/13/1/1.png',
          message: '422 Unprocessable Entity',
        },
      });
    });

    expect(await screen.findByText(/Overlay tiles failed/i)).toBeVisible();
    expect(screen.getByText(/overlay was hidden after a tile request failed/i)).toBeVisible();
    expect(overlayToggle).not.toBeChecked();
    expect(screen.queryByText(/Some base-map tiles failed to load/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Map canvas failed/i)).not.toBeInTheDocument();
    expect(screen.getByTestId('map-canvas-frame')).toBeVisible();
  });

  it('shows an explicit overlay state when the provider is unavailable, and keeps the list complete', async () => {
    mockApi({
      manifest: () =>
        json(manifest({}, { configured: false, state: 'UNKNOWN', layers: [] })),
    });
    renderPage();

    const map = await waitForMap();
    await openOverlayDisclosure();
    const overlayToggle = await screen.findByRole('checkbox', {
      name: 'Weather raster overlay',
    });
    expect(await screen.findByText('Overlay not available')).toBeVisible();
    expect(overlayToggle).toBeDisabled();
    expect(screen.getAllByText('UNKNOWN').length).toBeGreaterThan(0);
    expect(map.sources.get('owm-overlay-source')).toBeUndefined();

    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    await waitFor(() => {
      expect(document.querySelectorAll('[data-feature-id]')).toHaveLength(4);
    });
    expect(map.layers.has('warnings-fill')).toBe(true);
    // The region polygon is never drawn; it only fits the camera.
    expect(map.layers.has('region-fill')).toBe(false);
  });

  it('keeps an all-UNKNOWN point feed from turning the alert zones into PARTIAL', async () => {
    mockApi({
      points: () =>
        json(
          POINTS.map((point) => ({
            ...point,
            freshness: 'UNKNOWN',
            data_state: 'NO_DATA',
            provider: null,
            last_fetched_at: null,
          })),
        ),
      alerts: () =>
        json(
          alertsResponse({
            count: 1,
            items: [internalAlert({ id: 'alert-unknown-feed', point_id: POINT_1 })],
          }),
        ),
    });
    renderPage();

    await waitForMap();

    const layers = await screen.findByRole('region', {
      name: 'Map layers and legend',
    });
    await waitFor(() => {
      expect(within(layers).getAllByText('UNKNOWN').length).toBeGreaterThan(0);
    });
    expect(within(layers).queryByText('PARTIAL')).not.toBeInTheDocument();
    // The alert zone still holds its recorded severity class; the point feed
    // being UNKNOWN is not silently upgraded and not drawn as a point.
    const alerts = (await waitForMap()).sources.get('alerts-source')?.data?.features ?? [];
    expect(alerts).toHaveLength(1);
    expect((alerts[0]!.geometry as { type: string }).type).toBe('Polygon');
  });

  it('treats a malformed forecast with no points as UNKNOWN, not 0 of 0', async () => {
    mockApi({
      forecast: (at) => ({
        region_id: REGION_ID,
        mode: 'LIVE',
        at,
        target_time: '2026-12-07T10:00:00+00:00',
        latest_fetched_at: null,
        data_state: 'PRESENT',
        freshness: 'FRESH',
        points: [],
      }),
      workspace: () =>
        json({
          generated_at: '2026-12-07T10:00:00Z',
          mode: 'LIVE',
          region: { id: REGION_ID, code: REGION.code, name: REGION.name },
          window: 'now',
          as_of: '2026-12-07T10:00:00Z',
          impactful_alerts: [],
          open_cases: [],
          awaiting_approval: 0,
          hidden: { advisory_count: 0, context_count: 0, unknown_count: 0 },
          windows: { active_now: 0, next_24h: 0, next_72h: 0, all: 0 },
          freshness: { generated_at: '2026-12-07T10:00:00Z', providers: [] },
          orders: [],
        }),
    });
    renderPage();

    await waitForMap();

    await waitFor(() => {
      expect(screen.getAllByText('UNKNOWN').length).toBeGreaterThan(0);
    });
    expect(screen.queryByText(/0 of 0 point/i)).not.toBeInTheDocument();
    // D-82: the single health label (header, because no shell strip renders in
    // this test) stays UNKNOWN, never Actual.
    expect(screen.getByTitle(/Integration health: UNKNOWN/)).toBeVisible();
    expect(screen.queryByTitle('Integration health: Actual')).not.toBeInTheDocument();
  });

  it('renders missing case confidence as UNKNOWN instead of 0%', async () => {
    const base = makeCase();
    mockApi({
      cases: () =>
        json({
          region: { id: REGION_ID, code: REGION.code, name: REGION.name },
          count: 1,
          items: [
            {
              ...base,
              confidence: undefined,
              priority_components: {
                ...base.priority_components,
                score_state: 'PARTIAL',
                score: 55,
                confidence: undefined,
              },
            },
          ],
        }),
    });
    renderPage();

    await waitForMap();
    await userEvent.click(screen.getByRole('button', { name: 'List' }));

    const table = await screen.findByRole('table', {
      name: new RegExp(`Accessible list alternative for ${REGION.name}`, 'i'),
    });
    expect(within(table).getByText(/Confidence UNKNOWN/)).toBeVisible();
    expect(within(table).queryByText(/0% confidence/)).not.toBeInTheDocument();
  });

  it('does not claim FRESH when official-warning coverage failed', async () => {
    mockApi({
      warnings: () =>
        json(
          warningsResponse({
            coverage_state: 'FAILED',
            coverage_banner: 'Provider failed; no last-good records.',
            warnings: [],
          }),
        ),
    });
    renderPage();

    await waitForMap();

    // T1-60: the header no longer renders a warning-coverage pill. The whole
    // screen's single health label is the page-level integration health.
    expect(screen.getByTitle('Integration health: ERROR')).toBeVisible();
    expect(screen.queryByTitle('Integration health: Actual')).not.toBeInTheDocument();

    // The surviving FAILED carriers are the legend layer state and its note.
    const legend = await screen.findByRole('region', {
      name: 'Map layers and legend',
    });
    const warningsItem = within(legend).getByTestId('legend-officialWarnings');
    expect(within(warningsItem).getAllByText('FAILED').length).toBeGreaterThan(0);
    // Exactly one FeedStatusBadge remains: the legend's, not a header pill.
    expect(screen.getAllByTitle(/The provider failed/)).toHaveLength(1);
  });

  it('treats declared warning coverage gaps as PARTIAL in the legend even when the feed says FRESH', async () => {
    mockApi({
      warnings: () =>
        json(
          warningsResponse({
            coverage_state: 'OK',
            gaps: [
              {
                country: 'Peru',
                provider: 'inmet',
                status: 'UNKNOWN',
                reason: 'No machine-readable feed was found.',
                banner: 'Peru coverage gap.',
              },
            ],
          }),
        ),
    });
    renderPage();

    await waitForMap();

    // D-83: a FRESH feed with declared gaps is PARTIAL everywhere.
    const legend = await screen.findByRole('region', {
      name: 'Map layers and legend',
    });
    const warningsItem = within(legend).getByTestId('legend-officialWarnings');
    expect(within(warningsItem).getByText('PARTIAL')).toBeVisible();
    expect(within(warningsItem).queryByText('FRESH')).not.toBeInTheDocument();
    fireEvent.focus(warningsItem);
    const tooltip = await within(legend).findByRole('tooltip');
    expect(tooltip).toHaveTextContent(/1 coverage gap/);
  });

  it('exposes landmarks, legend labels with tooltip detail and table semantics', async () => {
    mockApi();
    renderPage();

    await waitForMap();

    expect(
      screen.getByRole('heading', { level: 1, name: 'Workspace' }),
    ).toBeVisible();
    // D-78: the forecast-horizon selector is gone from the workspace.
    expect(
      screen.queryByRole('region', { name: 'Time selector' }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('group', { name: 'Forecast time' }),
    ).not.toBeInTheDocument();

    for (const layer of ['Official warnings', 'Internal alerts', '^Cases']) {
      expect(
        screen.getByRole('button', { name: new RegExp(layer) }),
      ).toHaveAttribute('aria-pressed', 'true');
    }
    // Removed layers are gone, not hidden behind a default-off toggle.
    for (const removed of [
      'Region geometry',
      'Monitoring points',
      'Species presence',
      'Contractor coverage',
    ]) {
      expect(
        screen.queryByRole('button', { name: new RegExp(removed) }),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('checkbox', { name: new RegExp(removed) }),
      ).not.toBeInTheDocument();
    }
    // The legend explains the zone/point distinction in a tooltip that opens
    // on keyboard focus, not behind a click.
    const legend = screen.getByRole('region', {
      name: 'Map layers and legend',
    });
    const warningsItem = within(legend).getByRole('button', {
      name: /Official warnings/,
    });
    fireEvent.focus(warningsItem);
    const tooltip = await within(legend).findByRole('tooltip');
    expect(tooltip).toHaveTextContent(/A provider warning area is a zone/i);
    expect(tooltip).toHaveTextContent(
      /never a measured area and never an observed extent/i,
    );
    expect(tooltip).toHaveTextContent(/Severity colour is supplementary/i);

    // The table is toggled from the map panel and remains the complete view.
    const listButton = screen.getByRole('button', { name: 'List' });
    expect(listButton).toHaveAttribute('aria-pressed', 'false');
    await userEvent.click(listButton);
    expect(listButton).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('map-canvas')).not.toBeVisible();

    const table = await screen.findByRole('table', {
      name: new RegExp(`Accessible list alternative for ${REGION.name}`, 'i'),
    });
    for (const header of within(table).getAllByRole('columnheader')) {
      expect(header).toHaveAttribute('scope', 'col');
    }
    expect(within(table).getByText('Freshness')).toBeVisible();
    expect(within(table).getByText('Severity')).toBeVisible();
    expect(table).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Map' }));
    expect(screen.getByTestId('map-canvas')).toBeVisible();
  });

  it('draws a point-only provider warning as an approximate zone ring and never as AREA UNKNOWN', async () => {
    const pointWarning = warning({
      id: 'point-warning-1',
      headline: 'Earthquake point location',
      area_geojson: { type: 'Point', coordinates: [-66.243, 7.036] },
      geometry_type: 'Point',
      region_id: REGION_ID,
      partial: false,
      stale: false,
      expiry_unknown: false,
    });
    mockApi({
      warnings: () => json(warningsResponse({ warnings: [pointWarning] })),
    });
    renderPage();

    const map = await waitForMap();
    await waitFor(() => {
      expect(map.sources.get('warnings-source')?.data).toBeDefined();
    });

    // Two polygon styles: provider geometry solid, approximate ring dashed.
    expect(map.layers.has('warnings-ring-outline')).toBe(true);
    expect(map.layers.get('warnings-ring-outline')?.filter).toEqual([
      'all',
      ['==', ['geometry-type'], 'Polygon'],
      ['==', ['get', 'approx_zone'], true],
    ]);
    expect(map.layers.get('warnings-area-unknown')?.filter).toEqual([
      'all',
      ['==', ['geometry-type'], 'Point'],
      ['==', ['get', 'area_unknown'], true],
    ]);
    // No circle marker layer for a provider point: cases are the only points.
    expect(map.layers.has('warnings-point')).toBe(false);

    const source = map.sources.get('warnings-source')!.data as {
      features: Array<{
        id: string;
        geometry: { type: string; coordinates?: unknown };
        properties: Record<string, unknown>;
      }>;
    };
    const feature = source.features.find(
      (candidate) => candidate.id === 'warning-point-warning-1',
    );
    expect(feature).toBeDefined();
    // A polygon ring around the point, never a point marker and never a
    // fabricated provider polygon.
    expect(feature!.geometry.type).toBe('Polygon');
    expect(feature!.properties.area_unknown).toBe(false);
    expect(feature!.properties.approx_zone).toBe(true);
    const ring = (feature!.geometry.coordinates as number[][][])[0]!;
    expect(ring).toHaveLength(15);
    expect(ring[0]).toEqual(ring[14]);
    expect(ring[0]![0]).toBeGreaterThan(-66.243);
    expect(ring[0]![1]).toBeCloseTo(7.036, 5);

    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    expect(screen.getByText('Official warning (approximate zone)')).toBeVisible();
    expect(
      screen.getByText(/approximate 15 km zone ring/),
    ).toBeVisible();
    expect(
      screen.queryByText('Official warning (AREA UNKNOWN)'),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/marked AREA UNKNOWN/)).not.toBeInTheDocument();
  });

  it('shows a distinct global overlay count so zero regional rows are never an all-clear', async () => {
    mockApi({
      warnings: () =>
        json(
          warningsResponse({
            warnings: [],
            overlay: warningOverlay(),
          }),
        ),
    });
    renderPage();

    const map = await waitForMap();
    await waitFor(() => {
      expect(map.sources.get('warnings-source')?.data).toBeDefined();
    });

    // The unassigned, placed overlay event is a global feature; the two
    // unplaced events stay a count only and are never drawn.
    const source = map.sources.get('warnings-source')!.data as {
      features: Array<{ id: string; properties: Record<string, unknown> }>;
    };
    const overlayFeatures = source.features.filter(
      (feature) => feature.properties.is_global_overlay === true,
    );
    expect(overlayFeatures).toHaveLength(1);
    expect(overlayFeatures[0]!.id).toBe('overlay-overlay-event-1');
    expect(overlayFeatures[0]!.properties.area_unknown).toBe(false);

    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    expect(
      screen.getByText('Global disaster overlay (unassigned)'),
    ).toBeVisible();

    const countLine = await screen.findByTestId('global-overlay-count');
    expect(within(countLine).getByText(/gdacs/)).toBeVisible();
    expect(within(countLine).getByText(/4 overlay event\(s\) in this mode/)).toBeVisible();
    expect(within(countLine).getByText(/0 assigned to/)).toBeVisible();
    expect(within(countLine).getByText(/2 unassigned with a location/)).toBeVisible();
    expect(within(countLine).getByText(/2 unassigned with no location/)).toBeVisible();
    // B1/D-79: truncation is state, not explanation. The marker stays on the
    // counts line and is visible without opening any tip; only the "counts
    // still cover every event" clause is behind the `?`.
    expect(
      within(countLine).getByText(/drawn global list is truncated at the server cap/i),
    ).toBeVisible();
    const truncationHelp = within(countLine).getByRole('button', {
      name: 'About Global disaster overlay',
    });
    expect(truncationHelp).toHaveAttribute('aria-expanded', 'false');
    expect(
      within(countLine).queryByText(/counts still cover every event/i),
    ).not.toBeInTheDocument();
    await userEvent.click(truncationHelp);
    expect(truncationHelp).toHaveAttribute('aria-expanded', 'true');
    expect(
      within(countLine).getByText(/counts still cover every event/i),
    ).toBeVisible();
    expect(
      within(countLine).getByText(/absence of data is not an all-clear/),
    ).toBeVisible();
    expect(
      within(countLine).getByText(
        /warning list is empty, but 4 global overlay event\(s\) exist\. This is not an all-clear\./,
      ),
    ).toBeVisible();
    // The AREA UNKNOWN note keeps its own meaning: it is not about overlays.
    expect(
      screen.queryByText(/official warning\(s\) have no area geometry/),
    ).not.toBeInTheDocument();
  });

  it('opens the quick-open dialog from a warning row action', async () => {
    mockApi({
      warnings: () =>
        json(
          warningsResponse({
            warnings: [
              warning({
                id: 'point-warning-2',
                headline: 'Point event in scope',
                alert_type: 'Earthquake',
                area_geojson: { type: 'Point', coordinates: [-66.243, 7.036] },
                region_id: REGION_ID,
                partial: false,
                stale: false,
              }),
            ],
          }),
        ),
    });
    renderPage();

    await waitForMap();
    await userEvent.click(screen.getByRole('button', { name: 'List' }));

    const action = await screen.findByRole('button', {
      name: 'Open case from Point event in scope',
    });
    await userEvent.click(action);

    const dialog = await screen.findByRole('dialog', {
      name: 'Open a manual case from this event',
    });
    expect(dialog).toBeVisible();
    await userEvent.click(
      within(dialog).getByRole('button', { name: 'About Open a manual case' }),
    );
    expect(
      within(dialog).getByText(
        /linked as official context only.*does not set priority, eligibility or compliance/i,
      ),
    ).toBeVisible();

    const reason = within(dialog).getByLabelText(/^Reason/) as HTMLTextAreaElement;
    expect(reason.value).toBe('Earthquake: Point event in scope');

    // The assignment is prefilled and not editable.
    const region = within(dialog).getByLabelText(/^Region/) as HTMLInputElement;
    expect(region).toHaveAttribute('readonly');
    expect(region.value).toBe(REGION.name);

    // N4: the open disclosure consumes the first Escape; the dialog closes on
    // the second. Escape still returns focus to the inspector action after.
    await userEvent.keyboard('{Escape}');
    expect(
      within(dialog).getByRole('button', { name: 'About Open a manual case' }),
    ).toHaveAttribute('aria-expanded', 'false');
    expect(dialog).toBeVisible();
    await userEvent.keyboard('{Escape}');
    await waitFor(() => {
      expect(
        screen.queryByRole('dialog', {
          name: 'Open a manual case from this event',
        }),
      ).not.toBeInTheDocument();
    });
  });

  it('selects a marker on click into the inspector and allows opening a case', async () => {
    mockApi({
      warnings: () =>
        json(
          warningsResponse({
            warnings: [
              warning({
                id: 'marker-warning-1',
                headline: 'Marker event',
                area_geojson: { type: 'Point', coordinates: [-66.243, 7.036] },
                region_id: REGION_ID,
                partial: false,
                stale: false,
              }),
            ],
          }),
        ),
    });
    renderPage();

    const map = await waitForMap();
    await waitFor(() => {
      expect(map.sources.get('warnings-source')?.data).toBeDefined();
    });

    const clickHandler = map.handlers.get('click')?.[0];
    expect(clickHandler).toBeDefined();
    (
      map as unknown as {
        queryHits: Array<{ properties?: Record<string, unknown> }>;
      }
    ).queryHits = [{ properties: { id: 'warning-marker-warning-1' } }];

    act(() => {
      clickHandler?.({ point: { x: 10, y: 10 } });
    });

    const inspector = await screen.findByRole('region', {
      name: 'Selected feature inspector',
    });
    expect(within(inspector).getByText('Marker event')).toBeVisible();
    expect(map.flyToCalls).toHaveLength(1);
    expect(map.flyToCalls[0]!.center).toEqual([-66.243, 7.036]);

    await userEvent.click(
      within(inspector).getByRole('button', { name: 'Open case' }),
    );

    const dialog = await screen.findByRole('dialog', {
      name: 'Open a manual case from this event',
    });
    expect(within(dialog).getByText('Marker event')).toBeVisible();
  });

  it('deep-links via ?focus=alert-..., marks GeoJSON selected, and lets a viewer inspect without Open case', async () => {
    mockApi({
      alerts: () =>
        json(
          alertsResponse({
            count: 1,
            items: [internalAlert({ id: 'deep-alert-1', point_id: POINT_1 })],
          }),
        ),
    });
    renderPage(`/r/${REGION.code}/map?focus=alert-deep-alert-1`, ['viewer']);

    const map = await waitForMap();
    const inspector = await screen.findByRole('region', {
      name: 'Selected feature inspector',
    });
    expect(
      within(inspector).getByText('Gust threshold exceeded at Manaus yard'),
    ).toBeVisible();
    expect(within(inspector).getByText(/rule-gust-01/)).toBeVisible();
    expect(within(inspector).getByText(/30\.4 °C/)).toBeVisible();
    expect(
      within(inspector).queryByRole('button', { name: 'Open case' }),
    ).not.toBeInTheDocument();

    await waitFor(() => {
      expect(map.flyToCalls.some((c) => c.center?.[0] === -60.0)).toBe(true);
      const alertFeature = map.sources
        .get('alerts-source')
        ?.data?.features?.find((f) => f.id === 'alert-deep-alert-1');
      expect(alertFeature?.properties?.selected).toBe(true);
    });
  });

  it('steps through alarms with Prev/Next and Locate in the table', async () => {
    mockApi({
      alerts: () =>
        json(
          alertsResponse({
            count: 1,
            items: [internalAlert({ id: 'step-alert-1', point_id: POINT_1 })],
          }),
        ),
    });
    renderPage();

    const map = await waitForMap();
    await screen.findByRole('button', { name: 'Next alarm' });

    await userEvent.click(screen.getByRole('button', { name: 'Next alarm' }));
    const inspector = await screen.findByRole('region', {
      name: 'Selected feature inspector',
    });
    expect(
      within(inspector).getByText('Flood warning with a provider area'),
    ).toBeVisible();

    await userEvent.click(screen.getByRole('button', { name: 'Next alarm' }));
    expect(
      within(inspector).getByText('Flood warning without provider geometry'),
    ).toBeVisible();

    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    await userEvent.click(
      screen.getByRole('button', {
        name: 'Locate Gust threshold exceeded at Manaus yard on map',
      }),
    );
    expect(
      within(inspector).getByText('Gust threshold exceeded at Manaus yard'),
    ).toBeVisible();
    expect(map.flyToCalls.some((c) => c.center?.[0] === -60.0)).toBe(true);
  });

  it('tracks version updates on refresh when Follow is active', async () => {
    let version = 1;
    mockApi({
      warnings: () =>
        json(
          warningsResponse({
            warnings: [
              warning({
                id: 'follow-warning-1',
                headline: 'Tracked flood warning',
                latest_version: version,
                status: version === 1 ? 'ACTIVE' : 'UPDATED',
              }),
            ],
          }),
        ),
    });
    renderPage(`/r/${REGION.code}/map?focus=warning-follow-warning-1`);

    await waitForMap();
    const followBar = await screen.findByRole('region', {
      name: 'Alarm follow controls',
    });

    const followButton = within(followBar).getByRole('button', { name: 'Follow' });
    await userEvent.click(followButton);
    expect(followButton).toHaveAttribute('aria-pressed', 'true');

    version = 2;
    await userEvent.click(
      within(followBar).getByRole('button', { name: 'Refresh' }),
    );

    const inspector = await screen.findByRole('region', {
      name: 'Selected feature inspector',
    });
    expect(
      await within(inspector).findByText(/Followed alarm updated/i),
    ).toBeVisible();
  });

  it('uses a ±12px click hitbox prioritizing alert zones over warning areas, and keeps inspector open on refresh', async () => {
    let alertsDeferred: ((resp: Response) => void) | null = null;
    let alertCalls = 0;

    mockApi({
      alerts: () => {
        alertCalls += 1;
        if (alertCalls === 1) {
          return json(
            alertsResponse({
              count: 2,
              items: [
                internalAlert({
                  id: 'low-alert',
                  point_id: POINT_2,
                  severity: 'Minor',
                  headline: 'Minor watch alert',
                }),
                internalAlert({
                  id: 'extreme-alert',
                  point_id: POINT_1,
                  severity: 'Extreme',
                  headline: 'Extreme priority alert',
                }),
              ],
            }),
          );
        }
        return new Promise<Response>((resolve) => {
          alertsDeferred = resolve;
        });
      },
      warnings: () => json(warningsResponse({ warnings: [] })),
    });

    renderPage();
    const map = await waitForMap();
    await waitFor(() => {
      expect(map.sources.get('alerts-source')?.data).toBeDefined();
    });

    // Internal alerts are zone polygons, never point markers.
    const zoneFeatures = map.sources.get('alerts-source')?.data?.features ?? [];
    expect(zoneFeatures).toHaveLength(2);
    for (const zoneFeature of zoneFeatures) {
      expect(
        (zoneFeature as unknown as { geometry: { type: string } }).geometry.type,
      ).toBe('Polygon');
    }
    expect(map.layers.has('internal-alert-zone-fill')).toBe(true);
    expect(map.layers.has('internal-alert-zone-outline')).toBe(true);

    // Stepping Next alarm starts at highest severity (EXTREME) before LOW.
    await userEvent.click(screen.getByRole('button', { name: 'Next alarm' }));
    const inspector = await screen.findByRole('region', {
      name: 'Selected feature inspector',
    });
    expect(within(inspector).getByText('Extreme priority alert')).toBeVisible();

    // Clicking uses a ±12px query bbox and selects the alert zone over a
    // background warning polygon.
    const clickHandler = map.handlers.get('click')?.[0];
    expect(clickHandler).toBeDefined();
    map.queryCalls.length = 0;
    (
      map as unknown as {
        queryHits: Array<{ layer?: { id?: string }; properties?: Record<string, unknown> }>;
      }
    ).queryHits = [
      { layer: { id: 'warnings-fill' }, properties: { id: 'warning-w1' } },
      { layer: { id: 'internal-alert-zone-fill' }, properties: { id: 'alert-low-alert' } },
    ];
    act(() => {
      clickHandler?.({ point: { x: 100, y: 200 } });
    });
    expect(map.queryCalls[0]?.target).toEqual([
      [88, 188],
      [112, 212],
    ]);
    expect(within(inspector).getByText('Minor watch alert')).toBeVisible();

    // Background refresh keeps FeatureInspector mounted while request is in flight.
    const followBar = screen.getByRole('region', { name: 'Alarm follow controls' });
    await userEvent.click(within(followBar).getByRole('button', { name: 'Refresh' }));
    expect(
      screen.getByRole('region', { name: 'Selected feature inspector' }),
    ).toBeVisible();
    expect(within(inspector).getByText('Minor watch alert')).toBeVisible();

    await act(async () => {
      alertsDeferred?.(
        json(
          alertsResponse({
            count: 2,
            items: [
              internalAlert({
                id: 'low-alert',
                point_id: POINT_2,
                severity: 'Minor',
                headline: 'Minor watch alert',
              }),
              internalAlert({
                id: 'extreme-alert',
                point_id: POINT_1,
                severity: 'Extreme',
                headline: 'Extreme priority alert',
              }),
            ],
          }),
        ),
      );
    });
  });

  it('embeds AlertDetailPanel with a single case action and skips alert-detail fetches for global overlays', async () => {
    const requestedUrls: string[] = [];
    const baseFetch = mockApi({
      alerts: () =>
        json(
          alertsResponse({
            count: 1,
            items: [internalAlert({ id: 'embedded-alert-1', point_id: POINT_1 })],
          }),
        ),
      warnings: () =>
        json(
          warningsResponse({
            warnings: [],
            overlay: warningOverlay(),
          }),
        ),
    });
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        requestedUrls.push(url);
        if (url.includes(`/regions/${REGION_ID}/alerts/embedded-alert-1`)) {
          return json({
            generated_at: '2026-12-07T10:00:00Z',
            mode: 'LIVE',
            region: { id: REGION_ID, code: REGION.code, name: REGION.name },
            alert: {
              ...internalAlert({ id: 'embedded-alert-1', point_id: POINT_1 }),
              alert_kind: 'INTERNAL',
              source: 'open-meteo',
              category: null,
              area_geojson: null,
              geometry_type: null,
              region_id: REGION_ID,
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
                weather_evidence: null,
                candidate_species: [],
                linked_case: null,
                context_only: false,
                presence_known: true,
                excluded_unknown_presence: 0,
                excluded_unknown_susceptibility: 0,
                basis: ['THRESHOLD:v3'],
                note: 'No matching species.',
              },
            },
          });
        }
        return baseFetch(input);
      }),
    );

    renderPage(`/r/${REGION.code}/map?focus=alert-embedded-alert-1`);
    await waitForMap();

    const inspector = await screen.findByRole('region', {
      name: 'Selected feature inspector',
    });
    expect(
      await within(inspector).findByRole('region', { name: 'Alert detail' }),
    ).toBeVisible();
    // Single case action: embedded Create case replaces legacy Open case.
    expect(
      within(inspector).getByRole('button', { name: 'Create case' }),
    ).toBeVisible();
    expect(
      within(inspector).queryByRole('button', { name: 'Open case' }),
    ).not.toBeInTheDocument();

    // Selecting an unassigned global overlay event never fetches /alerts/{id}.
    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    await userEvent.click(
      await screen.findByRole('button', {
        name: 'Locate Earthquake outside every operational region on map',
      }),
    );
    expect(
      within(inspector).getByText('Earthquake outside every operational region'),
    ).toBeVisible();
    expect(
      requestedUrls.some((url) => url.includes('/alerts/overlay-event-1')),
    ).toBe(false);
    expect(
      within(inspector).getByRole('button', { name: 'Open case' }),
    ).toBeVisible();
  });

  it('draws an active case on its representative point and opens the existing popup', async () => {
    mockApi({
      workspace: () =>
        json(workspaceWithCases([workspaceCase('case-pointed')])),
      cases: (url) =>
        url.includes('status=FAILED')
          ? json({ items: [] })
          : json({
              region: { id: REGION_ID, code: REGION.code, name: REGION.name },
              count: 1,
              items: [
                makeCase({
                  id: 'case-pointed',
                  reference: 'AMZ-UNK-0007',
                  point: {
                    id: 'point-case-1',
                    name: 'Manaus yard',
                    lat: -3.1,
                    lon: -60,
                  },
                }),
              ],
            }),
    });
    renderPage(`/r/${REGION.code}/map?focus=case-case-pointed`);

    const map = await waitForMap();
    await waitFor(() => {
      const features = map.sources.get('cases-source')?.data?.features ?? [];
      expect(features).toHaveLength(1);
    });
    const feature = map.sources.get('cases-source')!.data!.features![0]!;
    expect(feature.geometry).toEqual({
      type: 'Point',
      coordinates: [-60, -3.1],
    });
    expect(feature.properties?.location_unknown).toBe(false);

    const inspector = await screen.findByRole('region', {
      name: 'Selected feature inspector',
    });
    expect(
      within(inspector).getByText(/Representative point Manaus yard at 3.100°S, 60.000°W/),
    ).toBeVisible();
    expect(
      within(inspector).queryByText(/LOCATION UNKNOWN/),
    ).not.toBeInTheDocument();
    // A case point never gains a monitoring-point popup or weather chrome.
    expect(
      within(inspector).queryByText(/Sampled-location forecast evidence/),
    ).not.toBeInTheDocument();
  });

  it('labels a null case point as LOCATION UNKNOWN — centroid fallback', async () => {
    mockApi({
      workspace: () =>
        json(workspaceWithCases([workspaceCase('case-fallback')])),
      cases: (url) =>
        url.includes('status=FAILED')
          ? json({ items: [] })
          : json({
              region: { id: REGION_ID, code: REGION.code, name: REGION.name },
              count: 1,
              items: [makeCase({ id: 'case-fallback', point: null })],
            }),
    });
    renderPage(`/r/${REGION.code}/map?focus=case-case-fallback`);

    const map = await waitForMap();
    await waitFor(() => {
      const feature = (map.sources.get('cases-source')?.data?.features ?? [])[0];
      expect(feature).toBeDefined();
      expect(feature!.properties?.location_unknown).toBe(true);
    });

    const inspector = await screen.findByRole('region', {
      name: 'Selected feature inspector',
    });
    expect(
      within(inspector).getByText(/LOCATION UNKNOWN — centroid fallback/),
    ).toBeVisible();
    expect(
      within(inspector).getByText(/not a real case location/),
    ).toBeVisible();
    // The table note carries the same warning, so map and list cannot disagree.
    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    expect(
      screen.getAllByText(/LOCATION UNKNOWN — centroid fallback/).length,
    ).toBeGreaterThan(0);
  });

  it('uses the workspace representative point when the case-list read fails', async () => {
    mockApi({
      workspace: () =>
        json(
          workspaceWithCases([
            workspaceCase('case-workspace-point', {
              point: {
                id: 'point-workspace',
                name: 'Rio Negro station',
                lat: -2.5,
                lon: -61.2,
              },
            }),
          ]),
        ),
      cases: () =>
        json({ code: 'CASE_FEED_DOWN', message: 'case feed down' }, 500),
    });
    renderPage();
    const map = await waitForMap();

    await waitFor(() => {
      const feature = (map.sources.get('cases-source')?.data?.features ?? [])[0];
      expect(feature?.geometry).toEqual({
        type: 'Point',
        coordinates: [-61.2, -2.5],
      });
      expect(feature?.properties?.location_unknown).toBe(false);
    });
    // The failed point read is still stated even though the workspace point
    // means no fallback was needed.
    expect(await screen.findByTestId('case-point-read-failed')).toBeVisible();
  });

  it('states a failed point read instead of treating it as "no point"', async () => {
    mockApi({
      workspace: () =>
        json(workspaceWithCases([workspaceCase('case-workspace-only')])),
      cases: () =>
        json({ code: 'CASE_FEED_DOWN', message: 'case feed down' }, 500),
    });
    renderPage();
    await waitForMap();

    const failure = await screen.findByTestId('case-point-read-failed');
    expect(failure).toHaveTextContent(/FAILED/);
    expect(failure).toHaveTextContent(/LOCATION UNKNOWN — centroid fallback/);
    expect(failure).toHaveTextContent(/not "no point"/);

    // The active case still draws from the workspace projection.
    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    await waitFor(() => {
      expect(
        document.querySelector('[data-feature-id="case-case-workspace-only"]'),
      ).not.toBeNull();
    });
    expect(
      screen.getByText(/the case-point read failed, so this is UNKNOWN, not "no point"/),
    ).toBeVisible();
  });

  it('fetches FAILED + CLOSED only after the historical layer is toggled on', async () => {
    const caseRequests: string[] = [];
    mockApi({
      workspace: () =>
        json(workspaceWithCases([workspaceCase('case-active')])),
      cases: (url) => {
        caseRequests.push(url);
        if (url.includes('status=FAILED')) {
          return json({
            region: { id: REGION_ID, code: REGION.code, name: REGION.name },
            count: 2,
            items: [
              // The same active id is deliberately returned here: the
              // historical layer must never draw a case twice.
              makeCase({
                id: 'case-active',
                reference: 'AMZ-UNK-0007',
                status: 'CLOSED',
                outcome: 'SUCCESS',
              }),
              makeCase({
                id: 'case-hist',
                reference: 'AMZ-MAH-0009',
                status: 'CLOSED',
                outcome: 'SUCCESS',
                acquired_volume_m3: 10,
              }),
            ],
          });
        }
        return json({
          region: { id: REGION_ID, code: REGION.code, name: REGION.name },
          count: 1,
          items: [
            makeCase({
              id: 'case-active',
              reference: 'AMZ-UNK-0007',
              point: {
                id: 'point-active',
                name: 'Manaus yard',
                lat: -3.1,
                lon: -60,
              },
            }),
          ],
        });
      },
    });
    renderPage();
    const map = await waitForMap();

    // Off by default: no FAILED/CLOSED read at all, not even a count probe.
    expect(caseRequests.some((url) => url.includes('status=FAILED'))).toBe(false);
    const activeCasesCountBefore = screen.getByTestId('legend-count-cases');
    const activeCasesTextBefore = activeCasesCountBefore.textContent;
    const warningCountBefore = screen.getByTestId(
      'legend-count-officialWarnings',
    ).textContent;

    const historicalToggle = screen.getByTestId('legend-historicalCases');
    expect(historicalToggle).toHaveAttribute('aria-pressed', 'false');
    await userEvent.click(historicalToggle);
    await waitFor(() => expect(historicalToggle).toHaveAttribute('aria-pressed', 'true'));

    const historicalRequests = caseRequests.filter((url) =>
      url.includes('status=FAILED'),
    );
    expect(historicalRequests).toHaveLength(1);
    const request = new URL(historicalRequests[0]!, 'http://localhost');
    expect(request.searchParams.getAll('status')).toEqual(['FAILED', 'CLOSED']);
    expect(request.searchParams.get('mode')).toBe('LIVE');

    // Its own count, state and label; the active counts never moved.
    await waitFor(() =>
      expect(screen.getByTestId('legend-count-historicalCases')).toHaveTextContent(
        '1',
      ),
    );
    expect(screen.getByTestId('legend-count-cases').textContent).toBe(
      activeCasesTextBefore,
    );
    expect(
      screen.getByTestId('legend-count-officialWarnings').textContent,
    ).toBe(warningCountBefore);
    expect(screen.getAllByText('Historical — failed / closed').length).toBeGreaterThan(0);

    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    await waitFor(() => {
      expect(
        document.querySelectorAll('[data-layer="historicalCases"]'),
      ).toHaveLength(1);
    });
    expect(
      document.querySelectorAll('[data-layer="cases"]'),
    ).toHaveLength(1);
    expect(screen.getByText(/Historical layer ON/)).toBeVisible();
    expect(screen.getByText('AMZ-MAH-0009')).toBeVisible();

    // The historical popup shows stored status + derived outcome and is never
    // presented as active.
    await userEvent.click(
      screen.getByRole('button', { name: 'Locate AMZ-MAH-0009 on map' }),
    );
    const inspector = await screen.findByRole('region', {
      name: 'Selected feature inspector',
    });
    expect(
      within(inspector).getByText('Historical — failed / closed'),
    ).toBeVisible();
    expect(
      within(inspector).getByText(/stored status/),
    ).toHaveTextContent(/CLOSED/);
    expect(within(inspector).getByText(/derived outcome/)).toHaveTextContent(
      /SUCCESS/,
    );
    expect(
      within(inspector).getByText(/not an active case/),
    ).toBeVisible();

    // Toggling off ignores/clears the rows and sends no extra read.
    const requestsBeforeOff = caseRequests.length;
    await userEvent.click(historicalToggle);
    await waitFor(() =>
      expect(historicalToggle).toHaveAttribute('aria-pressed', 'false'),
    );
    await waitFor(() => {
      expect(
        document.querySelectorAll('[data-layer="historicalCases"]'),
      ).toHaveLength(0);
    });
    expect(caseRequests.length).toBe(requestsBeforeOff);
    await waitFor(() => {
      const historicalFeatures =
        map.sources.get('historical-cases-source')?.data?.features ?? [];
      expect(historicalFeatures).toEqual([]);
    });
    expect(screen.getByTestId('legend-count-cases').textContent).toBe(
      activeCasesTextBefore,
    );
  });

  it('sends the current REPLAY mode on the historical read', async () => {
    const caseRequests: string[] = [];
    mockApi({
      workspace: () =>
        json({ ...workspaceWithCases([workspaceCase('case-active')]), mode: 'REPLAY' }),
      cases: (url) => {
        caseRequests.push(url);
        return json({ items: [] });
      },
    });
    renderPage(`/r/${REGION.code}/map?mode=REPLAY`);
    await waitForMap();

    await userEvent.click(screen.getByTestId('legend-historicalCases'));
    await waitFor(() =>
      expect(caseRequests.some((url) => url.includes('status=FAILED'))).toBe(true),
    );
    const historicalUrl = caseRequests.find((url) =>
      url.includes('status=FAILED'),
    );
    const parsed = new URL(historicalUrl!, 'http://localhost');
    expect(parsed.searchParams.get('mode')).toBe('REPLAY');
    expect(parsed.searchParams.getAll('status')).toEqual(['FAILED', 'CLOSED']);
  });

  it('keeps the D-100 grouped AREA UNKNOWN marker and its count across the historical toggle', async () => {
    mockApi({
      warnings: () =>
        json(
          warningsResponse({
            warnings: [
              warning({
                id: 'null-a',
                headline: 'No-geometry warning A',
                severity: 'Minor',
                area_geojson: null,
              }),
              warning({
                id: 'null-b',
                headline: 'No-geometry warning B',
                severity: 'Extreme',
                area_geojson: null,
              }),
            ],
          }),
        ),
      cases: (url) =>
        url.includes('status=FAILED')
          ? json({
              region: { id: REGION_ID, code: REGION.code, name: REGION.name },
              count: 1,
              items: [makeCase({ id: 'case-hist', status: 'CLOSED', outcome: 'SUCCESS' })],
            })
          : json({
              region: { id: REGION_ID, code: REGION.code, name: REGION.name },
              count: 1,
              items: [makeCase({ id: 'case-active' })],
            }),
    });
    renderPage();
    const map = await waitForMap();

    const groupIds = () =>
      (map.sources.get('warnings-source')?.data?.features ?? []).map(
        (feature) => feature.id,
      );
    await waitFor(() => {
      expect(groupIds()).toEqual(['warning-group-area-unknown']);
    });
    const groupCount = () =>
      map.sources
        .get('warnings-source')
        ?.data?.features?.[0]?.properties?.group_count;
    expect(groupCount()).toBe(2);

    await userEvent.click(screen.getByTestId('legend-historicalCases'));
    await waitFor(() => {
      expect(screen.getByTestId('legend-count-historicalCases')).toHaveTextContent(
        '1',
      );
    });
    // D-100 grouping and legend record counts are presentation-only and are
    // untouched by the historical layer.
    await waitFor(() => {
      expect(groupIds()).toEqual(['warning-group-area-unknown']);
    });
    expect(groupCount()).toBe(2);
    expect(screen.getByTestId('legend-count-officialWarnings')).toHaveTextContent(
      '2',
    );
    expect(screen.getByTestId('legend-count-cases')).toHaveTextContent('1');
  });

  it('reads a failed historical load as FAILED/UNKNOWN and retries it', async () => {
    let historicalFails = true;
    const caseRequests: string[] = [];
    mockApi({
      workspace: () =>
        json(workspaceWithCases([workspaceCase('case-active')])),
      cases: (url) => {
        caseRequests.push(url);
        if (url.includes('status=FAILED')) {
          return historicalFails
            ? json({ code: 'HISTORY_DOWN', message: 'historical feed down' }, 500)
            : json({
                region: { id: REGION_ID, code: REGION.code, name: REGION.name },
                count: 1,
                items: [
                  makeCase({
                    id: 'case-hist',
                    reference: 'AMZ-MAH-0009',
                    status: 'FAILED',
                    outcome: 'FAILED',
                  }),
                ],
              });
        }
        return json({
          region: { id: REGION_ID, code: REGION.code, name: REGION.name },
          count: 1,
          items: [makeCase({ id: 'case-active' })],
        });
      },
    });
    renderPage();
    await waitForMap();

    await userEvent.click(screen.getByTestId('legend-historicalCases'));

    const failure = await screen.findByTestId('historical-layer-error');
    expect(failure).toHaveTextContent(/FAILED/);
    expect(failure).toHaveTextContent(/not an empty all-clear/);
    expect(
      screen.getByTestId('legend-historicalCases'),
    ).toHaveTextContent('FAILED');
    expect(
      screen.getByTestId('legend-count-historicalCases'),
    ).toHaveTextContent('UNKNOWN');
    expect(
      screen.getByTestId('legend-count-historicalCases'),
    ).not.toHaveTextContent('0');

    // The active layer and its count are untouched by the failed history read.
    await userEvent.click(screen.getByRole('button', { name: 'List' }));
    expect(document.querySelectorAll('[data-layer="cases"]')).toHaveLength(1);
    expect(
      screen.getByText(/The historical layer reads FAILED\/UNKNOWN, not an empty all-clear/),
    ).toBeVisible();

    const beforeRetry = caseRequests.filter((url) =>
      url.includes('status=FAILED'),
    ).length;
    historicalFails = false;
    await userEvent.click(
      screen.getByRole('button', { name: 'Retry historical layer' }),
    );
    await waitFor(() => {
      expect(
        document.querySelectorAll('[data-layer="historicalCases"]'),
      ).toHaveLength(1);
    });
    expect(
      caseRequests.filter((url) => url.includes('status=FAILED')).length,
    ).toBe(beforeRetry + 1);
    expect(screen.queryByTestId('historical-layer-error')).not.toBeInTheDocument();
  });
});
