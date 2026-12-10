import { createContext, useContext } from 'react';
import type { User } from '@/lib/api';
import type { RegionDefinition } from '@/lib/regions';

export type AuthStatus = 'booting' | 'authenticated' | 'anonymous';

export interface AuthContextValue {
  status: AuthStatus;
  user: User | null;
  /** Regions the caller may access, in canonical order. Empty means none. */
  regions: RegionDefinition[];
  login: (credentials: { username: string; password: string }) => Promise<User>;
  logout: () => Promise<void>;
  refresh: () => Promise<User | null>;
}

export const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}

export function userDisplayName(user: User | null): string {
  if (!user) return 'Signed-out user';
  return user.display_name ?? user.username;
}
