import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppRoutes } from '@/App';
import { demoUser, makeAuthValue, renderWithProviders } from '@/test/render';
import {
  notificationsBody,
  regionRecords,
  regionStockList,
} from '@/pages/stockpile/testFixtures';
import { changePage, changeRow } from '@/changes/testFixtures';

interface RecordedCall {
  url: URL;
  method: string;
}

interface StubOptions {
  directory?: (url: URL, call: number) => Response | Promise<Response>;
  regionStock?: (url: URL, call: number) => Response | Promise<Response>;
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      'content-type': 'application/json',
      'x-request-id': 'server-request-id',
    },
  });
}

function stubRegionFetch(options: StubOptions = {}) {
  const calls = {
    directory: [] as RecordedCall[],
    regionStock: [] as RecordedCall[],
    changes: [] as URL[],
  };
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    const pathname = url.pathname.replace(/^\/api\/v1/, '');
    const method = (init?.method ?? 'GET').toUpperCase();
    const call: RecordedCall = { url, method };

    if (pathname === '/regions' && method === 'GET') {
      calls.directory.push(call);
      return options.directory
        ? options.directory(url, calls.directory.length)
        : json(regionRecords(url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE'));
    }
    if (/^\/regions\/[^/]+\/stockpiles$/.test(pathname) && method === 'GET') {
      calls.regionStock.push(call);
      return options.regionStock
        ? options.regionStock(url, calls.regionStock.length)
        : json(
            regionStockList({
              mode: url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE',
            }),
          );
    }
    if (pathname === '/notifications') return json(notificationsBody());
    if (pathname === '/changes') {
      calls.changes.push(url);
      return json(
        changePage({
          mode: url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE',
          items: [
            changeRow({
              action: 'stock.corrected',
              entity: { type: 'stockpile', id: 'stockpile-1' },
            }),
          ],
        }),
      );
    }
    return json(
      { code: 'NOT_FOUND', message: `No stub for ${method} ${pathname}`, request_id: 'stub' },
      404,
    );
  });
  vi.stubGlobal('fetch', fetchMock);
  return calls;
}

function renderRegion(
  route = '/r/SAM-AMZ/stockpile',
  auth = makeAuthValue({ user: { ...demoUser, roles: ['manager'] } }),
) {
  return renderWithProviders(<AppRoutes />, { route, auth });
}

