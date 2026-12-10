import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { ComponentProps } from 'react';
import { AlertDetailPanel } from '@/alerts/AlertDetailPanel';
import type { AlertDetailResponse } from '@/lib/apiWorkspace';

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

const CANDIDATE = {
  species_id: 'sp-1',
  scientific_name: 'Swietenia macrophylla',
  common_name: 'Big-leaf mahogany',
  common_names: ['Big-leaf mahogany'],
  presence_status: 'NATIVE',
  susceptibility: 'HIGH' as const,
  active_order_ids: ['demand-1'],
  region_id: 'region-1',
};

const WEATHER = {
  provider: 'open-meteo',
  source_record_id: 'rec-1',
  fetched_at: '2026-12-07T09:00:00Z',
  valid_from: '2026-12-07T09:00:00Z',
  valid_to: '2026-12-07T10:00:00Z',
  point_id: 'point-1',
  point_name: 'Manaus yard',
  values: {
    temperature_c: 30.4,
    wind_speed_kmh: 18,
    wind_gust_kmh: 92,
    precipitation_mm: 4.2,
    weather_code: 61,
  },
  ingestion_run_id: 'run-1',
};

function detailResponse(
  overrides: {
    alert?: Record<string, unknown>;
    impact?: Record<string, unknown>;
  } = {},
): AlertDetailResponse {
  return {
    generated_at: '2026-12-07T10:00:00Z',
    mode: 'LIVE',
    region: { id: 'region-1', code: 'SAM-AMZ', name: 'Amazon Basin' },
    alert: {
      id: 'alert-1',
      alert_kind: 'INTERNAL',
      provider: 'open-meteo',
      source: 'open-meteo',
      source_record_id: 'rec-1',
      category: null,
      alert_type: 'WIND_GUST',
      severity: 'Severe',
      urgency: 'Immediate',
      certainty: 'Likely',
      headline: 'Gust threshold exceeded at Manaus yard',
      description: 'Forecast gusts exceed the configured threshold.',
      area_geojson: null,
      geometry_type: null,
      region_id: 'region-1',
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
        weather_evidence: WEATHER,
        candidate_species: [CANDIDATE],
        matching_orders: [
          {
            demand_id: 'demand-1',
            species_id: 'sp-1',
            scope: 'REGIONAL',
            region_id: 'region-1',
            period: 'QUARTER',
            period_start: '2026-10-01',
            target: 100,
            received: 20,
            potential: 30,
            remaining: 50,
            unit: 'm³',
            status: 'ACTIVE',
            progress_state: 'KNOWN',
          },
        ],
        linked_case: null,
        context_only: false,
        presence_known: true,
        excluded_unknown_presence: 0,
        excluded_unknown_susceptibility: 0,
        basis: ['THRESHOLD:v3'],
        note: 'Candidates are present in the region and in an ACTIVE order.',
        ...overrides.impact,
      },
      ...overrides.alert,
    },
  } as AlertDetailResponse;
}

