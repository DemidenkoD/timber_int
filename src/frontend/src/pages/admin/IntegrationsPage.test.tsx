import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { demoUser, makeAuthValue, renderWithProviders } from '@/test/render';
import { AdminIntegrationsPage } from './IntegrationsPage';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function stubFetch(handler: (url: URL) => Response) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => handler(new URL(String(input), 'http://localhost')));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

function adminAuth() {
  return makeAuthValue({ user: { ...demoUser, roles: ['admin'] } });
}

const HEALTH_LIVE = {
  generated_at: '2026-12-06T12:00:00Z',
  mode: 'LIVE',
  providers: [
    {
      provider: 'open-meteo',
      kind: 'FORECAST',
      status: 'OK',
      last_success_at: '2026-12-06T11:00:00Z',
      last_attempt_at: '2026-12-06T11:05:00Z',
      last_error_code: null,
      records_last_run: 120,
      freshness: 'FRESH',
      note: null,
    },
    {
      provider: 'openweathermap',
      kind: 'MAP',
      status: 'FAILED',
      last_success_at: null,
      last_attempt_at: '2026-12-06T10:00:00Z',
      last_error_code: 'tile_unavailable',
      records_last_run: null,
      freshness: 'UNKNOWN',
      note: 'newest tile attempt failed with no servable tile',
    },
    {
      provider: 'gdacs',
      kind: 'WARNINGS',
      status: 'DEGRADED',
      last_success_at: '2026-12-05T00:00:00Z',
      last_attempt_at: '2026-12-06T00:00:00Z',
      last_error_code: 'stale_feed',
      records_last_run: 0,
      freshness: 'STALE',
      note: 'provider feed is marked stale',
    },
    {
      provider: 'inmet',
      kind: 'WARNINGS',
      status: 'UNKNOWN',
      last_success_at: null,
      last_attempt_at: null,
      last_error_code: null,
      records_last_run: null,
      freshness: 'UNKNOWN',
      note: 'no ingestion run recorded; coverage unverified',
    },
  ],
};

describe('AdminIntegrationsPage', () => {
  it('renders every provider status and freshness without treating UNKNOWN as OK', async () => {
    stubFetch(() => jsonResponse(HEALTH_LIVE));

    renderWithProviders(<AdminIntegrationsPage />, { auth: adminAuth() });

    expect(await screen.findByText('open-meteo')).toBeVisible();
    expect(screen.getByText('2026-12-06 11:00:00 UTC')).toBeVisible();

    const okRow = screen.getByRole('row', { name: /open-meteo/i });
    expect(within(okRow).getByText('OK').className).toContain('emerald');
    expect(within(okRow).getByText('FRESH').className).toContain('emerald');

    const failedRow = screen.getByRole('row', { name: /openweathermap/i });
    expect(within(failedRow).getByText('FAILED').className).toContain('red');
    expect(within(failedRow).getByText('tile_unavailable')).toBeVisible();

    const degradedRow = screen.getByRole('row', { name: /gdacs/i });
    expect(within(degradedRow).getByText('DEGRADED').className).toContain('amber');
    expect(within(degradedRow).getByText('STALE').className).toContain('amber');

    const unknownRow = screen.getByRole('row', { name: /inmet/i });
    const unknownBadges = within(unknownRow).getAllByText('UNKNOWN');
    expect(unknownBadges).toHaveLength(2);
    for (const badge of unknownBadges) {
      expect(badge.className).not.toContain('emerald');
      expect(badge).toHaveClass('border-dashed');
    }
    // null records stay an em dash, never a fabricated zero.
    expect(within(unknownRow).getAllByText('—').length).toBeGreaterThanOrEqual(4);
  });

  it('shows an explicit no-telemetry state instead of an all-clear', async () => {
    stubFetch(() =>
      jsonResponse({ generated_at: '2026-12-06T12:00:00Z', mode: 'LIVE', providers: [] }),
    );

    renderWithProviders(<AdminIntegrationsPage />, { auth: adminAuth() });

    expect(await screen.findByText('No provider telemetry reported')).toBeVisible();
    expect(screen.getByText(/not an all-clear/i)).toBeVisible();
  });

  it('refetches when the namespace switches and marks REPLAY as non-production', async () => {
    const fetchMock = stubFetch((url) => {
      const mode = url.searchParams.get('mode');
      if (mode === 'REPLAY') {
        return jsonResponse({
          ...HEALTH_LIVE,
          mode: 'REPLAY',
          providers: [
            {
              provider: 'replay-warning-feed',
              kind: 'WARNINGS',
              status: 'DEGRADED',
              last_success_at: '2026-12-06T09:00:00Z',
              last_attempt_at: '2026-12-06T09:00:00Z',
              last_error_code: 'stale_feed',
              records_last_run: 2,
              freshness: 'STALE',
              note: 'seeded replay feed',
            },
          ],
        });
      }
      return jsonResponse(HEALTH_LIVE);
    });

    const user = userEvent.setup();
    renderWithProviders(<AdminIntegrationsPage />, { auth: adminAuth() });

    await screen.findByText('open-meteo');

    await user.selectOptions(screen.getByLabelText('Namespace'), 'REPLAY');

    expect(await screen.findByText('replay-warning-feed')).toBeVisible();
    expect(
      screen.getByText('Replay namespace — not production history.'),
    ).toBeVisible();
    expect(
      fetchMock.mock.calls.some(([input]) =>
        String(input).includes('/admin/integrations?mode=REPLAY'),
      ),
    ).toBe(true);
  });

  it('renders a permission state on 403 rather than a stack trace', async () => {
    stubFetch(() =>
      jsonResponse({ code: 'FORBIDDEN', message: 'Administrators only', request_id: 'r-1' }, 403),
    );

    renderWithProviders(<AdminIntegrationsPage />, { auth: adminAuth() });

    expect(await screen.findByText('Integration health is restricted')).toBeVisible();
    expect(screen.queryByText(/Error:/)).not.toBeInTheDocument();
  });
});