function currentLocation(): string {
  return screen.getByTestId('location').textContent ?? '';
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('RegionStockpilePage', () => {
  it('projects the global list to species and desired only, with the global-plan note', async () => {
    const calls = stubRegionFetch();
    renderRegion();

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Stockpile' }),
    ).toBeVisible();
    const table = await screen.findByRole('table', {
      name: 'Amazon stock targets',
    });
    expect(within(table).getByRole('columnheader', { name: 'Species' })).toBeVisible();
    expect(within(table).getByRole('columnheader', { name: 'Desired' })).toBeVisible();
    for (const hidden of ['In stock', 'On the road', 'Potential', 'To acquire']) {
      expect(
        within(table).queryByRole('columnheader', { name: hidden }),
      ).not.toBeInTheDocument();
    }

    const first = within(table).getByTestId('region-stockpile-row-species-1');
    expect(within(first).getByText('Swietenia macrophylla')).toBeVisible();
    expect(within(first).getByText('Big-leaf mahogany · SWI-MAC')).toBeVisible();
    expect(within(first).getByText('100 m³')).toBeVisible();

    const second = within(table).getByTestId('region-stockpile-row-species-2');
    expect(within(second).getByText('No common name · HND-IPE')).toBeVisible();
    expect(within(second).getByText('35.5 m³')).toBeVisible();

    expect(
      screen.getByText(/The stockpile plan is global/),
    ).toBeVisible();
    expect(
      screen.getByText(/no stock quantity is attributed to Amazon/),
    ).toBeVisible();
    expect(
      screen.getByText(/read-only for every role, including ADMIN and MANAGER/i),
    ).toBeVisible();

    // The backend UUID is resolved from the existing region directory, never
    // guessed from the code.
    expect(calls.regionStock[0]!.url.pathname).toBe(
      '/api/v1/regions/region-amz/stockpiles',
    );
    expect(calls.regionStock[0]!.url.searchParams.get('mode')).toBe('LIVE');

    const globalLink = screen.getByRole('link', {
      name: 'Open the global stockpile (editable target)',
    });
    expect(globalLink).toHaveAttribute('href', '/global/stockpile');
  });

  it('never offers an edit to a manager or an admin on the region surface', async () => {
    for (const role of ['manager', 'admin'] as const) {
      stubRegionFetch();
      const view = renderRegion('/r/SAM-AMZ/stockpile', makeAuthValue({
        user: { ...demoUser, roles: [role] },
      }));
      await screen.findByRole('table', { name: 'Amazon stock targets' });

      expect(
        screen.queryByRole('button', { name: /Edit desired target/ }),
      ).not.toBeInTheDocument();
      expect(screen.queryByLabelText(/Desired volume/)).not.toBeInTheDocument();
      expect(screen.getByText(/To change a desired target, use the/)).toBeVisible();
      view.unmount();
      vi.unstubAllGlobals();
    }
  });

  it('renders an empty projection as an explicit empty state, not an error', async () => {
    stubRegionFetch({
      regionStock: () =>
        json(
          regionStockList({
            items: [],
            count: 0,
          }),
        ),
    });
    renderRegion();

    expect(
      await screen.findByRole('heading', {
        name: 'No stock targets in this namespace',
      }),
    ).toBeVisible();
    expect(screen.getByText(/empty projection, not an all-clear/)).toBeVisible();
    expect(
      screen.queryByRole('heading', { name: 'Region stock targets could not be loaded' }),
    ).not.toBeInTheDocument();
  });

  it('handles an unknown region code without calling the spatial stock endpoint', async () => {
    const calls = stubRegionFetch({
      directory: () =>
        json(regionRecords().filter((region) => region.code !== 'SAM-AMZ')),
    });
    renderRegion();

    expect(
      await screen.findByRole('heading', {
        name: 'Region is not available in this namespace',
      }),
    ).toBeVisible();
    expect(screen.getByText(/this is not an all-clear/)).toBeVisible();
    expect(calls.regionStock).toHaveLength(0);
  });

  it('surfaces a 404 from the region stockpile endpoint with the existing error state', async () => {
    stubRegionFetch({
      regionStock: () =>
        json(
          {
            code: 'NOT_FOUND',
            message: 'Unknown region in this mode',
            request_id: 'req-region-404',
          },
          404,
        ),
    });
    renderRegion();

    expect(
      await screen.findByRole('heading', { name: 'Region stockpile was not found' }),
    ).toBeVisible();
    expect(screen.getByText('Unknown region in this mode')).toBeVisible();
    expect(screen.getByText('req-region-404')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeVisible();
  });

  it('refetches the projection when the mode changes and preserves ?mode=REPLAY', async () => {
    const calls = stubRegionFetch();
    const user = userEvent.setup();
    renderRegion('/r/SAM-AMZ/stockpile?mode=REPLAY');

    await screen.findByRole('table', { name: 'Amazon stock targets' });
    expect(calls.regionStock[0]!.url.searchParams.get('mode')).toBe('REPLAY');

    await user.selectOptions(screen.getByLabelText('Data namespace'), 'LIVE');
    await waitFor(() => expect(calls.regionStock).toHaveLength(2));
    expect(calls.regionStock[1]!.url.searchParams.get('mode')).toBe('LIVE');
    expect(calls.regionStock[1]!.url.pathname).toBe(
      '/api/v1/regions/region-amz/stockpiles',
    );
    expect(currentLocation()).toBe('/r/SAM-AMZ/stockpile');
  });

  it('refetches when the active region changes through the destination switcher', async () => {
    const calls = stubRegionFetch();
    const user = userEvent.setup();
    renderRegion();

    await screen.findByRole('table', { name: 'Amazon stock targets' });
    expect(calls.regionStock[0]!.url.pathname).toBe(
      '/api/v1/regions/region-amz/stockpiles',
    );

    await user.click(
      within(screen.getByRole('tablist', { name: 'Destinations' })).getByRole(
        'tab',
        { name: /Gulf/ },
      ),
    );

    await waitFor(() => expect(currentLocation()).toBe('/r/LAT-GULF/stockpile'));
    await waitFor(() =>
      expect(
        calls.regionStock.some(
          (call) => call.url.pathname === '/api/v1/regions/region-gulf/stockpiles',
        ),
      ).toBe(true),
    );
    expect(
      await screen.findByRole('table', { name: 'Gulf stock targets' }),
    ).toBeVisible();
  });

  it('shows the stockpile change-log trigger to a manager and requests stockpile entities', async () => {
    const calls = stubRegionFetch();
    const user = userEvent.setup();
    renderRegion();
    await screen.findByRole('table', { name: 'Amazon stock targets' });

    await user.click(screen.getByRole('button', { name: 'Change log' }));

    const dialog = await screen.findByRole('dialog', {
      name: /stockpile change log/i,
    });
    expect(await within(dialog).findByText('ops.manager')).toBeInTheDocument();
    await waitFor(() => expect(calls.changes).toHaveLength(1));
    expect(calls.changes[0]?.searchParams.get('entity_type')).toBe('stockpile');
    expect(calls.changes[0]?.searchParams.get('mode')).toBe('LIVE');
  });
});
