import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { SEEDED_REGIONS } from '@/lib/regions';
import { demoUser, makeAuthValue, renderWithProviders } from '@/test/render';
import { AdminRegionsPage } from './RegionsPage';

const GEOMETRY = {
  type: 'MultiPolygon',
  coordinates: [
    [
      [
        [-61, -6],
        [-60, -6],
        [-60, -5],
        [-61, -5],
        [-61, -6],
      ],
    ],
  ],
};

const REGIONS = SEEDED_REGIONS.map((region, index) => ({
  id: `region-${index + 1}`,
  code: region.code,
  name: region.name,
  parent_id: null,
  level: 'REGION',
  timezone: 'UTC',
  active: true,
  mode: 'LIVE',
  geometry: GEOMETRY,
  centroid: { lon: -60.5, lat: -5.5 },
  bbox: [-61, -6, -60, -5],
  geometry_is_approximation: true,
  geometry_note:
    'Operational approximation only — not a legal, cadastral or jurisdictional boundary.',
}));

function respond(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function mockFetch(result: () => Response) {
  const fetchMock = vi.fn(async () => result());
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

function adminAuth(regionCodes: string[] = SEEDED_REGIONS.map((region) => region.code)) {
  return makeAuthValue({
    user: { ...demoUser, roles: ['admin'], region_codes: regionCodes },
  });
}

describe('AdminRegionsPage', () => {
  it('renders the regions returned by the API', async () => {
    mockFetch(() => respond(REGIONS));

    renderWithProviders(<AdminRegionsPage />, { auth: adminAuth() });

    expect(await screen.findAllByText('Amazon')).not.toHaveLength(0);
    expect(screen.getByText('Gulf')).toBeVisible();
    expect(screen.getAllByText(/operational approximation/i).length).toBeGreaterThan(0);
  });

  it('shows an explicit error state when the API fails', async () => {
    mockFetch(() =>
      respond({ code: 'SERVICE_UNAVAILABLE', message: 'Region service unavailable' }, 503),
    );

    renderWithProviders(<AdminRegionsPage />, { auth: adminAuth() });

    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText('Region configuration not loaded')).toBeVisible();
    expect(within(alert).getByText('Region service unavailable')).toBeVisible();
    expect(screen.queryByText('Amazon')).not.toBeInTheDocument();
  });

  it('hides edit affordances for a non-admin even though the API would enforce it', async () => {
    mockFetch(() => respond(REGIONS));

    renderWithProviders(<AdminRegionsPage />, {
      auth: makeAuthValue({ user: { ...demoUser, roles: ['specialist'] } }),
    });

    expect(await screen.findAllByText('Amazon')).not.toHaveLength(0);
    expect(screen.queryByRole('button', { name: /new region/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /edit region/i })).not.toBeInTheDocument();
  });

  it('does not render a region outside the user region_codes', async () => {
    mockFetch(() => respond(REGIONS));

    renderWithProviders(<AdminRegionsPage />, { auth: adminAuth(['SAM-AMZ']) });

    expect(await screen.findAllByText('Amazon')).not.toHaveLength(0);
    expect(screen.queryByText('Gulf')).not.toBeInTheDocument();
    expect(screen.queryByText('SE Asia')).not.toBeInTheDocument();
  });

  it('opens the edit form for an admin', async () => {
    mockFetch(() => respond(REGIONS));
    const user = userEvent.setup();

    renderWithProviders(<AdminRegionsPage />, { auth: adminAuth() });

    await screen.findAllByText('Amazon');
    await user.click(screen.getByRole('button', { name: /edit region/i }));

    expect(screen.getByLabelText(/^Code/)).toHaveValue('SAM-AMZ');
    expect(screen.getByRole('button', { name: /save changes/i })).toBeVisible();
  });
});
