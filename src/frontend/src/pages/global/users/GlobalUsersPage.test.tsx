import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppRoutes } from '@/App';
import { makeAuthValue, renderWithProviders } from '@/test/render';
import { REGION_IDS, errorResponse, jsonResponse } from '@/test/globalOverview';
import {
  USER_IDS,
  adminUser,
  stubReportsFetch,
  usersFixture,
} from '@/test/globalReports';

afterEach(() => {
  vi.unstubAllGlobals();
});

function adminAuth() {
  return makeAuthValue({
    user: {
      id: 'admin-user',
      username: 'root',
      display_name: 'Root Administrator',
      roles: ['admin'],
      region_ids: ['*'],
      region_codes: ['SAM-AMZ', 'LAT-GULF', 'IND-WGH', 'CHN-YUN', 'SEA-ISL'],
      active: true,
    },
  });
}

function renderUsers(route = '/admin/users', auth = adminAuth()) {
  return renderWithProviders(<AppRoutes />, { route, auth });
}

async function loadedTable() {
  return screen.findByRole('table', { name: 'User accounts' });
}

async function fillCreateForm({
  username = 'newuser',
  displayName = 'New User',
  password = 'S3cret-pass',
  role = 'Specialist',
  region = /SAM-AMZ/,
  grant = true,
} = {}) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText('Username'), username);
  await user.type(screen.getByLabelText('Display name'), displayName);
  await user.type(screen.getByLabelText('Initial password'), password);
  await user.click(screen.getByRole('checkbox', { name: role }));
  await user.click(await screen.findByRole('checkbox', { name: region }));
  if (grant) {
    await user.click(screen.getByRole('checkbox', { name: /CASE_OPEN/ }));
  }
  return user;
}

