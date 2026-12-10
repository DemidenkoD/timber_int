import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ChangeLogPanel } from '@/changes/ChangeLogPanel';
import type { ChangeSection } from '@/changes/types';
import type { Mode } from '@/lib/api';
import { changePage, changeRow } from '@/changes/testFixtures';

function jsonResponse(
  body: unknown,
  status = 200,
  requestId = 'req-test',
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      'content-type': 'application/json',
      'x-request-id': requestId,
    },
  });
}

function stubFetch(
  handler: (url: URL, call: number) => Response | Promise<Response>,
) {
  const calls: URL[] = [];
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://localhost');
      calls.push(url);
      return handler(url, calls.length);
    },
  );
  vi.stubGlobal('fetch', fetchMock);
  return calls;
}

function renderPanel(
  props: {
    section?: ChangeSection;
    mode?: Mode;
  } = {},
) {
  const onClose = vi.fn();
  render(
    <ChangeLogPanel
      section={props.section ?? 'case'}
      mode={props.mode ?? 'LIVE'}
      onClose={onClose}
    />,
  );
  return { onClose };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('ChangeLogPanel', () => {
  it('renders one row per change with actor, UTC and local time, action, entity and stored snapshots', async () => {
    const calls = stubFetch(() =>
      jsonResponse(changePage({ items: [changeRow()] })),
    );
    renderPanel();

    const dialog = await screen.findByRole('dialog', {
      name: /case change log/i,
    });
    expect(
      await within(dialog).findByText('ops.manager'),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText('2026-12-09 10:00:00 UTC'),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByTitle("Rendered in your browser's local time zone"),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText('case.transitioned'),
    ).toBeInTheDocument();
    expect(within(dialog).getByTestId('change-entity')).toHaveTextContent(
      'case · 22222222…',
    );
    expect(within(dialog).getByTestId('change-before')).toHaveTextContent(
      '"status": "OPEN"',
    );
    expect(within(dialog).getByTestId('change-after')).toHaveTextContent(
      '"status": "IN_PROGRESS"',
    );
    expect(within(dialog).getAllByTestId('change-row')).toHaveLength(1);

    expect(calls[0]?.pathname).toBe('/api/v1/changes');
    expect(calls[0]?.searchParams.get('entity_type')).toBe('case');
    expect(calls[0]?.searchParams.get('mode')).toBe('LIVE');
    expect(calls[0]?.searchParams.get('limit')).toBe('25');
    expect(calls[0]?.searchParams.get('offset')).toBe('0');
  });

  it('uses entity_type=stockpile for the Stockpile panel and carries REPLAY', async () => {
    const calls = stubFetch(() =>
      jsonResponse(
        changePage({ mode: 'REPLAY', items: [], count: 0, next_offset: null }),
      ),
    );
    renderPanel({ section: 'stockpile', mode: 'REPLAY' });

    const dialog = await screen.findByRole('dialog', {
      name: /stockpile change log/i,
    });
    expect(
      await within(dialog).findByText('No changes recorded'),
    ).toBeInTheDocument();
    expect(calls[0]?.searchParams.get('entity_type')).toBe('stockpile');
    expect(calls[0]?.searchParams.get('mode')).toBe('REPLAY');
  });

  it('widens to all audited domain changes by removing the entity_type filter', async () => {
    const calls = stubFetch(() =>
      jsonResponse(changePage({ items: [], count: 0, next_offset: null })),
    );
    const user = userEvent.setup();
    renderPanel();

    const dialog = await screen.findByRole('dialog', {
      name: /case change log/i,
    });
    await within(dialog).findByText('No changes recorded');
    expect(calls[0]?.searchParams.get('entity_type')).toBe('case');

    await user.click(
      within(dialog).getByRole('checkbox', {
        name: /widen to all audited domain changes/i,
      }),
    );

    await waitFor(() => expect(calls).toHaveLength(2));
    expect(calls[1]?.searchParams.get('entity_type')).toBeNull();
    expect(calls[1]?.searchParams.get('mode')).toBe('LIVE');
    expect(
      await within(dialog).findByText('Widened: all audited domain changes'),
    ).toBeInTheDocument();
  });

  it('renders SYSTEM and AI actors honestly and null snapshots as empty, not {}', async () => {
    stubFetch(() =>
      jsonResponse(
        changePage({
          items: [
            changeRow({
              id: 'row-system',
              actor: { type: 'SYSTEM', id: null, username: null },
              before: null,
              after: { desired_m3: 120 },
            }),
            changeRow({
              id: 'row-ai',
              actor: { type: 'AI', id: null, username: null },
              action: 'stock.consumed',
              entity: { type: 'stockpile', id: null },
              before: null,
              after: null,
            }),
          ],
        }),
      ),
    );
    renderPanel({ section: 'stockpile', mode: 'LIVE' });

    const dialog = await screen.findByRole('dialog', {
      name: /stockpile change log/i,
    });
    await within(dialog).findByText('SYSTEM');
    const rows = within(dialog).getAllByTestId('change-row');
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByText('SYSTEM')).toBeInTheDocument();
    expect(within(rows[1]!).getByText('AI')).toBeInTheDocument();
    expect(within(rows[0]!).getByTestId('change-before')).toHaveTextContent(
      '— no snapshot recorded',
    );
    expect(within(rows[0]!).queryByText('{}')).not.toBeInTheDocument();
    expect(within(rows[1]!).getByTestId('change-after')).toHaveTextContent(
      '— no snapshot recorded',
    );
    expect(rows[1]).toHaveTextContent('stockpile · —');
  });

  it('pages with next_offset, appends rows and states the end of the log', async () => {
    const calls = stubFetch((_url, call) =>
      call === 1
        ? jsonResponse(
            changePage({
              items: [changeRow({ id: 'row-1', action: 'case.created' })],
              count: 1,
              next_offset: 25,
            }),
          )
        : jsonResponse(
            changePage({
              items: [changeRow({ id: 'row-2', action: 'case.updated' })],
              count: 1,
              next_offset: null,
            }),
          ),
    );
    const user = userEvent.setup();
    renderPanel();

    const dialog = await screen.findByRole('dialog', {
      name: /case change log/i,
    });
    await within(dialog).findByText('case.created');
    expect(
      within(dialog).getByText(/More changes may exist/),
    ).toBeInTheDocument();

    await user.click(
      within(dialog).getByRole('button', { name: 'Load more' }),
    );

    await within(dialog).findByText('case.updated');
    expect(calls[1]?.searchParams.get('offset')).toBe('25');
    expect(calls[1]?.searchParams.get('limit')).toBe('25');
    expect(
      within(dialog).getByTestId('change-log-end'),
    ).toHaveTextContent('End of the log — the server reported no further pages.');
    expect(
      within(dialog).queryByRole('button', { name: 'Load more' }),
    ).not.toBeInTheDocument();
    expect(within(dialog).getAllByTestId('change-row')).toHaveLength(2);
  });

  it('shows the empty state with the active mode and section filter', async () => {
    stubFetch(() =>
      jsonResponse(changePage({ items: [], count: 0, next_offset: null })),
    );
    renderPanel();

    expect(
      await screen.findByText('No changes recorded'),
    ).toBeInTheDocument();
    expect(screen.getByText('LIVE namespace')).toBeInTheDocument();
    expect(
      screen.getByText(/with the section filter is on \(entity_type=case\)/),
    ).toBeInTheDocument();
    expect(screen.getByText(/not an all-clear/)).toBeInTheDocument();
  });

  it('shows a network error with the request ID and retries', async () => {
    let calls = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        calls += 1;
        if (calls === 1) throw new TypeError('Failed to fetch');
        return jsonResponse(changePage());
      }),
    );
    const user = userEvent.setup();
    renderPanel();

    expect(
      await screen.findByText('Change log could not be loaded'),
    ).toBeInTheDocument();
    expect(screen.getByText(/Request ID:/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Retry' }));

    expect(await screen.findByText('ops.manager')).toBeInTheDocument();
    expect(calls).toBe(2);
  });

  it('renders a 403 as a permission result, never as an empty log', async () => {
    stubFetch(() =>
      jsonResponse(
        {
          code: 'FORBIDDEN',
          message: 'Admin or manager role required.',
          request_id: 'req-403',
        },
        403,
        'req-403',
      ),
    );
    renderPanel();

    expect(
      await screen.findByText('Change log access refused (403)'),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Admin or manager role required/),
    ).toBeInTheDocument();
    expect(screen.getByText('req-403')).toBeInTheDocument();
    expect(screen.queryByText('No changes recorded')).not.toBeInTheDocument();
    expect(screen.getByText(/This is a permission result, not an empty log/)).toBeInTheDocument();
  });

  it('renders a 422 time-range rejection truthfully', async () => {
    stubFetch(() =>
      jsonResponse(
        {
          code: 'VALIDATION_ERROR',
          message: 'since must be before until',
          request_id: 'req-422',
        },
        422,
      ),
    );
    renderPanel();

    expect(
      await screen.findByText('Filters rejected by the server (422)'),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/since must be before until/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Clear action and time filters' }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Retry' }),
    ).not.toBeInTheDocument();
  });

  it('ignores unknown envelope and row fields', async () => {
    const raw = {
      ...changePage(),
      extra_envelope_field: 'LEAK-ENVELOPE',
      items: [{ ...changeRow(), extra_row_field: 'LEAK-ROW' }],
    };
    stubFetch(() => jsonResponse(raw));
    renderPanel();

    expect(await screen.findByText('ops.manager')).toBeInTheDocument();
    expect(screen.queryByText(/LEAK/)).not.toBeInTheDocument();
  });

  it('shows a loading state while the first page is pending', () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => new Promise<Response>(() => undefined)),
    );
    renderPanel();
    expect(screen.getByText('Loading change log')).toBeInTheDocument();
  });

  it('refuses to claim the end of the log when next_offset is missing', async () => {
    const { next_offset: _omitted, ...raw } = changePage();
    stubFetch(() => jsonResponse(raw));
    renderPanel();

    expect(
      await screen.findByText('Change log could not be loaded'),
    ).toBeInTheDocument();
    expect(screen.queryByText(/End of the log/)).not.toBeInTheDocument();
  });

  it('is a labelled modal dialog that closes on Escape', async () => {
    stubFetch(() => jsonResponse(changePage()));
    const { onClose } = renderPanel();
    const user = userEvent.setup();

    const dialog = await screen.findByRole('dialog', {
      name: /case change log/i,
    });
    expect(dialog).toHaveAttribute('aria-modal', 'true');

    await user.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
