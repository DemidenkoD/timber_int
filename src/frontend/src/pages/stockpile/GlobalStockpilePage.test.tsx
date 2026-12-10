import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppRoutes } from '@/App';
import { demoUser, makeAuthValue, renderWithProviders } from '@/test/render';
import { stockList, stockRow, stockTotals, movement, movementList, notificationsBody } from '@/pages/stockpile/testFixtures';
import { changePage, changeRow } from '@/changes/testFixtures';

interface RecordedCall {
  url: URL;
  method: string;
  body: unknown;
}

interface StubOptions {
  list?: (url: URL, call: number) => Response | Promise<Response>;
  patch?: (url: URL, body: unknown, call: number) => Response | Promise<Response>;
  history?: (url: URL, call: number) => Response | Promise<Response>;
  create?: (url: URL, body: unknown, call: number) => Response | Promise<Response>;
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

function stubStockpileFetch(options: StubOptions = {}) {
  const calls = {
    list: [] as RecordedCall[],
    patch: [] as RecordedCall[],
    history: [] as RecordedCall[],
    create: [] as RecordedCall[],
    changes: [] as URL[],
  };
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    const pathname = url.pathname.replace(/^\/api\/v1/, '');
    const method = (init?.method ?? 'GET').toUpperCase();
    const body =
      typeof init?.body === 'string' ? (JSON.parse(init.body) as unknown) : undefined;
    const call: RecordedCall = { url, method, body };

    if (pathname === '/notifications') return json(notificationsBody());
    if (pathname === '/changes') {
      calls.changes.push(url);
      return json(
        changePage({
          mode: url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE',
          items: [
            changeRow({
              action: 'stock.desired_updated',
              entity: { type: 'stockpile', id: 'stockpile-1' },
            }),
          ],
        }),
      );
    }
    if (pathname === '/stockpiles' && method === 'GET') {
      calls.list.push(call);
      return options.list
        ? options.list(url, calls.list.length)
        : json(stockList());
    }
    if (/^\/stockpiles\/[^/]+$/.test(pathname) && method === 'PATCH') {
      calls.patch.push(call);
      return options.patch
        ? options.patch(url, body, calls.patch.length)
        : json(stockRow());
    }
    if (/^\/stockpiles\/[^/]+\/movements$/.test(pathname) && method === 'GET') {
      calls.history.push(call);
      return options.history
        ? options.history(url, calls.history.length)
        : json(movementList());
    }
    if (/^\/stockpiles\/[^/]+\/movements$/.test(pathname) && method === 'POST') {
      calls.create.push(call);
      return options.create
        ? options.create(url, body, calls.create.length)
        : json(movement(), 201);
    }
    return json({ code: 'NOT_FOUND', message: `No stub for ${method} ${pathname}` }, 404);
  });
  vi.stubGlobal('fetch', fetchMock);
  return calls;
}

function managerAuth() {
  return makeAuthValue({ user: { ...demoUser, roles: ['manager'] } });
}

function adminAuth() {
  return makeAuthValue({ user: { ...demoUser, roles: ['admin'] } });
}

function renderGlobal(
  route = '/global/stockpile',
  auth = managerAuth(),
) {
  return renderWithProviders(<AppRoutes />, { route, auth });
}

