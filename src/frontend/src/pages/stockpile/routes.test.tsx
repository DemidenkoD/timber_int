import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import { AppRoutes } from '@/App';
import { SideNav } from '@/components/layout/SideNav';
import { SEEDED_REGIONS } from '@/lib/regions';
import { renderWithProviders } from '@/test/render';
import {
  notificationsBody,
  regionRecords,
  regionStockList,
  stockList,
} from '@/pages/stockpile/testFixtures';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      'content-type': 'application/json',
      'x-request-id': 'server-request-id',
    },
  });
}

function stubStockpileRoutes() {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    const pathname = url.pathname.replace(/^\/api\/v1/, '');
    const method = (init?.method ?? 'GET').toUpperCase();
    const mode = url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';

    if (pathname === '/notifications') return json(notificationsBody());
    if (pathname === '/stockpiles' && method === 'GET') {
      return json(stockList({ mode }));
    }
    if (pathname === '/regions' && method === 'GET') {
      return json(regionRecords(mode));
    }
    if (/^\/regions\/[^/]+\/stockpiles$/.test(pathname)) {
      return json(regionStockList({ mode }));
    }
    return json(
      { code: 'NOT_FOUND', message: `No stub for ${method} ${pathname}`, request_id: 'stub' },
      404,
    );
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function currentLocation(): string {
  return screen.getByTestId('location').textContent ?? '';
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('stockpile routes and navigation', () => {
  it('redirects /global/orders to /global/stockpile with the mode preserved', async () => {
    stubStockpileRoutes();
    renderWithProviders(<AppRoutes />, {
      route: '/global/orders?mode=REPLAY',
    });

    await waitFor(() =>
      expect(currentLocation()).toBe('/global/stockpile?mode=REPLAY'),
    );
    expect(
      screen.getByRole('heading', { level: 1, name: 'Global stockpile' }),
    ).toBeVisible();
    expect(screen.queryByRole('heading', { name: 'Global orders' })).not.toBeInTheDocument();
    expect(screen.getByLabelText('Data namespace')).toHaveValue('REPLAY');
  });

  it('redirects /r/:code/demands to the region stockpile with the mode preserved', async () => {
    stubStockpileRoutes();
    renderWithProviders(<AppRoutes />, {
      route: '/r/SAM-AMZ/demands?mode=REPLAY',
    });

    await waitFor(() =>
      expect(currentLocation()).toBe('/r/SAM-AMZ/stockpile?mode=REPLAY'),
    );
    expect(
      screen.getByRole('heading', { level: 1, name: 'Stockpile' }),
    ).toBeVisible();
    expect(
      screen.queryByRole('heading', { name: 'Regional order ledger' }),
    ).not.toBeInTheDocument();
    expect(screen.getByLabelText('Data namespace')).toHaveValue('REPLAY');
  });

  it('redirects the top-level legacy /demands to the active region stockpile', async () => {
    stubStockpileRoutes();
    renderWithProviders(<AppRoutes />, {
      route: '/demands?mode=REPLAY',
    });

    await waitFor(() =>
      expect(currentLocation()).toBe('/r/SAM-AMZ/stockpile?mode=REPLAY'),
    );
    expect(
      screen.getByRole('heading', { level: 1, name: 'Stockpile' }),
    ).toBeVisible();
  });

  it('replaces the region Procurement demands nav entry with Stockpile and keeps the mode', async () => {
    renderWithProviders(<SideNav activeRegion={SEEDED_REGIONS[0]} />, {
      route: '/r/SAM-AMZ/workspace?mode=REPLAY',
    });

    const nav = screen.getByRole('navigation', { name: 'Primary' });
    const stockpile = within(nav).getByRole('link', { name: 'Stockpile' });
    expect(stockpile).toHaveAttribute('href', '/r/SAM-AMZ/stockpile?mode=REPLAY');
    expect(
      within(nav).queryByRole('link', { name: 'Procurement demands' }),
    ).not.toBeInTheDocument();
  });

  it('replaces the global Orders nav entry with Stockpile', async () => {
    stubStockpileRoutes();
    renderWithProviders(<AppRoutes />, { route: '/global/overview' });

    const nav = await screen.findByRole('navigation', { name: 'Global sections' });
    expect(within(nav).getByRole('link', { name: 'Stockpile' })).toHaveAttribute(
      'href',
      '/global/stockpile',
    );
    expect(
      within(nav).queryByRole('link', { name: 'Orders' }),
    ).not.toBeInTheDocument();
  });
});
