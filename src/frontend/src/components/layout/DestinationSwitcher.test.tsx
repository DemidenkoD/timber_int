import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppRoutes } from '@/App';
import { SEEDED_REGIONS } from '@/lib/regions';
import {
  currentLocation,
  makeAuthValue,
  renderWithProviders,
} from '@/test/render';
import { errorResponse, jsonResponse, stubGlobalFetch } from '@/test/globalOverview';

/** The landing workspace fetches many panels; a stub keeps the tests offline. */
function stubWorkspaceFetch() {
  const fetchMock = vi.fn(async () => errorResponse(503, 'Test stub: no API'));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function stubNotificationsAndFail() {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost');
    if (url.pathname === '/api/v1/notifications') {
      return jsonResponse({
        count: 0,
        total: 0,
        page: 1,
        page_size: 1,
        unread_total: 0,
        items: [],
      });
    }
    return errorResponse(503, 'Test stub: no API');
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('Destination switcher', () => {
  it('renders Global first, then the permitted regions, as one tablist', () => {
    stubWorkspaceFetch();
    renderWithProviders(<AppRoutes />, { route: '/r/SAM-AMZ/workspace' });
    const tablist = screen.getByRole('tablist', { name: 'Destinations' });
    const tabs = within(tablist).getAllByRole('tab');
    expect(tabs).toHaveLength(SEEDED_REGIONS.length + 1);

    // Global is the first entry, never an extra band above the regions.
    expect(tabs[0]).toHaveAccessibleName(/Global/);
    expect(tabs[1]).toHaveAccessibleName(/Amazon/);

    const global = screen.getByRole('tab', { name: /Global/ });
    expect(global).toHaveAttribute('aria-selected', 'false');
    // No global panel exists in the region workspace, so no dangling reference.
    expect(global).not.toHaveAttribute('aria-controls');

    const amazon = screen.getByRole('tab', { name: /Amazon/ });
    expect(amazon).toHaveAttribute('aria-selected', 'true');
    expect(amazon).toHaveAttribute('tabindex', '0');
    expect(amazon).toHaveAttribute('aria-controls', 'region-workspace');

    for (const tab of tabs.filter((tab) => tab !== amazon)) {
      expect(tab).toHaveAttribute('aria-selected', 'false');
      expect(tab).toHaveAttribute('tabindex', '-1');
    }
  });

  it('uses the short D-80 labels while keeping the canonical region codes', () => {
    stubWorkspaceFetch();
    renderWithProviders(<AppRoutes />, { route: '/r/SAM-AMZ/workspace' });

    const tablist = screen.getByRole('tablist', { name: 'Destinations' });
    const expectations: Array<[string, string]> = [
      ['Amazon', 'SAM-AMZ'],
      ['Gulf', 'LAT-GULF'],
      ['India', 'IND-WGH'],
      ['China', 'CHN-YUN'],
      ['SE Asia', 'SEA-ISL'],
    ];
    for (const [label, code] of expectations) {
      const tab = within(tablist).getByRole('tab', {
        name: new RegExp(`${label}.*${code}`),
      });
      expect(tab).toHaveTextContent(label);
      expect(tab).toHaveTextContent(code);
    }
  });

  it('selecting Global switches the panel and preserves REPLAY', async () => {
    const user = userEvent.setup();
    stubGlobalFetch();
    renderWithProviders(<AppRoutes />, {
      route: '/r/SAM-AMZ/workspace?mode=REPLAY',
    });

    expect(currentLocation()).toBe('/r/SAM-AMZ/workspace?mode=REPLAY');

    await user.click(screen.getByRole('tab', { name: /Global/ }));

    await waitFor(() => {
      expect(currentLocation()).toBe('/global/overview?mode=REPLAY');
    });

    const global = screen.getByRole('tab', { name: /Global/ });
    expect(global).toHaveAttribute('aria-selected', 'true');
    expect(global).toHaveAttribute('aria-controls', 'global-workspace');
    expect(
      screen.getByRole('tabpanel', { name: /Global/ }),
    ).toHaveAttribute('id', 'global-workspace');
    expect(document.getElementById('region-workspace')).toBeNull();

    // Region tabs no longer point at a panel that is not rendered.
    for (const tab of screen.getAllByRole('tab').filter((tab) => tab !== global)) {
      expect(tab).toHaveAttribute('aria-selected', 'false');
      expect(tab).not.toHaveAttribute('aria-controls');
    }
  });

  it('switches region on click, updates the URL and persists the choice', async () => {
    const user = userEvent.setup();
    stubWorkspaceFetch();
    renderWithProviders(<AppRoutes />, { route: '/r/SAM-AMZ/workspace' });

    expect(currentLocation()).toBe('/r/SAM-AMZ/workspace');
    expect(window.localStorage.getItem('timber.active-region')).toBe('SAM-AMZ');

    await user.click(screen.getByRole('tab', { name: /Gulf/ }));

    await waitFor(() => {
      expect(currentLocation()).toBe('/r/LAT-GULF/workspace');
    });
    expect(screen.getByRole('tab', { name: /Gulf/ })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    expect(window.localStorage.getItem('timber.active-region')).toBe('LAT-GULF');
    expect(screen.getAllByText('Gulf').length).toBeGreaterThan(0);
  });

  it('switches region from the global panel onto the workspace landing', async () => {
    const user = userEvent.setup();
    stubGlobalFetch();
    renderWithProviders(<AppRoutes />, {
      route: '/global/overview?mode=REPLAY',
    });
    await screen.findByRole('table', { name: 'Region activity' });

    await user.click(screen.getByRole('tab', { name: /India/ }));

    await waitFor(() => {
      expect(currentLocation()).toBe('/r/IND-WGH/workspace?mode=REPLAY');
    });
    expect(screen.getByRole('tab', { name: /India/ })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    expect(screen.getByRole('tab', { name: /Global/ })).toHaveAttribute(
      'aria-selected',
      'false',
    );
  });

  it('supports Arrow, Home and End keyboard navigation across Global and regions', async () => {
    const user = userEvent.setup();
    stubGlobalFetch();
    renderWithProviders(<AppRoutes />, { route: '/r/SAM-AMZ/workspace' });

    const amazon = screen.getByRole('tab', { name: /Amazon/ });
    amazon.focus();
    expect(amazon).toHaveFocus();

    // Global is the entry before the first region.
    await user.keyboard('{ArrowLeft}');
    await waitFor(() => {
      expect(currentLocation()).toBe('/global/overview');
    });
    expect(screen.getByRole('tab', { name: /Global/ })).toHaveFocus();
    expect(screen.getByRole('tab', { name: /Global/ })).toHaveAttribute(
      'aria-selected',
      'true',
    );

    await user.keyboard('{ArrowRight}');
    await waitFor(() => {
      expect(currentLocation()).toBe('/r/SAM-AMZ/workspace');
    });
    expect(screen.getByRole('tab', { name: /Amazon/ })).toHaveFocus();

    await user.keyboard('{End}');
    await waitFor(() => {
      expect(currentLocation()).toBe('/r/SEA-ISL/workspace');
    });
    expect(screen.getByRole('tab', { name: /SE Asia/ })).toHaveFocus();
    expect(window.localStorage.getItem('timber.active-region')).toBe('SEA-ISL');

    await user.keyboard('{Home}');
    await waitFor(() => {
      expect(currentLocation()).toBe('/global/overview');
    });
    expect(screen.getByRole('tab', { name: /Global/ })).toHaveFocus();

    await user.keyboard('{ArrowRight}');
    await waitFor(() => {
      expect(currentLocation()).toBe('/r/SAM-AMZ/workspace');
    });
  });

  it('shows only permitted regions and redirects an unpermitted deep link', async () => {
    stubWorkspaceFetch();
    const restricted = makeAuthValue({
      regions: SEEDED_REGIONS.filter((region) =>
        ['SAM-AMZ', 'IND-WGH'].includes(region.code),
      ),
      user: {
        ...makeAuthValue().user!,
        region_codes: ['SAM-AMZ', 'IND-WGH'],
      },
    });

    renderWithProviders(<AppRoutes />, {
      route: '/r/LAT-GULF/workspace',
      auth: restricted,
    });

    await waitFor(() => {
      expect(currentLocation()).toBe('/r/SAM-AMZ/workspace');
    });
    const tabs = screen.getAllByRole('tab');
    expect(tabs).toHaveLength(3);
    expect(screen.queryByRole('tab', { name: /Gulf/ })).not.toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /Amazon/ })).toHaveAttribute(
      'aria-selected',
      'true',
    );
  });

  it('redirects the region index and the legacy map URL to the workspace', async () => {
    stubWorkspaceFetch();
    const index = renderWithProviders(<AppRoutes />, { route: '/r/SAM-AMZ' });
    await waitFor(() => {
      expect(currentLocation()).toBe('/r/SAM-AMZ/workspace');
    });
    index.unmount();

    renderWithProviders(<AppRoutes />, {
      route: '/r/SAM-AMZ/map?mode=REPLAY&at=next24',
    });
    await waitFor(() => {
      expect(currentLocation()).toBe('/r/SAM-AMZ/workspace?mode=REPLAY&at=next24');
    });
  });

  it('treats the removed dashboard route as a region-level not-found, not a screen', () => {
    stubWorkspaceFetch();
    renderWithProviders(<AppRoutes />, { route: '/r/SAM-AMZ/dashboard' });

    expect(screen.getByRole('heading', { name: 'Page not found' })).toBeVisible();
    expect(screen.queryByRole('heading', { name: 'Dashboard' })).not.toBeInTheDocument();
    expect(screen.getByRole('tablist', { name: 'Destinations' })).toBeVisible();
  });

  it('restores the last used region when returning to the root route', async () => {
    stubWorkspaceFetch();
    window.localStorage.setItem('timber.active-region', 'CHN-YUN');
    renderWithProviders(<AppRoutes />, { route: '/' });

    await waitFor(() => {
      expect(currentLocation()).toBe('/r/CHN-YUN/workspace');
    });
    expect(screen.getByRole('tab', { name: /China/ })).toHaveAttribute(
      'aria-selected',
      'true',
    );
  });

  it('renders an explicit no-region state without tabs or data', () => {
    stubNotificationsAndFail();
    const noRegions = makeAuthValue({ regions: [] });
    renderWithProviders(<AppRoutes />, { route: '/', auth: noRegions });

    expect(screen.getByRole('heading', { name: 'No permitted region' })).toBeVisible();
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
    expect(screen.getByText(/This is not an all-clear/i)).toBeVisible();
  });
});