async function openDetail() {
  const user = userEvent.setup();
  await user.click(
    screen.getByRole('button', {
      name: 'Open stock details for Swietenia macrophylla',
    }),
  );
  return { user, dialog: await screen.findByRole('dialog') };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('GlobalStockpilePage', () => {
  it('renders species identity, the five quantities and server totals from the response', async () => {
    stubStockpileFetch({
      list: () =>
        json(
          stockList({
            totals: stockTotals({
              desired_m3: 250,
              in_stock_m3: 90,
              on_the_road_m3: 35,
              potential_m3: 45,
              to_acquire_m3: 125,
              species_count: 1,
            }),
          }),
        ),
    });
    renderGlobal();

    const stockTable = await screen.findByRole('table', { name: 'Global stockpile' });
    expect(
      within(stockTable).getByRole('columnheader', { name: 'Species' }),
    ).toBeVisible();
    for (const name of ['Desired', 'In stock', 'On the road', 'Potential', 'To acquire']) {
      expect(within(stockTable).getByRole('columnheader', { name })).toBeVisible();
    }

    const row = within(stockTable).getByTestId('stockpile-row-stockpile-1');
    expect(within(row).getByText('Swietenia macrophylla')).toBeVisible();
    expect(within(row).getByText('Big-leaf mahogany · SWI-MAC')).toBeVisible();
    expect(within(row).getByText('100 m³')).toBeVisible();
    expect(within(row).getByText('40 m³')).toBeVisible();
    expect(within(row).getByText('10 m³')).toBeVisible();
    expect(within(row).getByText('20 m³')).toBeVisible();
    expect(within(row).getByText('50 m³')).toBeVisible();

    // Totals come from the envelope, not from summing the rendered rows.
    const totals = within(stockTable).getByRole('row', { name: /Totals · 1 species/ });
    expect(within(totals).getByText('250 m³')).toBeVisible();
    expect(within(totals).getByText('90 m³')).toBeVisible();
    expect(within(totals).getByText('35 m³')).toBeVisible();
    expect(within(totals).getByText('45 m³')).toBeVisible();
    expect(within(totals).getByText('125 m³')).toBeVisible();

    // Potential is a separate series; it is never folded into in stock.
    expect(within(stockTable).queryByText('60 m³')).not.toBeInTheDocument();
  });

  it('shows a negative to_acquire as Surplus with its magnitude and never clamps it', async () => {
    stubStockpileFetch({
      list: () =>
        json(
          stockList({
            items: [
              stockRow({
                to_acquire_m3: -12.5,
                in_stock_m3: 0,
                on_the_road_m3: 12.5,
                potential_m3: 0,
              }),
            ],
            totals: stockTotals({
              desired_m3: 0,
              in_stock_m3: 0,
              on_the_road_m3: 12.5,
              potential_m3: 0,
              to_acquire_m3: -12.5,
            }),
          }),
        ),
    });
    renderGlobal();

    const row = await screen.findByTestId('stockpile-row-stockpile-1');
    const toAcquireCell = within(row).getByTitle(/never clamped/);
    expect(toAcquireCell).toHaveTextContent('Surplus 12.5 m³');
    expect(toAcquireCell).not.toHaveTextContent('0 m³');
    expect(within(row).getByText('Surplus 12.5 m³')).toBeVisible();

    const totals = screen.getByRole('row', { name: /Totals · 1 species/ });
    expect(within(totals).getByText('Surplus 12.5 m³')).toBeVisible();
  });

  it('keeps a specialist read-only and never fetches movement history', async () => {
    const calls = stubStockpileFetch();
    renderGlobal('/global/stockpile', makeAuthValue());

    await screen.findByRole('table', { name: 'Global stockpile' });
    expect(
      screen.queryByRole('button', {
        name: 'Edit desired target for Swietenia macrophylla',
      }),
    ).not.toBeInTheDocument();

    const { dialog } = await openDetail();
    expect(within(dialog).getByText('Desired')).toBeVisible();
    expect(within(dialog).queryByRole('heading', { name: 'Use stock' })).not.toBeInTheDocument();
    expect(
      within(dialog).queryByRole('heading', { name: 'Movement history' }),
    ).not.toBeInTheDocument();
    expect(calls.history).toHaveLength(0);
    expect(calls.create).toHaveLength(0);
  });

  it.each([
    ['manager', managerAuth],
    ['admin', adminAuth],
  ])('offers %s the explicit desired editor with Save and Cancel', async (_role, auth) => {
    stubStockpileFetch();
    const user = userEvent.setup();
    renderGlobal('/global/stockpile', auth());

    await screen.findByRole('table', { name: 'Global stockpile' });
    await user.click(
      screen.getByRole('button', {
        name: 'Edit desired target for Swietenia macrophylla',
      }),
    );
    const editor = screen.getByRole('form', {
      name: 'Edit desired target for Swietenia macrophylla',
    });
    expect(
      within(editor).getByLabelText(
        'Desired volume for Swietenia macrophylla (Big-leaf mahogany) in cubic metres',
      ),
    ).toHaveValue(100);
    expect(within(editor).getByRole('button', { name: 'Save' })).toBeVisible();
    await user.click(within(editor).getByRole('button', { name: 'Cancel' }));
    expect(
      screen.queryByRole('form', {
        name: 'Edit desired target for Swietenia macrophylla',
      }),
    ).not.toBeInTheDocument();
  });

  it('validates empty, negative and over-precision desired values without sending a PATCH', async () => {
    const calls = stubStockpileFetch();
    const user = userEvent.setup();
    renderGlobal();

    await screen.findByRole('table', { name: 'Global stockpile' });
    await user.click(
      screen.getByRole('button', {
        name: 'Edit desired target for Swietenia macrophylla',
      }),
    );
    const editor = screen.getByRole('form', {
      name: 'Edit desired target for Swietenia macrophylla',
    });
    const input = within(editor).getByLabelText(
      'Desired volume for Swietenia macrophylla (Big-leaf mahogany) in cubic metres',
    );
    const save = within(editor).getByRole('button', { name: 'Save' });

    await user.clear(input);
    await user.click(save);
    expect(within(editor).getByText('Enter a desired volume in m³.')).toBeVisible();

    await user.type(input, '-1');
    await user.click(save);
    expect(
      within(editor).getByText('Desired volume cannot be negative.'),
    ).toBeVisible();

    await user.clear(input);
    await user.type(input, '1.2345');
    await user.click(save);
    expect(
      within(editor).getByText('Use at most 3 decimal places (0.001 m³ precision).'),
    ).toBeVisible();

    expect(calls.patch).toHaveLength(0);
  });

  it('saves desired explicitly, shows pending state, then re-reads the list', async () => {
    let resolvePatch: ((response: Response) => void) | undefined;
    const calls = stubStockpileFetch({
      list: (_url, call) =>
        json(
          call === 1
            ? stockList()
            : stockList({
                items: [stockRow({ desired_m3: 120, to_acquire_m3: 70 })],
                totals: stockTotals({ desired_m3: 120, to_acquire_m3: 70 }),
              }),
        ),
      patch: (_url, _body) =>
        new Promise<Response>((resolve) => {
          resolvePatch = resolve;
        }),
    });
    const user = userEvent.setup();
    renderGlobal();

    await screen.findByRole('table', { name: 'Global stockpile' });
    await user.click(
      screen.getByRole('button', {
        name: 'Edit desired target for Swietenia macrophylla',
      }),
    );
    const editor = screen.getByRole('form', {
      name: 'Edit desired target for Swietenia macrophylla',
    });
    const input = within(editor).getByLabelText(
      'Desired volume for Swietenia macrophylla (Big-leaf mahogany) in cubic metres',
    );
    await user.clear(input);
    await user.type(input, '120');
    await user.click(within(editor).getByRole('button', { name: 'Save' }));

    await waitFor(() =>
      expect(within(editor).getByRole('button', { name: 'Save' })).toHaveAttribute(
        'aria-busy',
        'true',
      ),
    );
    expect(calls.patch).toHaveLength(1);
    expect(calls.patch[0]!.method).toBe('PATCH');
    expect(calls.patch[0]!.url.searchParams.get('mode')).toBe('LIVE');
    expect(calls.patch[0]!.body).toEqual({ desired_m3: 120 });

    await act(async () => {
      resolvePatch?.(
        json(stockRow({ desired_m3: 120, to_acquire_m3: 70 })),
      );
    });

    await screen.findByText(
      /Desired target saved for Swietenia macrophylla \(Big-leaf mahogany\)/,
    );
    await waitFor(() => expect(calls.list).toHaveLength(2));
    const row = screen.getByTestId('stockpile-row-stockpile-1');
    expect(within(row).getByText('120 m³')).toBeVisible();
  });

  it('surfaces a desired save error with the server request id and re-reads only on request', async () => {
    const calls = stubStockpileFetch({
      patch: () =>
        json(
          {
            code: 'VALIDATION_ERROR',
            message: 'desired_m3 must have at most 3 decimal places',
            request_id: 'req-desired-422',
          },
          422,
        ),
    });
    const user = userEvent.setup();
    renderGlobal();

    await screen.findByRole('table', { name: 'Global stockpile' });
    await user.click(
      screen.getByRole('button', {
        name: 'Edit desired target for Swietenia macrophylla',
      }),
    );
    const editor = screen.getByRole('form', {
      name: 'Edit desired target for Swietenia macrophylla',
    });
    const input = within(editor).getByLabelText(
      'Desired volume for Swietenia macrophylla (Big-leaf mahogany) in cubic metres',
    );
    await user.clear(input);
    await user.type(input, '120');
    await user.click(within(editor).getByRole('button', { name: 'Save' }));

    expect(
      await within(editor).findByText('desired_m3 must have at most 3 decimal places'),
    ).toBeVisible();
    expect(within(editor).getByText('req-desired-422')).toBeVisible();
    expect(calls.patch).toHaveLength(1);

    await user.click(within(editor).getByRole('button', { name: 'Re-read stock' }));
    await waitFor(() => expect(calls.list).toHaveLength(2));
    expect(calls.patch).toHaveLength(1);
    expect(
      screen.queryByRole('form', {
        name: 'Edit desired target for Swietenia macrophylla',
      }),
    ).not.toBeInTheDocument();
  });

  it('previews the resulting in-stock figure and posts a negative production use', async () => {
    const calls = stubStockpileFetch({
      list: (_url, call) =>
        json(
          call === 1
            ? stockList()
            : stockList({
                items: [stockRow({ in_stock_m3: 36, to_acquire_m3: 54 })],
                totals: stockTotals({ in_stock_m3: 36, to_acquire_m3: 54 }),
              }),
        ),
    });
    const { user, dialog } = await (async () => {
      renderGlobal();
      await screen.findByRole('table', { name: 'Global stockpile' });
      return openDetail();
    })();

    const form = within(dialog).getByRole('form', { name: /Use stock for/ });
    await user.type(
      within(form).getByLabelText('Quantity to use (m³)'),
      '4',
    );
    await user.type(
      within(form).getByLabelText('Reason (3–500 characters)'),
      'Production batch',
    );
    await user.type(
      within(form).getByLabelText('Note (optional, up to 500 characters)'),
      'Batch A',
    );

    expect(within(form).getByText(/In stock after use:/)).toHaveTextContent(
      'In stock after use: 36 m³',
    );
    await user.click(within(form).getByRole('button', { name: 'Confirm use' }));

    await screen.findByText(/Recorded 4 m³ of production use/);
    expect(calls.create).toHaveLength(1);
    expect(calls.create[0]!.url.searchParams.get('mode')).toBe('LIVE');
    expect(calls.create[0]!.body).toEqual({
      quantity_m3: -4,
      kind: 'PRODUCTION_USE',
      reason: 'Production batch',
      note: 'Batch A',
    });
    // The stock row and history are re-read after the write.
    await waitFor(() => expect(calls.list).toHaveLength(2));
    await waitFor(() => expect(calls.history.length).toBeGreaterThanOrEqual(2));
  });

  it('refuses a use-stock quantity above the available floor before submit', async () => {
    const calls = stubStockpileFetch();
    renderGlobal();
    await screen.findByRole('table', { name: 'Global stockpile' });
    const { user, dialog } = await openDetail();

    const form = within(dialog).getByRole('form', { name: /Use stock for/ });
    await user.type(within(form).getByLabelText('Quantity to use (m³)'), '50');
    await user.type(
      within(form).getByLabelText('Reason (3–500 characters)'),
      'Too much',
    );

    expect(within(form).getByText(/This would take stock below zero by 10 m³/)).toBeVisible();
    expect(within(form).getByRole('button', { name: 'Confirm use' })).toBeDisabled();
    expect(calls.create).toHaveLength(0);
  });

  it('handles 409 INSUFFICIENT_STOCK with the refreshed available volume and no blind retry', async () => {
    const calls = stubStockpileFetch({
      list: (_url, call) =>
        json(
          call === 1
            ? stockList()
            : stockList({
                items: [stockRow({ in_stock_m3: 3, to_acquire_m3: 87 })],
                totals: stockTotals({ in_stock_m3: 3, to_acquire_m3: 87 }),
              }),
        ),
      create: () =>
        json(
          {
            code: 'INSUFFICIENT_STOCK',
            message: 'The movement would make in_stock_m3 negative',
            request_id: 'req-insufficient',
          },
          409,
        ),
    });
    renderGlobal();
    await screen.findByRole('table', { name: 'Global stockpile' });
    const { user, dialog } = await openDetail();

    const form = within(dialog).getByRole('form', { name: /Use stock for/ });
    await user.type(within(form).getByLabelText('Quantity to use (m³)'), '10');
    await user.type(
      within(form).getByLabelText('Reason (3–500 characters)'),
      'Overdraw',
    );
    await user.click(within(form).getByRole('button', { name: 'Confirm use' }));

    const conflict = await screen.findByTestId('insufficient-stock');
    expect(conflict).toHaveTextContent('The movement would make in_stock_m3 negative');
    expect(conflict).toHaveTextContent('Available in stock: 3 m³');
    expect(conflict).toHaveTextContent('requested: 10 m³');
    expect(conflict).toHaveTextContent('shortfall: 7 m³');
    expect(within(conflict).getByText('req-insufficient')).toBeVisible();
    expect(within(conflict).getByText(/blind retry of the same request is not offered/)).toBeVisible();
    expect(within(form).queryByRole('button', { name: 'Confirm use' })).not.toBeInTheDocument();
    expect(within(form).getByRole('button', { name: 'Re-read stock' })).toBeVisible();
    expect(calls.create).toHaveLength(1);
    await waitFor(() => expect(calls.list).toHaveLength(2));
  });

  it('posts exactly one opposite positive CORRECTION for an un-reversed production use', async () => {
    const calls = stubStockpileFetch({
      history: () =>
        json(
          movementList([
            movement({ id: 'movement-use', quantity_m3: -4 }),
            movement({
              id: 'movement-correction',
              quantity_m3: 2,
              kind: 'CORRECTION',
              reason: 'Earlier reversal',
              reversal_of_id: 'movement-old',
            }),
            movement({ id: 'movement-old', quantity_m3: -2, reason: 'Old draw' }),
          ]),
        ),
    });
    renderGlobal();
    await screen.findByRole('table', { name: 'Global stockpile' });
    const { user, dialog } = await openDetail();

    expect(
      within(dialog).queryByRole('button', { name: 'Correct movement movement-old' }),
    ).not.toBeInTheDocument();

    const correctionRow = within(dialog).getByTestId('movement-movement-correction');
    const oldRow = within(dialog).getByTestId('movement-movement-old');
    expect(
      within(correctionRow).getByRole('button', { name: 'Reverses movement movement-old' }),
    ).toBeVisible();
    expect(
      within(oldRow).getByRole('button', {
        name: 'Reversed by movement movement-correction',
      }),
    ).toBeVisible();
    await user.click(
      within(correctionRow).getByRole('button', { name: 'Reverses movement movement-old' }),
    );
    expect(oldRow).toHaveFocus();

    await user.click(
      within(dialog).getByRole('button', { name: 'Correct movement movement-use' }),
    );
    const form = within(dialog).getByRole('form', {
      name: 'Correction for movement movement-use',
    });
    await user.type(
      within(form).getByLabelText('Correction reason (3–500 characters)'),
      'Wrong batch',
    );
    await user.click(within(form).getByRole('button', { name: 'Confirm correction' }));

    await screen.findByText(/Correction recorded for movement movement-use/);
    expect(calls.create).toHaveLength(1);
    expect(calls.create[0]!.body).toEqual({
      quantity_m3: 4,
      kind: 'CORRECTION',
      reason: 'Wrong batch',
      reversal_of_id: 'movement-use',
    });
  });

  it('pages movement history with next_offset and appends the next page', async () => {
    const calls = stubStockpileFetch({
      history: (_url, call) =>
        json(
          call === 1
            ? movementList([movement({ id: 'movement-1' })], 50)
            : movementList(
                [movement({ id: 'movement-2', reason: 'Second page draw' })],
                null,
              ),
        ),
    });
    renderGlobal();
    await screen.findByRole('table', { name: 'Global stockpile' });
    const { user, dialog } = await openDetail();

    await screen.findByText('movement-1');
    await user.click(within(dialog).getByRole('button', { name: 'Load more movements' }));

    expect(await screen.findByText('Second page draw')).toBeVisible();
    expect(calls.history).toHaveLength(2);
    expect(calls.history[1]!.url.searchParams.get('offset')).toBe('50');
    expect(
      within(dialog).queryByRole('button', { name: 'Load more movements' }),
    ).not.toBeInTheDocument();
  });

  it('passes the mode to every stockpile call and refetches when the namespace changes', async () => {
    const calls = stubStockpileFetch();
    const user = userEvent.setup();
    renderGlobal('/global/stockpile?mode=REPLAY');

    await screen.findByRole('table', { name: 'Global stockpile' });
    expect(calls.list[0]!.url.searchParams.get('mode')).toBe('REPLAY');

    await user.selectOptions(screen.getByLabelText('Data namespace'), 'LIVE');
    await waitFor(() => expect(calls.list).toHaveLength(2));
    expect(calls.list[1]!.url.searchParams.get('mode')).toBe('LIVE');
    expect(currentLocation()).toBe('/global/stockpile');
  });

  it('discloses unattributed CLOSED acquisitions only when the totals are non-zero', async () => {
    stubStockpileFetch({
      list: () =>
        json(
          stockList({
            totals: stockTotals({
              unattributed_closed_cases: 2,
              unattributed_acquired_m3: 7.5,
            }),
          }),
        ),
    });
    const first = renderGlobal();
    await screen.findByTestId('unattributed-disclosure');
    const disclosure = screen.getByTestId('unattributed-disclosure');
    expect(disclosure).toHaveTextContent('2 CLOSED cases');
    expect(disclosure).toHaveTextContent('7.5 m³');
    expect(disclosure).toHaveTextContent(/not guessed into any row or total above/);
    first.unmount();

    stubStockpileFetch();
    renderGlobal();
    await screen.findByRole('table', { name: 'Global stockpile' });
    expect(screen.queryByTestId('unattributed-disclosure')).not.toBeInTheDocument();
  });

  it('opens the stockpile-scoped change log for a manager', async () => {
    const calls = stubStockpileFetch();
    const user = userEvent.setup();
    renderGlobal();
    await screen.findByRole('table', { name: 'Global stockpile' });

    await user.click(screen.getByRole('button', { name: 'Change log' }));

    const dialog = await screen.findByRole('dialog', {
      name: /stockpile change log/i,
    });
    expect(await within(dialog).findByText('ops.manager')).toBeInTheDocument();
    await waitFor(() => expect(calls.changes).toHaveLength(1));
    expect(calls.changes[0]?.searchParams.get('entity_type')).toBe('stockpile');
    expect(calls.changes[0]?.searchParams.get('mode')).toBe('LIVE');
  });

  it('does not show the change-log trigger to a specialist', async () => {
    stubStockpileFetch();
    renderGlobal(
      '/global/stockpile',
      makeAuthValue({ user: { ...demoUser, roles: ['specialist'] } }),
    );
    await screen.findByRole('table', { name: 'Global stockpile' });
    expect(
      screen.queryByRole('button', { name: 'Change log' }),
    ).not.toBeInTheDocument();
  });
});

function currentLocation(): string {
  return screen.getByTestId('location').textContent ?? '';
}