function renderPanel(
  overrides: Partial<ComponentProps<typeof AlertDetailPanel>> = {},
) {
  return render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <AlertDetailPanel
        regionId="region-1"
        regionCode="SAM-AMZ"
        alertId="alert-1"
        mode="LIVE"
        canCreate
        {...overrides}
      />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('AlertDetailPanel', () => {
  it('renders the derived classification and rule/threshold provenance', async () => {
    mockFetch(() => respond(detailResponse()));
    const user = userEvent.setup();
    renderPanel();

    expect(await screen.findByText('Wind')).toBeVisible();
    expect(screen.getByText('IMPACTFUL')).toBeVisible();
    expect(screen.getByText(/rule-gust-01/)).toBeVisible();

    await user.click(
      screen.getByText('Technical provenance & derivation details'),
    );
    expect(
      screen.getByText(/RULE_THRESHOLD · Rule threshold/),
    ).toBeVisible();
    expect(screen.getByText(/threshold threshold-1 · v3/)).toBeVisible();
  });

  it('renders the weather evidence block for an internal alert', async () => {
    mockFetch(() => respond(detailResponse()));
    const user = userEvent.setup();
    renderPanel();

    expect((await screen.findAllByText(/Manaus yard/)).length).toBeGreaterThan(0);
    expect(screen.getByText('30.4 °C')).toBeVisible();
    expect(screen.getByText('18 km/h')).toBeVisible();
    expect(screen.getByText('92 km/h')).toBeVisible();
    expect(screen.getByText('4.2 mm')).toBeVisible();
    expect(screen.getByText('Slight rain (61)')).toBeVisible();

    await user.click(
      screen.getByText('Technical provenance & derivation details'),
    );
    expect(screen.getByText(/ingestion run run-1/)).toBeVisible();
  });

  it('renders the derivation basis codes verbatim and the attribution', async () => {
    mockFetch(() =>
      respond(
        detailResponse({
          alert: { attribution: 'INMET / Brazil' },
          impact: {
            classification_source: 'EVENT_TYPE_MAP',
            basis: ['EVENT_TYPE_MAP:flood', 'PROVIDER:INMET'],
          },
        }),
      ),
    );
    const user = userEvent.setup();
    renderPanel();

    expect(await screen.findByText('EVENT_TYPE_MAP:flood')).toBeVisible();
    expect(screen.getByText('PROVIDER:INMET')).toBeVisible();

    await user.click(
      screen.getByText('Technical provenance & derivation details'),
    );
    expect(screen.getByText('INMET / Brazil')).toBeVisible();
  });

  it('renders a null weather value as UNKNOWN, not a bare dash', async () => {
    mockFetch(() =>
      respond(
        detailResponse({
          impact: {
            weather_evidence: {
              ...WEATHER,
              values: { ...WEATHER.values, temperature_c: null },
            },
          },
        }),
      ),
    );
    renderPanel();

    expect(await screen.findByText('UNKNOWN', { selector: 'dd' })).toBeVisible();
    expect(screen.queryByText('—')).not.toBeInTheDocument();
  });

  it('renders null weather evidence for an official warning', async () => {
    mockFetch(() =>
      respond(
        detailResponse({
          alert: {
            alert_kind: 'OFFICIAL',
            alert_type: 'Flood',
            source: 'INMET',
            provider: 'INMET',
          },
          impact: {
            classification_source: 'EVENT_TYPE_MAP',
            weather_evidence: null,
            basis: ['EVENT_TYPE_MAP:flood'],
          },
        }),
      ),
    );
    renderPanel();

    const evidence = await screen.findByText(/Weather evidence:/);
    expect(evidence).toHaveTextContent('Weather evidence: null');
    expect(
      screen.getByText(/an official warning is provider-issued/i),
    ).toBeVisible();
  });

  it('says presence is UNKNOWN when presence_known is false', async () => {
    mockFetch(() =>
      respond(
        detailResponse({
          impact: {
            presence_known: false,
            candidate_species: [],
            note: 'The region has no presence rows in this response.',
          },
        }),
      ),
    );
    renderPanel();

    expect(await screen.findByText(/Presence UNKNOWN/)).toBeVisible();
    expect(
      screen.getByText(/not evidence that no wood exists here/i),
    ).toBeVisible();
    expect(screen.queryByText(/no wood here/i)).not.toBeInTheDocument();
  });

  it('renders candidate species with presence and susceptibility', async () => {
    mockFetch(() => respond(detailResponse()));
    renderPanel();

    expect(
      await screen.findByText('Swietenia macrophylla'),
    ).toBeVisible();
    expect(screen.getByText('Big-leaf mahogany')).toBeVisible();
    expect(screen.getByText('NATIVE')).toBeVisible();
    expect(screen.getByText('HIGH')).toBeVisible();
  });

  it('renders UNKNOWN susceptibility, not an empty candidate list, for OTHER classes', async () => {
    mockFetch(() =>
      respond(
        detailResponse({
          impact: {
            hazard_class: 'OTHER',
            candidate_species: [
              {
                ...CANDIDATE,
                susceptibility: 'UNKNOWN',
              },
            ],
            note: 'Class OTHER has no susceptibility dimension; the candidate is UNKNOWN.',
          },
        }),
      ),
    );
    renderPanel();

    expect(await screen.findByText('Other')).toBeVisible();
    expect(screen.getByText('UNKNOWN', { selector: 'span' })).toBeVisible();
    expect(screen.getByText(/no susceptibility dimension/i)).toBeVisible();
  });

  it('renders matching orders, UNKNOWN remaining as an em dash, and an over-order', async () => {
    mockFetch(() =>
      respond(
        detailResponse({
          impact: {
            matching_orders: [
              {
                demand_id: 'demand-over',
                species_id: 'sp-1',
                scope: 'REGIONAL',
                region_id: 'region-1',
                period: 'MONTH',
                period_start: '2026-12-01',
                target: 10,
                received: 12,
                potential: 0,
                remaining: -2,
                unit: 'm³',
                status: 'ACTIVE',
                progress_state: 'KNOWN',
              },
              {
                demand_id: 'demand-unknown',
                species_id: 'sp-1',
                scope: 'GLOBAL',
                region_id: null,
                period: 'YEAR',
                period_start: '2026-01-01',
                target: 5,
                received: null,
                potential: null,
                remaining: null,
                unit: 'board feet',
                status: 'ACTIVE',
                progress_state: 'UNKNOWN',
              },
            ],
          },
        }),
      ),
    );
    renderPanel();

    expect(await screen.findByText(/OVER ORDER/)).toBeVisible();
    expect(screen.getByText('-2 m³ · OVER ORDER')).toBeVisible();
    expect(screen.getByLabelText('remaining UNKNOWN')).toBeVisible();
    expect(screen.getByText('UNKNOWN', { selector: 'td' })).toBeVisible();
  });

  it('links to the existing case instead of offering Create case', async () => {
    mockFetch(() =>
      respond(
        detailResponse({
          impact: {
            linked_case: {
              id: 'case-1',
              case_key: 'CASE-1',
              reference: 'AMZ-MAH-0001',
              status: 'DETECTED',
              outcome: 'ONGOING',
            },
          },
        }),
      ),
    );
    renderPanel();

    expect(await screen.findByRole('link', { name: /Open case AMZ-MAH-0001/ })).toHaveAttribute(
      'href',
      '/r/SAM-AMZ/cases/case-1',
    );
    expect(
      screen.queryByRole('button', { name: 'Create case' }),
    ).not.toBeInTheDocument();
  });

  it('opens the multi-species create dialog from an unlinked alert', async () => {
    mockFetch(() => respond(detailResponse()));
    const user = userEvent.setup();
    renderPanel();

    await user.click(
      await screen.findByRole('button', { name: 'Create case' }),
    );

    expect(
      screen.getByRole('dialog', { name: 'Create a multi-species case' }),
    ).toBeVisible();
  });

  it('disables Create case without the CASE_OPEN grant', async () => {
    mockFetch(() => respond(detailResponse()));
    renderPanel({ canCreate: false });

    const button = await screen.findByRole('button', { name: 'Create case' });
    expect(button).toBeDisabled();
    expect(screen.getByText(/CASE_OPEN permission/i)).toBeVisible();
  });

  it('keeps panel and section explanations behind help tips', async () => {
    mockFetch(() => respond(detailResponse()));
    const user = userEvent.setup();
    renderPanel();

    expect(await screen.findByText('THRESHOLD:v3')).toBeVisible();

    // D-86: closed tips are unmounted, so their copy is not in the DOM.
    const panelHelp = screen.getByRole('button', { name: 'About Alert detail' });
    expect(panelHelp).toHaveAttribute('aria-expanded', 'false');
    expect(
      screen.queryByText(/Derived impact, weather evidence, candidate species/i),
    ).not.toBeInTheDocument();
    await user.click(panelHelp);
    expect(
      screen.getByText(/Derived impact, weather evidence, candidate species/i),
    ).toBeVisible();

    const basisHelp = screen.getByRole('button', {
      name: 'About Derivation basis',
    });
    expect(basisHelp).toHaveAttribute('aria-expanded', 'false');
    expect(
      screen.queryByText(/Every derived class\/tier claim cites its server basis/i),
    ).not.toBeInTheDocument();
    await user.click(basisHelp);
    expect(
      screen.getByText(/Every derived class\/tier claim cites its server basis/i),
    ).toBeVisible();

    // The basis codes themselves are state and stay visible.
    expect(screen.getByText('THRESHOLD:v3')).toBeVisible();
  });

  it('shows the detail as UNKNOWN when the response is malformed', async () => {
    mockFetch(() => respond({ unexpected: true }));
    const onLoadedState = vi.fn();
    renderPanel({ onLoadedState });

    expect(await screen.findByText('Alert detail UNKNOWN')).toBeVisible();
    expect(screen.getByText(/no alert.impact block/i)).toBeVisible();
    expect(onLoadedState).toHaveBeenLastCalledWith({
      loaded: false,
      hasWeatherEvidence: false,
      hasLinkedCase: false,
    });
  });

  it('renders embedded mode without a duplicate outer panel and notifies loaded state', async () => {
    mockFetch(() => respond(detailResponse()));
    const onLoadedState = vi.fn();
    const { unmount } = renderPanel({
      embedded: true,
      onLoadedState,
      onClose: vi.fn(),
    });

    const section = await screen.findByRole('region', { name: 'Alert detail' });
    expect(section).toHaveAttribute('data-testid', 'alert-detail-body');
    expect(
      screen.queryByRole('button', { name: 'Close alert detail' }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('heading', { name: 'Alert detail' }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'About Alert detail' }),
    ).toBeVisible();
    expect(onLoadedState).toHaveBeenLastCalledWith({
      loaded: true,
      hasWeatherEvidence: true,
      hasLinkedCase: false,
    });

    unmount();
    expect(onLoadedState).toHaveBeenLastCalledWith({
      loaded: false,
      hasWeatherEvidence: false,
      hasLinkedCase: false,
    });
  });
});
