import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, useNavigate } from 'react-router-dom';
import { SEEDED_REGIONS, type RegionDefinition } from '@/lib/regions';
import { FreshnessStrip } from '@/components/layout/FreshnessStrip';
import { requestOverlayManifestRefresh } from '@/map/overlayLifecycle';

const SAM = SEEDED_REGIONS[0]!;
const GULF = SEEDED_REGIONS[1]!;
const SAM_ID = 'region-sam';
const GULF_ID = 'region-gulf';
const SAM_REPLAY_ID = 'region-sam-replay';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function regionRow(
  id: string,
  region: RegionDefinition,
  mode: 'LIVE' | 'REPLAY',
  timezone = 'UTC',
) {
  return {
    id,
    code: region.code,
    name: region.name,
    parent_id: null,
    level: 'REGION',
    timezone,
    active: true,
    mode,
    geometry: null,
    centroid: { lon: 0, lat: 0 },
    bbox: [-10, -10, 10, 10],
  };
}

function regionRows(mode: 'LIVE' | 'REPLAY') {
  return [
    regionRow(SAM_ID, SAM, mode, 'America/Manaus'),
    regionRow(GULF_ID, GULF, mode, 'America/Mexico_City'),
  ];
}

function point(
  regionId: string,
  freshness: 'FRESH' | 'STALE' | 'UNKNOWN',
  dataState: 'PRESENT' | 'NO_DATA',
  overrides: Record<string, unknown> = {},
) {
  const present = dataState === 'PRESENT';
  return {
    id: `${regionId}-${freshness}-${dataState}`,
    region_id: regionId,
    name: 'Monitoring point',
    lat: 0,
    lon: 0,
    timezone: 'UTC',
    active: true,
    provider: present ? 'open-meteo' : null,
    last_fetched_at: present ? '2026-12-06T09:00:00Z' : null,
    valid_from: present ? '2026-12-06T09:00:00Z' : null,
    valid_to: present ? '2026-12-09T09:00:00Z' : null,
    freshness,
    data_state: dataState,
    ...overrides,
  };
}

function coverageEntry(
  provider: string,
  status: 'OK' | 'STALE' | 'PARTIAL' | 'FAILED' | 'UNKNOWN',
  overrides: Record<string, unknown> = {},
) {
  return {
    provider,
    status,
    national: true,
    reason: null,
    attribution: provider,
    last_attempt_at: '2026-12-06T09:00:00Z',
    last_success_at: status === 'FAILED' ? null : '2026-12-06T09:00:00Z',
    last_run_status: status === 'FAILED' ? 'FAILED' : 'SUCCESS',
    age_minutes: 10,
    records_in: 1,
    open_warnings: 0,
    banner: `${provider} coverage ${status}.`,
    ...overrides,
  };
}

function gap(country: string, status: 'UNKNOWN' | 'STALE' = 'UNKNOWN') {
  return {
    country,
    provider: 'gap_provider',
    status,
    reason: 'No machine-readable feed was found.',
    banner: `${country} coverage gap.`,
  };
}

function warningsResponse(
  regionId: string,
  regionCode: string,
  mode: 'LIVE' | 'REPLAY',
  overrides: Record<string, unknown> = {},
) {
  return {
    region_id: regionId,
    region_code: regionCode,
    mode,
    generated_at: '2026-12-06T09:05:00Z',
    coverage_state: 'OK',
    coverage_banner: `${regionCode} coverage OK.`,
    coverage: [coverageEntry('inmet', 'OK')],
    gaps: [],
    stale_after_minutes: 30,
    warnings: [],
    ...overrides,
  };
}

function manifest(health: Record<string, unknown> = {}) {
  return {
    provider: 'openweathermap',
    product: 'weather-maps-1.0',
    layers: ['precipitation_new'],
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
      generated_at: '2026-12-06T09:05:00Z',
      ...health,
    },
  };
}

interface Handlers {
  regions?: (mode: 'LIVE' | 'REPLAY') => unknown | Promise<unknown>;
  points?: (regionId: string, mode: 'LIVE' | 'REPLAY') => unknown | Promise<unknown>;
  warnings?: (regionId: string, mode: 'LIVE' | 'REPLAY') => unknown | Promise<unknown>;
  manifest?: () => unknown | Promise<unknown>;
}

