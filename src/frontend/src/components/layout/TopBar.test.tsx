import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { TopBar } from '@/components/layout/TopBar';
import { demoUser, makeAuthValue, renderWithProviders } from '@/test/render';

function notificationCountResponse(unreadTotal: number): Response {
  return new Response(
    JSON.stringify({
      count: 0,
      total: unreadTotal,
      page: 1,
      page_size: 1,
      unread_total: unreadTotal,
      items: [],
    }),
    { status: 200, headers: { 'content-type': 'application/json' } },
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('TopBar user summary', () => {
  it('shows the display name, @username and every role from the session', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => notificationCountResponse(2)),
    );
    const user = userEvent.setup();
    renderWithProviders(<TopBar />, {
      route: '/r/SAM-AMZ/workspace',
      auth: makeAuthValue({
        user: { ...demoUser, roles: ['admin', 'manager'] },
      }),
    });

    const menuButton = screen.getByRole('button', {
      name: `User menu for ${demoUser.display_name}`,
    });
    // Roles are rendered as text in the bar, not inferred from a single role.
    expect(screen.getByText('Admin · Manager')).toBeVisible();

    await user.click(menuButton);

    expect(screen.getByRole('menu', { name: 'User menu' })).toBeVisible();
    expect(screen.getByText('@analyst')).toBeVisible();
    expect(screen.queryByText(/analyst@example\.test/)).not.toBeInTheDocument();
    expect(screen.getByText(/Admin · Manager · 5 regions/)).toBeVisible();
  });

  it('mounts the notification bell with the server unread count', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => notificationCountResponse(4)),
    );
    renderWithProviders(<TopBar />, { route: '/r/SAM-AMZ/workspace' });

    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Notifications, 4 unread' }),
      ).toBeVisible();
    });
    expect(screen.getByTestId('notification-badge')).toHaveTextContent('4');
  });

  it('places the Administration link in the global top bar and mirrors URL mode', () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => notificationCountResponse(0)),
    );
    renderWithProviders(<TopBar />, {
      route: '/r/SAM-AMZ/cases?mode=REPLAY',
    });

    const adminLink = screen.getByRole('link', { name: 'Administration' });
    expect(adminLink).toHaveAttribute('href', '/admin');
    expect(screen.getByText('REPLAY')).toBeVisible();
  });
});
