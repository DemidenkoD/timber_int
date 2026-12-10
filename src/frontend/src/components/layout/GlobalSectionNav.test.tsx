import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppRoutes } from '@/App';
import { currentLocation, demoUser, makeAuthValue, renderWithProviders } from '@/test/render';
import { stubGlobalFetch } from '@/test/globalOverview';
import { stubReportsFetch } from '@/test/globalReports';

afterEach(() => {
  vi.unstubAllGlobals();
});

function renderRoute(route: string, auth = makeAuthValue()) {
  return renderWithProviders(<AppRoutes />, { route, auth });
}

function adminAuth() {
  return makeAuthValue({ user: { ...demoUser, roles: ['admin'] } });
}

function managerAuth() {
  return makeAuthValue({ user: { ...demoUser, roles: ['manager'] } });
}

function sectionNav() {
  return screen.getByRole('navigation', { name: 'Global sections' });
}

describe('Global section navigation', () => {
  it('is local navigation inside the global panel, never a chrome band above the regions', async () => {
    stubGlobalFetch();
    const region = renderRoute('/r/SAM-AMZ/workspace');
    // No global band and no global section links outside the global panel.
    expect(screen.queryByTestId('global-band')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('navigation', { name: 'Global sections' }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Overview' })).not.toBeInTheDocument();
    region.unmount();

    renderRoute('/global/overview');
    await screen.findByRole('table', { name: 'Region activity' });

    const panel = screen.getByRole('tabpanel', { name: /Global/ });
    const nav = within(panel).getByRole('navigation', { name: 'Global sections' });
    expect(nav).toBeVisible();
    expect(within(nav).getByRole('link', { name: 'Overview' })).toHaveAttribute(
      'href',
      '/global/overview',
    );
    expect(within(nav).getByRole('link', { name: 'Regions' })).toHaveAttribute(
      'href',
      '/global/regions',
    );
    expect(within(nav).getByRole('link', { name: 'Cases' })).toHaveAttribute(
      'href',
      '/global/cases',
    );
    expect(within(nav).getByRole('link', { name: 'Stockpile' })).toHaveAttribute(
      'href',
      '/global/stockpile',
    );
    expect(within(nav).getByRole('link', { name: 'Contractors' })).toHaveAttribute(
      'href',
      '/global/contractors',
    );

    // The one tablist in the shell is the destination switcher.
    expect(screen.getAllByRole('tablist')).toHaveLength(1);
    const destinations = screen.getByRole('tablist', { name: 'Destinations' });
    expect(within(destinations).getByRole('tab', { name: /Global/ })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    expect(
      within(destinations).getByRole('tab', { name: /Amazon/ }),
    ).toHaveAttribute('aria-selected', 'false');
  });

  it('marks the active section and switches panel without a second switcher', async () => {
    const user = userEvent.setup();
    stubGlobalFetch();
    renderRoute('/global/overview');
    await screen.findByRole('table', { name: 'Region activity' });

    expect(within(sectionNav()).getByRole('link', { name: 'Overview' })).toHaveAttribute(
      'aria-current',
      'page',
    );

    await user.click(within(sectionNav()).getByRole('link', { name: 'Cases' }));
    await waitFor(() => expect(currentLocation()).toBe('/global/cases'));
    expect(
      screen.getByRole('heading', { name: 'Global cases', level: 1 }),
    ).toBeVisible();
    expect(within(sectionNav()).getByRole('link', { name: 'Cases' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(
      within(sectionNav()).getByRole('link', { name: 'Overview' }),
    ).not.toHaveAttribute('aria-current');
    // Still one tablist: the destination switcher, not a section switcher.
    expect(screen.getAllByRole('tablist')).toHaveLength(1);
  });

  it('redirects /global to the overview index route', async () => {
    stubGlobalFetch();
    renderRoute('/global');

    await waitFor(() => expect(currentLocation()).toBe('/global/overview'));
  });

  it('preserves the data mode when moving between global sections', async () => {
    const user = userEvent.setup();
    stubGlobalFetch();
    renderRoute('/global/overview?mode=REPLAY');
    await screen.findByRole('table', { name: 'Region activity' });

    expect(within(sectionNav()).getByRole('link', { name: 'Overview' })).toHaveAttribute(
      'href',
      '/global/overview?mode=REPLAY',
    );
    expect(within(sectionNav()).getByRole('link', { name: 'Stockpile' })).toHaveAttribute(
      'href',
      '/global/stockpile?mode=REPLAY',
    );
    await user.click(within(sectionNav()).getByRole('link', { name: 'Stockpile' }));
    await waitFor(() =>
      expect(currentLocation()).toBe('/global/stockpile?mode=REPLAY'),
    );
  });

  it('labels the stockpile as the one global writer only for ADMIN/MANAGER', async () => {
    stubGlobalFetch();
    const manager = renderRoute('/global/stockpile', managerAuth());
    expect(
      await within(sectionNav()).findByText('ADMIN/MANAGER edits'),
    ).toBeVisible();
    expect(within(sectionNav()).queryByText('Read-only')).not.toBeInTheDocument();
    manager.unmount();

    stubGlobalFetch();
    renderRoute('/global/stockpile');
    expect(await within(sectionNav()).findByText('Read-only')).toBeVisible();
    expect(
      within(sectionNav()).queryByText('ADMIN/MANAGER edits'),
    ).not.toBeInTheDocument();
  });

  it('adds the Users entry for an admin and points it at /admin/users', async () => {
    stubGlobalFetch();
    renderRoute('/global/overview', adminAuth());
    await screen.findByRole('table', { name: 'Region activity' });

    const nav = sectionNav();
    const users = within(nav).getByRole('link', { name: 'Users' });
    expect(users).toHaveAttribute('href', '/admin/users');
    expect(users).not.toHaveAttribute('aria-current');
  });

  it('never renders a Users entry for a non-admin, on a global route or in a region', async () => {
    stubGlobalFetch();

    const global = renderRoute('/global/overview');
    await screen.findByRole('table', { name: 'Region activity' });
    expect(screen.queryByRole('link', { name: 'Users' })).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: 'Users' })).not.toBeInTheDocument();
    global.unmount();

    renderRoute('/r/SAM-AMZ/workspace');
    expect(screen.queryByRole('link', { name: 'Users' })).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: 'Users' })).not.toBeInTheDocument();
  });

  it('moves from the Users entry to the admin Users screen', async () => {
    const user = userEvent.setup();
    stubGlobalFetch();
    renderRoute('/global/overview', adminAuth());
    await screen.findByRole('table', { name: 'Region activity' });

    await user.click(within(sectionNav()).getByRole('link', { name: 'Users' }));
    await waitFor(() => expect(currentLocation()).toBe('/admin/users'));
    expect(
      await screen.findByRole('heading', { name: 'Users', level: 1 }),
    ).toBeVisible();
    // The global panel and its local navigation are gone on the admin route.
    expect(
      screen.queryByRole('navigation', { name: 'Global sections' }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole('navigation', { name: 'Administration sections' }),
    ).toBeVisible();
  });

  it('renders the real Users screen at /global/users and marks Users current for an admin', async () => {
    stubGlobalFetch();
    renderRoute('/global/users', adminAuth());

    expect(
      await screen.findByRole('heading', { name: 'Users', level: 1 }),
    ).toBeVisible();
    expect(within(sectionNav()).getByRole('link', { name: 'Users' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(screen.getByRole('tabpanel', { name: /Global/ })).toBeVisible();
  });

  it('shows the explicit admin denial on a non-admin /global/users deep link with no Users entry', async () => {
    stubGlobalFetch();
    renderRoute('/global/users');

    expect(
      await screen.findByRole('heading', { name: 'Users', level: 1 }),
    ).toBeVisible();
    expect(
      screen.getByRole('heading', { name: 'Administrator access required' }),
    ).toBeVisible();
    expect(screen.queryByRole('link', { name: 'Users' })).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: 'Users' })).not.toBeInTheDocument();
    // The panel is still labelled by the Global destination tab.
    expect(screen.getByRole('tabpanel', { name: /Global/ })).toBeVisible();
    expect(sectionNav()).toBeVisible();
  });

  it('renders the real Regions activity report at /global/regions and marks Regions current', async () => {
    const stub = stubGlobalFetch();
    renderRoute('/global/regions');

    expect(
      screen.getByRole('heading', { name: 'Global regions', level: 1 }),
    ).toBeVisible();

    const table = await screen.findByRole('table', { name: 'Region activity' });
    // The page is the Overview's table on its own route: same server rows.
    expect(within(table).getByTestId('region-row-SAM-AMZ')).toBeVisible();
    expect(within(table).getByTestId('region-row-LAT-GULF')).toBeVisible();
    expect(
      within(table).getByRole('button', { name: 'Sort by open cases' }),
    ).toBeVisible();
    expect(stub.calls.regions).toHaveLength(1);
    expect(stub.calls.regions[0]?.pathname).toBe('/api/v1/overview/regions');

    // It has its own period selector, defaulting to the server's current month.
    expect(screen.getByRole('region', { name: 'Reporting period' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Month' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    // The dead-end placeholder is gone.
    expect(
      screen.queryByRole('heading', {
        name: 'Global regions is not available in this build',
      }),
    ).not.toBeInTheDocument();

    expect(within(sectionNav()).getByRole('link', { name: 'Regions' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(
      within(sectionNav()).getByRole('link', { name: 'Overview' }),
    ).not.toHaveAttribute('aria-current');
    // Still one tablist: the destination switcher, not a section switcher.
    expect(screen.getAllByRole('tablist')).toHaveLength(1);
    expect(screen.getByRole('tabpanel', { name: /Global/ })).toBeVisible();
  });

  it('renders the real global reports with no unavailable-build placeholder', async () => {
    stubReportsFetch();

    const cases = [
      ['/global/cases', 'Global cases'],
      ['/global/contractors', 'Global contractors'],
    ] as const;

    for (const [route, title] of cases) {
      const view = renderRoute(route);
      expect(screen.getByRole('heading', { name: title, level: 1 })).toBeVisible();
      // The real reports wait for the server; a placeholder never does.
      await new Promise((resolve) => setTimeout(resolve, 0));
      expect(
        screen.queryByRole('heading', {
          name: `${title} is not available in this build`,
        }),
      ).not.toBeInTheDocument();
      view.unmount();
    }
  });

  it('keeps an unknown /global/* route inside the global panel with navigation intact', async () => {
    stubGlobalFetch();
    renderRoute('/global/nope');

    expect(screen.getByRole('heading', { name: 'Page not found' })).toBeVisible();
    expect(sectionNav()).toBeVisible();
    expect(screen.getByRole('tablist', { name: 'Destinations' })).toBeVisible();
  });
});