describe('Global Users — admin gate and directory', () => {
  it('shows an explicit administrator denial for a non-admin and issues no user read', async () => {
    const stub = stubReportsFetch();
    renderUsers('/admin/users', makeAuthValue());

    expect(
      await screen.findByRole('heading', { name: 'Administrator access required' }),
    ).toBeVisible();
    expect(screen.getByText(/explicit denial, not an empty directory/i)).toBeVisible();
    expect(
      screen.getByRole('link', { name: 'Open the global Overview' }),
    ).toHaveAttribute('href', '/global/overview');
    expect(stub.calls.users).toHaveLength(0);
    expect(screen.queryByRole('table', { name: 'User accounts' })).not.toBeInTheDocument();
  });

  it('lists accounts with roles, scope and grants and never renders a password or delete control', async () => {
    stubReportsFetch();
    renderUsers();
    const table = await loadedTable();

    expect(within(table).getByText('root')).toBeVisible();
    expect(within(table).getByText('analyst')).toBeVisible();
    expect(within(table).getByText('All regions')).toBeVisible();
    expect(within(table).getAllByText('CASE_OPEN').length).toBeGreaterThan(0);
    expect(
      within(table).queryByRole('columnheader', { name: /password|hash/i }),
    ).not.toBeInTheDocument();
    for (const username of ['root', 'analyst']) {
      expect(
        screen.getByTestId(`user-row-${username}`).textContent ?? '',
      ).not.toMatch(/password|hash/i);
    }
    expect(screen.queryByRole('button', { name: /delete/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /remove/i })).not.toBeInTheDocument();
  });

  it('renders a server 403 as an explicit denial, not an empty list', async () => {
    stubReportsFetch({
      users: () => errorResponse(403, 'Admin role required for the user directory'),
    });
    renderUsers();

    const alert = await screen.findByRole('alert');
    expect(
      within(alert).getByText('Admin role required for the user directory'),
    ).toBeVisible();
    expect(screen.getByText('User directory access denied')).toBeVisible();
    expect(
      screen.getByRole('link', { name: 'Open the global Overview' }),
    ).toHaveAttribute('href', '/global/overview');
    expect(
      within(alert).queryByRole('button', { name: 'Retry' }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText('No user account matches these filters')).not.toBeInTheDocument();
    expect(screen.queryByRole('table', { name: 'User accounts' })).not.toBeInTheDocument();
  });

  it('renders an explicit empty directory result', async () => {
    stubReportsFetch({
      users: () => jsonResponse(usersFixture({ items: [], total: 0 })),
    });
    renderUsers();

    expect(await screen.findByText('No user account matches these filters')).toBeVisible();
  });
});

describe('Global Users — create', () => {
  it('sends exactly one create payload and never echoes the initial password', async () => {
    const stub = stubReportsFetch();
    renderUsers();
    await loadedTable();

    const user = await fillCreateForm();
    await user.click(screen.getByRole('button', { name: 'Create account' }));

    await waitFor(() => expect(stub.calls.userCreate).toHaveLength(1));
    expect(stub.calls.userCreate[0]?.method).toBe('POST');
    expect(stub.calls.userCreate[0]?.body).toEqual({
      username: 'newuser',
      display_name: 'New User',
      password: 'S3cret-pass',
      roles: ['specialist'],
      region_ids: [REGION_IDS['SAM-AMZ']],
      permissions: ['CASE_OPEN'],
    });

    const notice = await screen.findByTestId('user-notice');
    expect(notice).toHaveTextContent('Account @newuser created with CASE_OPEN');
    expect(notice.textContent ?? '').not.toContain('read-only');
    expect(notice.textContent ?? '').not.toContain('S3cret-pass');
    expect(screen.getByLabelText('Initial password')).toHaveValue('');
    expect(stub.calls.userCreate).toHaveLength(1);
  });

  it('calls a no-grant account read-only and sends no permission', async () => {
    const stub = stubReportsFetch();
    renderUsers();
    await loadedTable();

    const user = await fillCreateForm({ grant: false });
    await user.click(screen.getByRole('button', { name: 'Create account' }));

    await waitFor(() => expect(stub.calls.userCreate).toHaveLength(1));
    expect((stub.calls.userCreate[0]?.body as { permissions?: unknown }).permissions).toEqual(
      [],
    );
    const notice = await screen.findByTestId('user-notice');
    expect(notice).toHaveTextContent('starts read-only');
    expect(notice.textContent ?? '').not.toContain('created with');
  });

  it('renders a duplicate-username 409 message verbatim', async () => {
    stubReportsFetch({
      userCreate: () => errorResponse(409, 'Username already exists'),
    });
    renderUsers();
    await loadedTable();

    const user = await fillCreateForm();
    await user.click(screen.getByRole('button', { name: 'Create account' }));

    expect(await screen.findByText('Username already exists')).toBeVisible();
    expect(screen.getByLabelText('Initial password')).toHaveValue('S3cret-pass');
  });

  it('renders an unknown-region 422 message verbatim', async () => {
    stubReportsFetch({
      userCreate: () => errorResponse(422, 'Unknown region id for this account scope'),
    });
    renderUsers();
    await loadedTable();

    const user = await fillCreateForm();
    await user.click(screen.getByRole('button', { name: 'Create account' }));

    expect(
      await screen.findByText('Unknown region id for this account scope'),
    ).toBeVisible();
  });
});

describe('Global Users — edit', () => {
  it('edits display name and grants CASE_OPEN without a password field', async () => {
    const user = userEvent.setup();
    const stub = stubReportsFetch({
      users: () =>
        jsonResponse(
          usersFixture({
            items: [
              adminUser({
                id: USER_IDS.analyst,
                username: 'analyst',
                display_name: 'Demo Analyst',
                permissions: [],
                effective_permissions: [],
              }),
            ],
          }),
        ),
    });
    renderUsers();
    await loadedTable();

    await user.click(screen.getByRole('button', { name: 'Edit analyst' }));
    const form = screen.getByTestId('user-edit-form');
    await waitFor(() =>
      expect(screen.getByTestId('user-edit-focus')).toHaveFocus(),
    );
    expect(within(form).queryByLabelText(/password/i)).not.toBeInTheDocument();

    const displayName = within(form).getByLabelText('Display name');
    await user.clear(displayName);
    await user.type(displayName, 'Renamed Analyst');
    await user.click(within(form).getByRole('checkbox', { name: /CASE_OPEN/ }));
    await user.click(within(form).getByRole('button', { name: 'Save changes' }));

    await waitFor(() => expect(stub.calls.userUpdate).toHaveLength(1));
    expect(stub.calls.userUpdate[0]?.method).toBe('PATCH');
    expect(stub.calls.userUpdate[0]?.body).toEqual({
      display_name: 'Renamed Analyst',
      roles: ['specialist'],
      region_ids: [REGION_IDS['SAM-AMZ']],
      permissions: ['CASE_OPEN'],
      active: true,
    });
    expect(await screen.findByTestId('user-notice')).toHaveTextContent(
      'Account @analyst updated',
    );
  });

  it('deactivates through an active field, never a delete action', async () => {
    const user = userEvent.setup();
    const stub = stubReportsFetch();
    renderUsers();
    await loadedTable();

    await user.click(screen.getByRole('button', { name: 'Edit root' }));
    const form = screen.getByTestId('user-edit-form');
    await user.click(within(form).getByRole('checkbox', { name: /^Active \(/ }));
    await user.click(within(form).getByRole('button', { name: 'Save changes' }));

    await waitFor(() => expect(stub.calls.userUpdate).toHaveLength(1));
    expect(stub.calls.userUpdate[0]?.body).toMatchObject({ active: false });
    expect(screen.queryByRole('button', { name: /delete/i })).not.toBeInTheDocument();
  });

  it('renders a PATCH 403 message verbatim', async () => {
    const user = userEvent.setup();
    stubReportsFetch({
      userUpdate: () => errorResponse(403, 'Only an admin can change user roles'),
    });
    renderUsers();
    await loadedTable();

    await user.click(screen.getByRole('button', { name: 'Edit root' }));
    await user.click(
      within(screen.getByTestId('user-edit-form')).getByRole('button', {
        name: 'Save changes',
      }),
    );

    expect(
      await screen.findByText('Only an admin can change user roles'),
    ).toBeVisible();
  });

  it('renders a PATCH 422 message verbatim', async () => {
    const user = userEvent.setup();
    stubReportsFetch({
      userUpdate: () => errorResponse(422, 'Unknown permission value'),
    });
    renderUsers();
    await loadedTable();

    await user.click(screen.getByRole('button', { name: 'Edit root' }));
    await user.click(
      within(screen.getByTestId('user-edit-form')).getByRole('button', {
        name: 'Save changes',
      }),
    );

    expect(await screen.findByText('Unknown permission value')).toBeVisible();
  });
});
