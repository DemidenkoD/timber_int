import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { NotificationRecord } from '@/lib/api';
import { NotificationBell } from '@/components/notifications/NotificationBell';
import {
  notificationEntityLabel,
  notificationHref,
} from '@/components/notifications/labels';


function notification(
  overrides: Partial<NotificationRecord> = {},
): NotificationRecord {
  return {
    id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
    type: 'ALERT_NEW',
    category: 'ALERTS',
    entity_type: 'WEATHER_ALERT',
    entity_id: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
    read_at: null,
    created_at: '2026-12-06T09:00:00Z',
    mode: 'LIVE',
    unread: true,
    ...overrides,
  };
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

interface HandlerOptions {
  unreadTotal?: number;
  /** Server's authoritative count after a successful single mark-read. */
  unreadAfterRead?: number;
  items?: NotificationRecord[];
  total?: number;
  readStatus?: number;
}

function mockApi(options: HandlerOptions = {}) {
  const unreadTotal = options.unreadTotal ?? 3;
  const items = options.items ?? [
    notification(),
    notification({
      id: 'cccccccc-cccc-cccc-cccc-cccccccccccc',
      type: 'APPROVAL_REQUEST',
      category: 'APPROVALS',
      entity_type: 'ACQUISITION_OPPORTUNITY',
      entity_id: 'dddddddd-dddd-dddd-dddd-dddddddddddd',
      created_at: '2026-12-06T08:00:00Z',
    }),
  ];
  const total = options.total ?? items.length;
  let currentUnread = unreadTotal;

  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
      const url = String(input);
      const method = init?.method ?? 'GET';

      if (method === 'POST' && url.includes('/notifications/read-all')) {
        const updated = items.filter((item) => item.unread).length;
        currentUnread = 0;
        return json({
          updated,
          unread_total: 0,
          read_at: '2026-12-06T10:00:00Z',
        });
      }

      if (method === 'POST' && /\/notifications\/[^/]+\/read/.test(url)) {
        if (options.readStatus && options.readStatus !== 200) {
          return json(
            { code: 'NOT_FOUND', message: 'The requested resource was not found.' },
            options.readStatus,
          );
        }
        const id = url.split('/notifications/')[1]?.split('/read')[0];
        const found = items.find((item) => item.id === id);
        currentUnread = options.unreadAfterRead ?? Math.max(0, currentUnread - 1);
        return json({
          ...(found ?? notification()),
          id: id ?? notification().id,
          read_at: '2026-12-06T10:00:00Z',
          unread: false,
        });
      }

      if (url.includes('/notifications?')) {
        if (url.includes('unread_only=true')) {
          return json({
            count: 0,
            total: currentUnread,
            page: 1,
            page_size: 1,
            unread_total: currentUnread,
            items: [],
          });
        }
        const page = Number(new URL(url, 'http://localhost').searchParams.get('page') ?? '1');
        return json({
          count: items.length,
          total,
          page,
          page_size: 10,
          unread_total: currentUnread,
          items,
        });
      }

      return json({ code: 'NOT_FOUND', message: 'not found' }, 404);
    },
  );

  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function renderBell(regionCode = 'SAM-AMZ') {
  return render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <NotificationBell activeRegionCode={regionCode} />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('NotificationBell and panel', () => {
  it('shows the unread badge from unread_total and an unknown state before it loads', async () => {
    mockApi({ unreadTotal: 3 });
    renderBell();

    const button = screen.getByRole('button', { name: /Notifications/i });
    expect(button).toHaveAccessibleName(/unread count unknown|3 unread/);

    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Notifications, 3 unread' }),
      ).toBeVisible();
    });
    expect(screen.getByTestId('notification-badge')).toHaveTextContent('3');
  });

  it('lists notifications with fixed labels and supports paging', async () => {
    const user = userEvent.setup();
    mockApi({ total: 25 });
    renderBell();

    await screen.findByRole('button', { name: 'Notifications, 3 unread' });
    await user.click(screen.getByRole('button', { name: 'Notifications, 3 unread' }));

    const dialog = await screen.findByRole('dialog', { name: 'Notifications' });
    expect((await within(dialog).findAllByText('New official warning')).length).toBeGreaterThan(0);
    expect(within(dialog).getAllByText('Case awaiting approval').length).toBeGreaterThan(0);
    expect(within(dialog).getByText('Page 1 of 3 · 25 total')).toBeVisible();

    await user.click(within(dialog).getByRole('button', { name: 'Older' }));
    await waitFor(() => {
      expect(within(dialog).getByText('Page 2 of 3 · 25 total')).toBeVisible();
    });

    // Focus trap: Tab from the last control wraps to the first, and
    // Shift+Tab from the first wraps back to the last. The `?` help button is
    // the first focusable element (D-79), immediately before the close control.
    const last = within(dialog).getByRole('button', { name: 'Older' });
    const first = within(dialog).getByRole('button', {
      name: 'About Notifications',
    });
    last.focus();
    expect(last).toHaveFocus();
    await user.tab();
    expect(first).toHaveFocus();
    await user.tab();
    expect(
      within(dialog).getByRole('button', { name: 'Close notifications' }),
    ).toHaveFocus();
    await user.tab({ shift: true });
    expect(first).toHaveFocus();
    await user.tab({ shift: true });
    expect(last).toHaveFocus();
  });

  it('marks one notification read only after a successful response', async () => {
    const user = userEvent.setup();
    const fetchMock = mockApi({ unreadTotal: 3, unreadAfterRead: 1 });
    renderBell();

    await screen.findByRole('button', { name: 'Notifications, 3 unread' });
    await user.click(screen.getByRole('button', { name: 'Notifications, 3 unread' }));
    const dialog = await screen.findByRole('dialog', { name: 'Notifications' });

    const markRead = await within(dialog).findByRole('button', {
      name: 'Mark read: New official warning',
    });
    await user.click(markRead);

    await waitFor(() => {
      expect(within(dialog).getAllByText('Read').length).toBeGreaterThan(0);
    });
    expect(
      fetchMock.mock.calls.some(
        ([input, init]) =>
          String(input).includes(`/notifications/${notification().id}/read?mode=LIVE`) &&
          (init as RequestInit | undefined)?.method === 'POST',
      ),
    ).toBe(true);

    // The server says 1 after one mark-read; a client-side decrement would
    // have produced 2 and must fail this assertion.
    expect(within(dialog).getByText('1 unread')).toBeVisible();
    expect(
      screen.getByRole('button', { name: 'Notifications, 1 unread' }),
    ).toBeVisible();
    expect(within(dialog).getByRole('status')).toHaveTextContent('Marked as read.');
  });

  it('marks all read and clears the badge using the server unread_total', async () => {
    const user = userEvent.setup();
    const fetchMock = mockApi({ unreadTotal: 2 });
    renderBell();

    await screen.findByRole('button', { name: 'Notifications, 2 unread' });
    await user.click(screen.getByRole('button', { name: 'Notifications, 2 unread' }));
    const dialog = await screen.findByRole('dialog', { name: 'Notifications' });

    await within(dialog).findAllByText('New official warning');
    await user.click(within(dialog).getByRole('button', { name: 'Mark all read' }));

    await waitFor(() => {
      expect(within(dialog).getAllByText('Read')).toHaveLength(2);
    });
    expect(within(dialog).getByText('0 unread')).toBeVisible();
    expect(screen.queryByTestId('notification-badge')).not.toBeInTheDocument();
    expect(
      fetchMock.mock.calls.some(([input, init]) =>
        String(input).includes('/notifications/read-all?mode=LIVE') &&
        (init as RequestInit | undefined)?.method === 'POST',
      ),
    ).toBe(true);
  });

  it('handles a 404 mark-read neutrally by removing the row, with no raw error', async () => {
    const user = userEvent.setup();
    mockApi({ unreadTotal: 3, readStatus: 404 });
    renderBell();

    await screen.findByRole('button', { name: 'Notifications, 3 unread' });
    await user.click(screen.getByRole('button', { name: 'Notifications, 3 unread' }));
    const dialog = await screen.findByRole('dialog', { name: 'Notifications' });

    await within(dialog).findAllByText('New official warning');
    await user.click(
      within(dialog).getByRole('button', {
        name: 'Mark read: New official warning',
      }),
    );

    expect(
      await within(dialog).findByText(/no longer available, so it was removed/i),
    ).toBeVisible();
    expect(within(dialog).queryByText('New official warning')).not.toBeInTheDocument();
    expect(within(dialog).queryByText(/404/)).not.toBeInTheDocument();
    expect(within(dialog).queryByText(/not found/i)).not.toBeInTheDocument();
    expect(within(dialog).getAllByText('Case awaiting approval').length).toBeGreaterThan(0);
  });

  it('exposes dialog semantics and a keyboard-operable bell', async () => {
    const user = userEvent.setup();
    mockApi();
    renderBell();

    const button = await screen.findByRole('button', {
      name: 'Notifications, 3 unread',
    });
    expect(button).not.toHaveAttribute('aria-controls');
    button.focus();
    expect(button).toHaveFocus();
    await user.keyboard('{Enter}');

    const dialog = await screen.findByRole('dialog', { name: 'Notifications' });
    expect(dialog).toHaveAttribute('aria-label', 'Notifications');
    expect(
      within(dialog).getByRole('heading', { name: 'Notifications' }),
    ).toBeVisible();
    expect(within(dialog).getByRole('list', { name: 'Notification list' })).toBeVisible();
    expect(dialog).toHaveAttribute('aria-modal', 'true');

    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(button).toHaveFocus();
  });

  it('supports Unread only and category filters, and closes the dialog when clicking Open', async () => {
    const user = userEvent.setup();
    const fetchMock = mockApi({ unreadTotal: 2 });
    renderBell();

    await screen.findByRole('button', { name: 'Notifications, 2 unread' });
    await user.click(screen.getByRole('button', { name: 'Notifications, 2 unread' }));
    const dialog = await screen.findByRole('dialog', { name: 'Notifications' });
    await within(dialog).findAllByText('New official warning');

    // Category filter hides non-matching category rows.
    const catGroup = within(dialog).getByRole('group', {
      name: 'Filter notifications by category',
    });
    await user.click(within(catGroup).getByRole('button', { name: 'Approvals' }));
    expect(within(dialog).queryByText('New official warning')).not.toBeInTheDocument();
    expect(
      within(dialog).getAllByText('Case awaiting approval').length,
    ).toBeGreaterThan(0);

    await user.click(within(catGroup).getByRole('button', { name: 'All' }));
    expect(
      within(dialog).getAllByText('New official warning').length,
    ).toBeGreaterThan(0);

    // Unread only toggle requests unread_only=true from the server.
    await user.click(within(dialog).getByRole('button', { name: 'Unread only' }));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(
          ([input]) =>
            String(input).includes('unread_only=true') &&
            String(input).includes('page_size=10'),
        ),
      ).toBe(true);
    });

    // Toggle back so items are visible, then clicking Open closes the popover.
    await user.click(within(dialog).getByRole('button', { name: 'Unread only' }));
    await within(dialog).findAllByText('New official warning');
    const openLinks = within(dialog).getAllByRole('link', { name: /^Open/ });
    await user.click(openLinks[0]!);
    expect(screen.queryByRole('dialog', { name: 'Notifications' })).not.toBeInTheDocument();
  });

  it('maps STOCKPILE to the global stockpile and keeps an unknown entity link safe', () => {
    expect(
      notificationHref(
        {
          entity_type: 'STOCKPILE',
          entity_id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
        },
        'SAM-AMZ',
      ),
    ).toBe('/global/stockpile');
    expect(notificationEntityLabel('STOCKPILE')).toBe('Global stockpile');

    // A retired/unknown entity never produces a dangling path: it resolves to
    // the app root and is rendered as plain text ("Entity").
    expect(
      notificationHref(
        {
          entity_type: 'LEGACY_THING' as NotificationRecord['entity_type'],
          entity_id: 'x',
        },
        'SAM-AMZ',
      ),
    ).toBe('/');
    expect(notificationEntityLabel('LEGACY_THING')).toBe('Entity');

    expect(
      notificationHref(
        {
          entity_type: 'ACQUISITION_OPPORTUNITY',
          entity_id: 'case-1',
        },
        'SAM-AMZ',
      ),
    ).toBe('/r/SAM-AMZ/cases/case-1');
  });
});
