/**
 * In-memory access token and the 401 subscriber hook.
 *
 * The token is never persisted (no localStorage, no cookie set from script);
 * the refresh token stays in the server's HttpOnly cookie. Split out of the
 * former `lib/api.ts` monolith (T1-83) so the request layer and every domain
 * client share one store.
 */

let accessToken: string | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

type UnauthorizedListener = () => void;
const unauthorizedListeners = new Set<UnauthorizedListener>();

/** Subscribe to 401 responses from authenticated endpoints. Returns unsubscribe. */
export function onUnauthorized(listener: UnauthorizedListener): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

export function emitUnauthorized(): void {
  for (const listener of unauthorizedListeners) listener();
}
