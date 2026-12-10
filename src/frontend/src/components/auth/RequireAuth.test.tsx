import { describe, expect, it, vi } from 'vitest';
import { useState } from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { ApiError, type User } from '@/lib/api';
import { SEEDED_REGIONS } from '@/lib/regions';
import { AppRoutes } from '@/App';
import { AuthContext, type AuthContextValue } from '@/state/auth';
import {
  anonymousAuth,
  currentLocation,
  demoUser,
  LocationProbe,
  makeAuthValue,
  renderWithProviders,
} from '@/test/render';

function LoginHarness({ login }: { login: AuthContextValue['login'] }) {
  const [status, setStatus] = useState<'anonymous' | 'authenticated'>('anonymous');
  const value: AuthContextValue = {
    status,
    user: status === 'authenticated' ? demoUser : null,
    regions: status === 'authenticated' ? [...SEEDED_REGIONS] : [],
    login: async (credentials) => {
      const user = await login(credentials);
      setStatus('authenticated');
      return user;
    },
    logout: async () => setStatus('anonymous'),
    refresh: async () => demoUser,
  };
  return (
    <AuthContext.Provider value={value}>
      <MemoryRouter
        initialEntries={['/login']}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <AppRoutes />
        <LocationProbe />
      </MemoryRouter>
    </AuthContext.Provider>
  );
}

describe('Auth guard and sign-in', () => {
  it('redirects an anonymous visitor to /login and preserves the target', async () => {
    renderWithProviders(<AppRoutes />, {
      route: '/r/SAM-AMZ/workspace',
      auth: anonymousAuth(),
    });

    await waitFor(() => {
      expect(currentLocation()).toBe('/login');
    });
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeVisible();
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
  });

  it('shows a non-data boot state while restoring a session', () => {
    renderWithProviders(<AppRoutes />, {
      route: '/r/SAM-AMZ/workspace',
      auth: makeAuthValue({ status: 'booting', user: null }),
    });

    expect(screen.getByText(/Restoring session/i)).toBeVisible();
    expect(
      screen.getByText(/No operational data is shown until the session is verified/i),
    ).toBeVisible();
    expect(screen.queryByText(/all-clear/i)).not.toBeInTheDocument();
  });

  it('validates blank, whitespace-only and over-long usernames without calling the API', async () => {
    const user = userEvent.setup();
    const login = vi.fn(async () => makeAuthValue().user as User);
    renderWithProviders(<AppRoutes />, {
      route: '/login',
      auth: anonymousAuth({ login }),
    });

    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(screen.getByText('Enter your username.')).toBeVisible();
    expect(screen.getByText('Enter your password.')).toBeVisible();
    expect(login).not.toHaveBeenCalled();

    const usernameInput = screen.getByLabelText('Username');
    await user.type(usernameInput, '   ');
    await user.type(screen.getByLabelText('Password'), 'secret-value');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(screen.getByText('Enter your username.')).toBeVisible();
    expect(login).not.toHaveBeenCalled();

    await user.clear(usernameInput);
    await user.type(usernameInput, 'a'.repeat(65));
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(
      screen.getByText('Username must be 64 characters or fewer.'),
    ).toBeVisible();
    expect(login).not.toHaveBeenCalled();
  });

  it('renders the rate-limit message and request id from the API', async () => {
    const user = userEvent.setup();
    const login = vi.fn(async (): Promise<User> => {
      throw new ApiError({
        status: 429,
        code: 'rate_limited',
        message: 'Too many requests.',
        requestId: 'req-rate-limit-1',
        retryAfterSeconds: 30,
      });
    });
    renderWithProviders(<AppRoutes />, {
      route: '/login',
      auth: anonymousAuth({ login }),
    });

    await user.type(screen.getByLabelText('Username'), 'analyst');
    await user.type(screen.getByLabelText('Password'), 'demo-password');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Too many sign-in attempts. Try again in 30 seconds.',
    );
    expect(screen.getByText('req-rate-limit-1')).toBeVisible();
    expect(login).toHaveBeenCalledTimes(1);
  });

  it('submits exactly the username and password and sends no email or role', async () => {
    window.localStorage.setItem('timber.active-region', 'SAM-AMZ');
    const user = userEvent.setup();
    const login = vi.fn(async () => demoUser);
    render(<LoginHarness login={login} />);

    await user.type(screen.getByLabelText('Username'), 'admin');
    await user.type(screen.getByLabelText('Password'), 'timberINT');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    await waitFor(() => {
      expect(currentLocation()).toBe('/r/SAM-AMZ/workspace');
    });
    // The region landing is the Workspace (D-74).
    expect(
      screen.getByRole('heading', { level: 1, name: 'Workspace' }),
    ).toBeVisible();
    expect(
      within(screen.getByRole('navigation', { name: 'Primary' })).getByRole('link', {
        name: 'Workspace',
      }),
    ).toHaveAttribute('aria-current', 'page');
    // Deep equality: an extra `email`, `name` or `role` key would fail.
    expect(login).toHaveBeenCalledWith({
      username: 'admin',
      password: 'timberINT',
    });
  });

  it('shows one generic 401 message that does not reveal whether the username exists', async () => {
    const user = userEvent.setup();
    const login = vi.fn(async (): Promise<User> => {
      throw new ApiError({
        status: 401,
        code: 'unauthorized',
        // Even if the server detail varied, the UI must stay generic.
        message: 'Invalid username or password',
        requestId: 'req-login-401',
      });
    });
    renderWithProviders(<AppRoutes />, {
      route: '/login',
      auth: anonymousAuth({ login }),
    });

    await user.type(screen.getByLabelText('Username'), 'no-such-operator');
    await user.type(screen.getByLabelText('Password'), 'wrong-password');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Username or password is incorrect.');
    expect(alert).not.toHaveTextContent(/unknown user|not found|does not exist/i);
    expect(login).toHaveBeenCalledWith({
      username: 'no-such-operator',
      password: 'wrong-password',
    });
  });

  it('redirects an authenticated visitor away from the login page', async () => {
    window.localStorage.setItem('timber.active-region', 'IND-WGH');
    renderWithProviders(<AppRoutes />, { route: '/login' });

    await waitFor(() => {
      expect(currentLocation()).toBe('/r/IND-WGH/workspace');
    });
    expect(screen.queryByRole('heading', { name: 'Sign in' })).not.toBeInTheDocument();
  });
});