function mockApi(handlers: Handlers = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost');
    const mode: 'LIVE' | 'REPLAY' =
      url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';

    if (/\/regions$/.test(url.pathname)) {
      return json(await (handlers.regions?.(mode) ?? regionRows(mode)));
    }
    const pointMatch = /\/regions\/([^/]+)\/points$/.exec(url.pathname);
    if (pointMatch) {
      const regionId = pointMatch[1]!;
      return json(
        await (handlers.points?.(regionId, mode) ??
          [point(regionId, 'FRESH', 'PRESENT')]),
      );
    }
    const warningMatch = /\/regions\/([^/]+)\/warnings$/.exec(url.pathname);
    if (warningMatch) {
      const regionId = warningMatch[1]!;
      return json(
        await (handlers.warnings?.(regionId, mode) ??
          warningsResponse(regionId, SAM.code, mode)),
      );
    }
    if (url.pathname.endsWith('/map-tiles/owm')) {
      return json(await (handlers.manifest?.() ?? manifest()));
    }
    return json({ code: 'NOT_FOUND', message: 'not found' }, 404);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function renderStrip(
  region: RegionDefinition = SAM,
  route = `/r/${region.code}/workspace`,
) {
  return render(
    <MemoryRouter
      initialEntries={[route]}
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
    >
      <FreshnessStrip region={region} />
    </MemoryRouter>,
  );
}

function cardFor(name: string): HTMLElement {
  const card = screen.getByText(name).closest('li');
  if (!card) throw new Error(`No provider card for ${name}`);
  return card as HTMLElement;
}

function overallBadge(): HTMLElement {
  return screen.getByTestId('freshness-overall');
}

/**
 * D-82: the per-provider rows and the explanatory summary live in the `?`
 * popover. Every assertion that reads them opens it first, so detail is moved
 * behind the disclosure rather than deleted.
 */
async function openDetails(): Promise<void> {
  const toggle = screen.getByRole('button', {
    name: 'About Integration health check',
  });
  if (toggle.getAttribute('aria-expanded') !== 'true') {
    await userEvent.click(toggle);
  }
  expect(toggle).toHaveAttribute('aria-expanded', 'true');
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('FreshnessStrip', () => {
  it('keeps one aggregate label visible and puts provider detail behind the ?', async () => {
    mockApi({
      points: () => [point(SAM_ID, 'UNKNOWN', 'NO_DATA')],
      warnings: () =>
        warningsResponse(SAM_ID, SAM.code, 'LIVE', {
          coverage_state: 'FAILED',
          coverage: [coverageEntry('inmet', 'FAILED')],
          gaps: [gap('Peru')],
        }),
      manifest: () => manifest({ state: 'UNKNOWN', last_success_at: null }),
    });

    renderStrip();

    // One label, no card chrome: the aggregate names the degraded providers, so
    // the FAILED warning feed is provable without opening anything.
    expect(screen.getByText('Integration health check')).toBeVisible();
    await waitFor(() => {
      expect(overallBadge()).toHaveTextContent(
        'ERROR · forecast, overlay, warnings',
      );
    });
    // Per-provider detail is not in the DOM while the disclosure is closed.
    expect(screen.queryByText('Open-Meteo forecast')).not.toBeInTheDocument();
    expect(screen.queryByText(/warnings FAILED/)).not.toBeInTheDocument();
    expect(screen.queryByText('View integration health')).not.toBeInTheDocument();

    // Keyboard operable: Enter opens the disclosure and renders the rows.
    const toggle = screen.getByRole('button', {
      name: 'About Integration health check',
    });
    act(() => toggle.focus());
    await userEvent.keyboard('{Enter}');
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(await screen.findByText('Open-Meteo forecast')).toBeVisible();
    expect(screen.getByText('Official warnings')).toBeVisible();
    expect(screen.getByText('OpenWeatherMap overlay')).toBeVisible();
    expect(screen.getByText(/warnings FAILED/)).toBeVisible();
    expect(
      screen.getByText(/A FAILED provider is not shown as current/),
    ).toBeVisible();
    expect(screen.getByText('View integration health')).toBeVisible();
  });

  it('renders a FRESH/PARTIAL mix with PRESENT/NO_DATA and freshness counts', async () => {
    mockApi({
      points: () =>
        [
          point(SAM_ID, 'FRESH', 'PRESENT'),
          point(SAM_ID, 'UNKNOWN', 'NO_DATA'),
        ],
      warnings: () =>
        warningsResponse(SAM_ID, SAM.code, 'LIVE', {
          coverage_state: 'PARTIAL',
          coverage: [coverageEntry('inmet', 'PARTIAL')],
          gaps: [gap('Peru')],
        }),
      manifest: () => manifest(),
    });

    renderStrip();
    await openDetails();

    const forecast = cardFor('Open-Meteo forecast');
    await waitFor(() => {
      expect(within(forecast).getByText('PARTIAL')).toBeVisible();
    });
    expect(within(forecast).getByText(/Coverage PARTIAL/)).toBeVisible();
    expect(within(forecast).getByText(/1 of 2 point\(s\) PRESENT, 1 NO_DATA/)).toBeVisible();
    expect(within(forecast).getByText(/1 FRESH \/ 0 STALE \/ 1 UNKNOWN/)).toBeVisible();
    expect(within(forecast).getByText(/Latest forecast fetch 2026-12-06 09:00 UTC/)).toBeVisible();

    const warnings = cardFor('Official warnings');
    await waitFor(() => {
      expect(within(warnings).getByText('PARTIAL')).toBeVisible();
    });
    expect(within(warnings).getByText(/inmet \(national\) PARTIAL/)).toBeVisible();
    expect(within(warnings).getByText(/Coverage gaps \(1\): Peru NONE\/UNVERIFIED/)).toBeVisible();

    await waitFor(() => {
      expect(overallBadge()).toHaveTextContent('PARTIAL · forecast, warnings');
    });
    expect(overallBadge()).not.toHaveTextContent('Actual');
    expect(
      screen.getByText(
        /Provider state for Amazon \(LIVE namespace\): forecast PARTIAL; overlay FRESH; warnings PARTIAL/,
      ),
    ).toBeVisible();
    expect(screen.queryByText(/No provider has reported data/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Last successful ingestion/i)).not.toBeInTheDocument();
  });

  it('names one UNKNOWN provider among FRESH ones instead of a single reassuring badge', async () => {
    mockApi({
      points: () => [
        point(SAM_ID, 'FRESH', 'PRESENT'),
        point(SAM_ID, 'FRESH', 'PRESENT'),
      ],
      warnings: () => warningsResponse(SAM_ID, SAM.code, 'LIVE'),
      manifest: () =>
        manifest({
          state: 'UNKNOWN',
          last_success_at: null,
          generated_at: '2026-12-06T09:05:00Z',
        }),
    });

    renderStrip();

    // The aggregate label itself names the unknown overlay; no need to open.
    await waitFor(() => {
      expect(overallBadge()).toHaveTextContent('PARTIAL · overlay');
    });

    await openDetails();

    await waitFor(() => {
      expect(
        screen.getByText(
          /Provider state for Amazon \(LIVE namespace\): forecast FRESH; overlay UNKNOWN; warnings FRESH/,
        ),
      ).toBeVisible();
    });
    expect(
      screen.getByText(/An UNKNOWN provider is not an all-clear/),
    ).toBeVisible();
    expect(within(cardFor('OpenWeatherMap overlay')).getByText('UNKNOWN')).toBeVisible();
    expect(within(cardFor('Open-Meteo forecast')).getByText('FRESH')).toBeVisible();
  });

  it('shows the LAT-GULF smn_mx coverage FAILED and its declared gaps', async () => {
    mockApi({
      points: () => [point(GULF_ID, 'FRESH', 'PRESENT')],
      warnings: () =>
        warningsResponse(GULF_ID, GULF.code, 'LIVE', {
          coverage_state: 'FAILED',
          coverage: [
            coverageEntry('smn_mx', 'FAILED', { reason: 'upstream 503' }),
          ],
          gaps: [gap('Guatemala'), gap('Honduras')],
        }),
      manifest: () => manifest(),
    });

    renderStrip(GULF);

    // The failed provider is named on the surface before any disclosure opens.
    await waitFor(() => {
      expect(overallBadge()).toHaveTextContent('ERROR · warnings');
    });

    await openDetails();

    const warnings = cardFor('Official warnings');
    await waitFor(() => {
      expect(within(warnings).getByText('FAILED')).toBeVisible();
    });
    expect(within(warnings).getByText(/smn_mx \(national\) FAILED/)).toBeVisible();
    expect(within(warnings).getByText(/upstream 503/)).toBeVisible();
    expect(
      within(warnings).getByText(/Guatemala NONE\/UNVERIFIED, Honduras NONE\/UNVERIFIED/),
    ).toBeVisible();
    expect(screen.getByText(/A FAILED provider is not shown as current/)).toBeVisible();
  });

  it('never presents a warning feed with declared gaps as Actual', async () => {
    // D-83: coverage_state OK/FRESH plus a declared gap is PARTIAL, and the
    // strip names the warnings provider on the surface.
    mockApi({
      points: () => [point(SAM_ID, 'FRESH', 'PRESENT')],
      warnings: () =>
        warningsResponse(SAM_ID, SAM.code, 'LIVE', {
          coverage_state: 'OK',
          gaps: [gap('Peru')],
        }),
      manifest: () => manifest(),
    });

    renderStrip();

    await waitFor(() => {
      expect(overallBadge()).toHaveTextContent('PARTIAL · warnings');
    });
    expect(overallBadge()).not.toHaveTextContent('Actual');

    await openDetails();
    expect(
      within(cardFor('Official warnings')).getByText('PARTIAL'),
    ).toBeVisible();
  });

  it('clears the previous region before the new region response resolves', async () => {
    let releaseGulf: (value: unknown) => void = () => undefined;
    const gulfPoints = new Promise<unknown>((resolve) => {
      releaseGulf = resolve;
    });

    mockApi({
      points: (regionId) =>
        regionId === GULF_ID
          ? gulfPoints
          : [point(SAM_ID, 'FRESH', 'PRESENT')],
      warnings: (regionId, mode) =>
        warningsResponse(
          regionId,
          regionId === GULF_ID ? GULF.code : SAM.code,
          mode,
        ),
    });

    const view = renderStrip(SAM);
    // D-86: the summary is rendered only while the disclosure is open.
    await openDetails();
    expect(
      await screen.findByText(/Provider state for Amazon \(LIVE namespace\)/),
    ).toBeVisible();

    view.rerender(
      <MemoryRouter
        initialEntries={[`/r/${GULF.code}/workspace`]}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <FreshnessStrip region={GULF} />
      </MemoryRouter>,
    );

    // The new key renders UNKNOWN immediately: no previous-region badge or
    // summary is allowed to survive while the new requests are in flight.
    await waitFor(() => {
      expect(
        screen.getAllByText(/Gulf/).length,
      ).toBeGreaterThan(0);
    });
    expect(
      screen.queryByText(/Provider state for Amazon/),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(/No provider has reported data yet for Amazon/),
    ).not.toBeInTheDocument();
    await openDetails();
    expect(within(cardFor('Open-Meteo forecast')).getByText('UNKNOWN')).toBeVisible();

    await act(async () => {
      releaseGulf([point(GULF_ID, 'FRESH', 'PRESENT')]);
    });

    await waitFor(() => {
      expect(
        screen.getByText(/Provider state for Gulf/),
      ).toBeVisible();
    });
    expect(within(cardFor('Open-Meteo forecast')).getByText('FRESH')).toBeVisible();
  });

  it('refreshes for a REPLAY namespace switch without presenting LIVE rows as REPLAY', async () => {
    let releaseReplay: (value: unknown) => void = () => undefined;
    const replayPoints = new Promise<unknown>((resolve) => {
      releaseReplay = resolve;
    });

    const fetchMock = mockApi({
      regions: (mode) =>
        mode === 'REPLAY'
          ? [regionRow(SAM_REPLAY_ID, SAM, 'REPLAY')]
          : regionRows('LIVE'),
      points: (regionId, mode) => {
        if (mode === 'REPLAY') return replayPoints;
        return [point(regionId, 'FRESH', 'PRESENT')];
      },
      warnings: (regionId, mode) =>
        warningsResponse(regionId, SAM.code, mode),
    });

    function ModeSwitcher() {
      const navigate = useNavigate();
      return (
        <button
          type="button"
          onClick={() => navigate(`/r/${SAM.code}/cases?mode=REPLAY`)}
        >
          Switch to replay
        </button>
      );
    }

    render(
      <MemoryRouter
        initialEntries={[`/r/${SAM.code}/cases?mode=LIVE`]}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <FreshnessStrip region={SAM} />
        <ModeSwitcher />
      </MemoryRouter>,
    );

    // D-86: the summary is rendered only while the disclosure is open.
    await openDetails();
    expect(
      await screen.findByText(/Provider state for Amazon \(LIVE namespace\)/),
    ).toBeVisible();

    await userEvent.click(screen.getByRole('button', { name: 'Switch to replay' }));

    expect(screen.getAllByText(/REPLAY namespace/).length).toBeGreaterThan(0);
    expect(screen.queryAllByText(/LIVE namespace/)).toHaveLength(0);
    expect(
      screen.queryByText(/Provider state for Amazon \(LIVE namespace\)/),
    ).not.toBeInTheDocument();
    // The mode switch was a click outside the disclosure, so it closed; reopen
    // to read the REPLAY detail.
    await openDetails();
    expect(within(cardFor('Open-Meteo forecast')).getByText('UNKNOWN')).toBeVisible();

    await act(async () => {
      releaseReplay([point(SAM_REPLAY_ID, 'STALE', 'PRESENT')]);
    });

    await waitFor(() => {
      expect(
        screen.getByText(
          /Provider state for Amazon \(REPLAY namespace\): forecast STALE; overlay FRESH; warnings FRESH/,
        ),
      ).toBeVisible();
    });
    expect(screen.getByText(/Replay rows are never presented as LIVE/)).toBeVisible();
    expect(screen.getAllByText('REPLAY').length).toBeGreaterThan(0);

    // The REPLAY region UUID, not the LIVE one, was used for the namespace read.
    const urls = fetchMock.mock.calls.map(([input]) => String(input));
    expect(
      urls.some((url) => url.includes(`/regions/${SAM_REPLAY_ID}/points`)),
    ).toBe(true);
    expect(
      urls.some((url) => url.includes(`/regions/${SAM_ID}/points?mode=REPLAY`)),
    ).toBe(false);
  });

  it('refetches the overlay manifest after the overlay is enabled', async () => {
    let manifestCalls = 0;
    mockApi({
      manifest: () => {
        manifestCalls += 1;
        return manifestCalls === 1
          ? manifest({ state: 'UNKNOWN', last_success_at: null })
          : manifest({ state: 'OK', last_success_at: '2026-12-06T09:10:00Z' });
      },
    });

    renderStrip();
    await openDetails();

    const overlay = cardFor('OpenWeatherMap overlay');
    await waitFor(() => {
      expect(within(overlay).getByText('UNKNOWN')).toBeVisible();
    });

    act(() => {
      requestOverlayManifestRefresh();
    });

    await waitFor(() => {
      expect(manifestCalls).toBeGreaterThanOrEqual(2);
    });
    await waitFor(() => {
      expect(within(overlay).getByText('FRESH')).toBeVisible();
    });
    expect(
      within(overlay).getByText(/Latest tile success 2026-12-06 09:10 UTC/),
    ).toBeVisible();
  });

  it('keeps the region-request failure visible without opening the popover', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        json(
          {
            code: 'UNAVAILABLE',
            message: 'Test stub: no API is available in this test.',
            request_id: 'test-stub',
          },
          503,
        ),
      ),
    );

    renderStrip();

    // B1/D-82: the failure is state, so it is printed next to the badge.
    const failureLine = await screen.findByText(/Region scope request FAILED/);
    expect(failureLine).toBeVisible();
    expect(failureLine).toHaveTextContent(
      /Test stub: no API is available in this test\./,
    );
    await waitFor(() => {
      expect(overallBadge()).toHaveTextContent(
        'ERROR · forecast, overlay, warnings',
      );
    });
    // The explanatory summary is not in the DOM behind the closed disclosure.
    expect(
      screen.queryByText(/No provider has reported data for Amazon/),
    ).not.toBeInTheDocument();

    await openDetails();
    expect(
      screen.getByText(/the region scope request FAILED/),
    ).toBeVisible();
    expect(
      screen.getByText(/Provider state is UNKNOWN, not an empty all-clear/),
    ).toBeVisible();
  });

  it('says the region is unavailable, not that the request failed, when it is absent from the namespace', async () => {
    // The request succeeds but the region is simply not in this namespace
    // (e.g. a permitted region with no REPLAY record). Saying "request FAILED"
    // here would contradict the UNKNOWN badge (B1).
    mockApi({ regions: () => [] });

    renderStrip();

    const unavailable = await screen.findByText(/Region scope unavailable/);
    expect(unavailable).toBeVisible();
    expect(unavailable).toHaveTextContent(/did not return SAM-AMZ/);
    expect(
      screen.queryByText(/Region scope request FAILED/),
    ).not.toBeInTheDocument();
    expect(overallBadge()).toHaveTextContent('UNKNOWN');
    expect(overallBadge()).not.toHaveTextContent('Actual');
  });
});
