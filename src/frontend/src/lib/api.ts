/**
 * Typed API client for the Timber Intelligence backend — public barrel.
 *
 * Everything is same-origin by default (`/api/v1`) and sent with credentials so
 * the HttpOnly refresh cookie is included. The browser never contacts weather,
 * warning or AI providers directly and never receives provider keys.
 *
 * The implementation lives in `src/lib/api/<domain>.ts` (T1-83). This module
 * re-exports the entire previous surface, so every existing
 * `import { … } from '@/lib/api'` keeps working unchanged. New code may import a
 * domain module directly, but the barrel remains the supported entry point.
 *
 * Internal pieces (`./api/http`, the 401 emitter) are deliberately not
 * re-exported: the request layer is an implementation detail of the clients.
 */

export * from './api/admin';
export * from './api/alerts';
export * from './api/audit';
export * from './api/auth';
export * from './api/caseExport';
export * from './api/cases';
export * from './api/contract';
export * from './api/contractors';
export * from './api/errors';
export * from './api/map';
export * from './api/notifications';
export * from './api/priority';
export * from './api/regions';
export { getAccessToken, onUnauthorized, setAccessToken } from './api/session';
