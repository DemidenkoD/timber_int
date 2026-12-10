/**
 * Authentication and process/system health endpoints.
 *
 * Split out of the former `lib/api.ts` monolith (T1-83). Login and refresh are
 * the only unauthenticated calls; the refresh token travels as an HttpOnly
 * cookie set by the server.
 */

import type { AuthResponse, HealthStatus, User } from './contract';
import { request } from './http';

export interface LoginCredentials {
  username: string;
  password: string;
}

/** POST /auth/login — the refresh token is set as an HttpOnly cookie. */
export function login(credentials: LoginCredentials): Promise<AuthResponse> {
  return request<AuthResponse>('/auth/login', {
    method: 'POST',
    auth: false,
    body: credentials,
  });
}

/** POST /auth/refresh — restores a session from the HttpOnly refresh cookie. */
export function refreshSession(): Promise<AuthResponse> {
  return request<AuthResponse>('/auth/refresh', {
    method: 'POST',
    auth: false,
  });
}

/** POST /auth/logout — revokes the refresh token. */
export function logout(): Promise<void> {
  return request<void>('/auth/logout', { method: 'POST' });
}

/** GET /auth/me — current user and region scope. */
export async function getCurrentUser(): Promise<User> {
  const payload = await request<User | { user: User }>('/auth/me');
  if (payload && typeof payload === 'object' && 'user' in payload) {
    return payload.user;
  }
  return payload as User;
}

/** GET /health/live — process liveness. */
export function getHealthLive(): Promise<HealthStatus> {
  return request<HealthStatus>('/health/live', { auth: false });
}

/** GET /health/ready — dependency readiness. */
export function getHealthReady(): Promise<HealthStatus> {
  return request<HealthStatus>('/health/ready', { auth: false });
}

/** GET /health/integrations — provider and ingestion health. */
export function getHealthIntegrations(): Promise<HealthStatus> {
  return request<HealthStatus>('/health/integrations');
}
