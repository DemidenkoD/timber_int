import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import {
  ApiError,
  getCurrentUser,
  login as apiLogin,
  logout as apiLogout,
  onUnauthorized,
  refreshSession,
  setAccessToken,
  type AuthResponse,
  type User,
} from '@/lib/api';
import { permittedRegions, regionCodesForUser } from '@/lib/regions';
import { AuthContext, type AuthStatus } from '@/state/auth';

interface AuthProviderProps {
  children: ReactNode;
  /**
   * When false, skip the refresh-cookie bootstrap. Used by component tests
   * that inject an AuthContext value; production always bootstraps.
   */
  bootstrap?: boolean;
}

function invalidSession(message: string): ApiError {
  return new ApiError({
    status: 502,
    code: 'invalid_auth_response',
    message,
    requestId: 'client',
  });
}

async function applySession(payload: AuthResponse): Promise<User> {
  if (!payload || typeof payload.access_token !== 'string' || payload.access_token.length === 0) {
    throw invalidSession('The sign-in response did not include an access token.');
  }
  setAccessToken(payload.access_token);
  try {
    return payload.user ?? (await getCurrentUser());
  } catch (error) {
    setAccessToken(null);
    throw error;
  }
}

export function AuthProvider({ children, bootstrap = true }: AuthProviderProps) {
  const [status, setStatus] = useState<AuthStatus>(bootstrap ? 'booting' : 'anonymous');
  const [user, setUser] = useState<User | null>(null);

  useEffect(() => {
    if (!bootstrap) return;
    let cancelled = false;

    const restore = async () => {
      try {
        const payload = await refreshSession();
        const nextUser = await applySession(payload);
        if (cancelled) return;
        setUser(nextUser);
        setStatus('authenticated');
      } catch {
        if (cancelled) return;
        setAccessToken(null);
        setUser(null);
        setStatus('anonymous');
      }
    };

    void restore();
    return () => {
      cancelled = true;
    };
  }, [bootstrap]);

  useEffect(
    () =>
      onUnauthorized(() => {
        setAccessToken(null);
        setUser(null);
        setStatus('anonymous');
      }),
    [],
  );

  const login = useCallback(async (credentials: { username: string; password: string }) => {
    const payload = await apiLogin(credentials);
    const nextUser = await applySession(payload);
    setUser(nextUser);
    setStatus('authenticated');
    return nextUser;
  }, []);

  const logout = useCallback(async () => {
    try {
      await apiLogout();
    } catch {
      // Local session is cleared even when revocation cannot reach the API.
    } finally {
      setAccessToken(null);
      setUser(null);
      setStatus('anonymous');
    }
  }, []);

  const refresh = useCallback(async () => {
    const payload = await refreshSession();
    const nextUser = await applySession(payload);
    setUser(nextUser);
    setStatus('authenticated');
    return nextUser;
  }, []);

  const regions = useMemo(
    () => permittedRegions(regionCodesForUser(user)),
    [user],
  );

  const value = useMemo(
    () => ({ status, user, regions, login, logout, refresh }),
    [status, user, regions, login, logout, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
