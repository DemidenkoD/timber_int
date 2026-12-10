import type { ReactElement } from 'react';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { vi } from 'vitest';
import type { User } from '@/lib/api';
import { SEEDED_REGIONS } from '@/lib/regions';
import { AuthContext, type AuthContextValue } from '@/state/auth';

export const demoUser: User = {
  id: 'user-demo',
  username: 'analyst',
  display_name: 'Demo Analyst',
  roles: ['specialist'],
  region_ids: SEEDED_REGIONS.map((region) => `region-${region.code.toLowerCase()}`),
  region_codes: SEEDED_REGIONS.map((region) => region.code),
  permissions: ['CASE_OPEN'],
  effective_permissions: ['CASE_OPEN'],
  active: true,
};

export function makeAuthValue(
  overrides: Partial<AuthContextValue> = {},
): AuthContextValue {
  return {
    status: 'authenticated',
    user: demoUser,
    regions: [...SEEDED_REGIONS],
    login: vi.fn(async () => demoUser),
    logout: vi.fn(async () => undefined),
    refresh: vi.fn(async () => demoUser),
    ...overrides,
  };
}

export function anonymousAuth(
  overrides: Partial<AuthContextValue> = {},
): AuthContextValue {
  return makeAuthValue({
    status: 'anonymous',
    user: null,
    regions: [],
    ...overrides,
  });
}

export function LocationProbe() {
  const location = useLocation();
  return (
    <output data-testid="location" hidden>
      {location.pathname}
      {location.search}
    </output>
  );
}

interface RenderOptions {
  route?: string;
  auth?: AuthContextValue;
}

export function renderWithProviders(
  ui: ReactElement,
  { route = '/', auth = makeAuthValue() }: RenderOptions = {},
) {
  return render(
    <AuthContext.Provider value={auth}>
      <MemoryRouter
        initialEntries={[route]}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        {ui}
        <LocationProbe />
      </MemoryRouter>
    </AuthContext.Provider>,
  );
}

export function currentLocation(): string {
  return screen.getByTestId('location').textContent ?? '';
}
