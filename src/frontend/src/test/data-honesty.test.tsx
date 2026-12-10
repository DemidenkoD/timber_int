import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppRoutes } from '@/App';
import { renderWithProviders } from '@/test/render';

beforeEach(() => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () =>
      new Response(
        JSON.stringify({
          code: 'UNAVAILABLE',
          message: 'Test stub: no API is available in this test.',
          request_id: 'test-stub',
        }),
        {
          status: 503,
          headers: { 'content-type': 'application/json' },
        },
      ),
    ),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('Phase 1 data honesty', () => {
  it('renders AI OFF and never AI ON', () => {
    renderWithProviders(<AppRoutes />, { route: '/r/SAM-AMZ/workspace' });

    expect(screen.getAllByText('AI OFF').length).toBeGreaterThan(0);
    expect(screen.queryByText(/AI ON/)).not.toBeInTheDocument();
    expect(screen.getAllByText('LIVE').length).toBeGreaterThan(0);
  });

  it('aggregates a failed region-scope read as ERROR and never claims Actual', async () => {
    renderWithProviders(<AppRoutes />, { route: '/r/SAM-AMZ/workspace' });

    expect(
      screen.getByRole('region', { name: 'Integration health check' }),
    ).toBeVisible();
    // D-82/B1: a failed region-scope request is state and stays visible next
    // to the aggregate badge, without opening the popover.
    expect(
      await screen.findByText(/Region scope request FAILED/),
    ).toBeVisible();
    // N6: the aggregate names the degraded providers and is never "Actual".
    const overall = screen.getByTestId('freshness-overall');
    expect(overall).toHaveTextContent('ERROR · forecast, overlay, warnings');
    expect(overall).not.toHaveTextContent('Actual');
    // N2: on a region route the strip is the only health label; the header
    // badge is suppressed, so exactly one title carrier exists.
    expect(screen.getAllByTitle(/Integration health:/)).toHaveLength(1);
    await userEvent.click(
      screen.getByRole('button', { name: 'About Integration health check' }),
    );
    expect(screen.getByText(/No provider has reported data/i)).toBeVisible();
    expect(screen.getByText('Open-Meteo forecast')).toBeVisible();
    expect(screen.getByText('OpenWeatherMap overlay')).toBeVisible();
    expect(screen.getAllByText('Official warnings').length).toBeGreaterThan(0);
  });

  it('shows UNKNOWN workspace states rather than fabricated zeros', () => {
    renderWithProviders(<AppRoutes />, { route: '/r/SAM-AMZ/workspace' });

    // The region landing is the Workspace (D-74).
    expect(
      screen.getByRole('heading', { level: 1, name: 'Workspace' }),
    ).toBeVisible();
    expect(screen.getAllByText('UNKNOWN').length).toBeGreaterThan(3);
    expect(screen.getAllByText(/not an all-clear/i).length).toBeGreaterThan(0);
  });

  it('keeps official warnings visually and semantically distinct from internal alerts', () => {
    renderWithProviders(<AppRoutes />, { route: '/r/SAM-AMZ/alerts' });

    expect(screen.getByText('Internal alerts')).toBeVisible();
    expect(screen.getAllByText('Internal alert').length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Official warning/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Coverage UNKNOWN/)).toBeVisible();
    expect(screen.getAllByText(/not an all-clear/i).length).toBeGreaterThan(0);
  });

  it('provides a list/table alternative for the map and never implies radar', async () => {
    const user = userEvent.setup();
    renderWithProviders(<AppRoutes />, { route: '/r/SAM-AMZ/workspace' });

    expect(
      screen.getByText(/never bridged into a continuous field/i),
    ).toBeVisible();

    await user.click(screen.getByRole('button', { name: 'List' }));

    const listAlternative = screen.getByRole('region', {
      name: 'Map features table',
    });
    expect(within(listAlternative).getByRole('table')).toBeVisible();
    expect(
      within(listAlternative).getByText(
        /Accessible list alternative for Amazon/i,
      ),
    ).toBeVisible();
  });

  it('deduplicates shared region feeds across the shell strip and workspace', async () => {
    const requestedUrls: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      requestedUrls.push(url);
      if (url.includes('/regions?')) {
        return new Response(
          JSON.stringify([
            {
              id: 'reg-amz',
              code: 'SAM-AMZ',
              name: 'Amazon',
              parent_id: null,
              level: 'REGION',
              timezone: 'America/Manaus',
              active: true,
              mode: 'LIVE',
              geometry: null,
              centroid: { lon: -65, lat: -5 },
              bbox: [-70, -10, -60, 0],
              geometry_note: 'Operational approximation.',
            },
          ]),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url.includes('/points')) {
        return new Response(JSON.stringify([]), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      if (url.includes('/warnings')) {
        return new Response(
          JSON.stringify({
            region_id: 'reg-amz',
            region_code: 'SAM-AMZ',
            mode: 'LIVE',
            generated_at: '2026-12-07T10:00:00Z',
            coverage_state: 'OK',
            coverage_banner: 'Coverage OK.',
            coverage: [],
            gaps: [],
            stale_after_minutes: 360,
            warnings: [],
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url.includes('/map-tiles/owm')) {
        return new Response(
          JSON.stringify({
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
              state: 'UNKNOWN',
              configured: true,
              layers: ['precipitation_new'],
              tile_size: 256,
              min_zoom: 0,
              max_zoom: 12,
              attribution: 'Weather data © OpenWeather',
              attribution_url: 'https://openweathermap.org',
              cache_ttl_seconds: 10800,
              last_success_at: null,
              last_error_at: null,
              last_error_class: null,
              last_status_code: null,
              generated_at: '2026-12-07T10:00:00Z',
            },
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      return new Response(
        JSON.stringify({ code: 'NOT_FOUND', message: 'not found' }),
        { status: 404, headers: { 'content-type': 'application/json' } },
      );
    });
    vi.stubGlobal('fetch', fetchMock);

    renderWithProviders(<AppRoutes />, { route: '/r/SAM-AMZ/workspace' });

    await waitFor(() => {
      expect(
        requestedUrls.some((url) => url.includes('/regions/reg-amz/workspace')),
      ).toBe(true);
    });
    await waitFor(() => {
      expect(
        requestedUrls.some((url) => url.includes('/regions/reg-amz/warnings')),
      ).toBe(true);
    });

    expect(
      requestedUrls.filter((url) => url.includes('/regions?')),
    ).toHaveLength(1);
    expect(
      requestedUrls.filter((url) => url.includes('/regions/reg-amz/points')),
    ).toHaveLength(1);
    expect(
      requestedUrls.filter((url) => url.includes('/regions/reg-amz/warnings')),
    ).toHaveLength(1);
    expect(
      requestedUrls.filter((url) => url.includes('/map-tiles/owm')),
    ).toHaveLength(1);
  });

  it('handles every remaining placeholder screen without inventing data', () => {
    const routes = [
      '/r/SAM-AMZ/cases',
      '/r/SAM-AMZ/cases/example-id',
      '/r/SAM-AMZ/contractors',
      '/r/SAM-AMZ/catalogue',
      '/r/SAM-AMZ/stockpile',
    ];

    for (const route of routes) {
      const view = renderWithProviders(<AppRoutes />, { route });
      expect(screen.getAllByText('UNKNOWN').length).toBeGreaterThan(0);
      view.unmount();
    }
  });

  it('renders the real integration health page, not the old placeholder', async () => {
    renderWithProviders(<AppRoutes />, { route: '/admin/integrations' });

    expect(
      await screen.findByRole('heading', { level: 2, name: 'Integrations & jobs' }),
    ).toBeVisible();

    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText('Integration health not loaded')).toBeVisible();
    expect(within(alert).getByText(/no API is available/i)).toBeVisible();

    // The removed placeholder claimed a global UNKNOWN; the real page reports
    // its own panel state and never invents provider rows.
    expect(screen.queryByText('Integration health UNKNOWN')).not.toBeInTheDocument();
    expect(
      screen.queryByText(/No ingestion run has reported status/i),
    ).not.toBeInTheDocument();
  });
});
