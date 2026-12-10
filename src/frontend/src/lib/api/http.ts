/**
 * Internal fetch layer: one request path for every domain client.
 *
 * Keeps the bearer token in a header (never a URL), sends `X-Request-ID`,
 * defaults to 15 s, maps failures to `ApiError` and fires the 401 hook. This
 * module is deliberately *not* re-exported by the `lib/api.ts` barrel: domain
 * clients import it directly, consumers keep using the public clients.
 *
 * Split out of the former `lib/api.ts` monolith (T1-83).
 */

import { API_BASE_URL, ApiError, type ProblemBody } from './errors';
import { emitUnauthorized, getAccessToken } from './session';

export const DEFAULT_TIMEOUT_MS = 15_000;

export function newRequestId(): string {
  const cryptoRef = globalThis.crypto;
  if (cryptoRef && typeof cryptoRef.randomUUID === 'function') {
    return cryptoRef.randomUUID();
  }
  return `req-${Date.now().toString(36)}-${Math.random().toString(16).slice(2)}`;
}

export function parseRetryAfter(value: string | null): number | undefined {
  if (!value) return undefined;
  const seconds = Number.parseInt(value, 10);
  if (Number.isFinite(seconds) && seconds >= 0) return seconds;
  const date = Date.parse(value);
  if (!Number.isNaN(date)) {
    return Math.max(0, Math.ceil((date - Date.now()) / 1000));
  }
  return undefined;
}

export async function readBody(response: Response): Promise<unknown> {
  if (response.status === 204) return undefined;
  const contentType = response.headers.get('content-type') ?? '';
  if (contentType.includes('application/json')) {
    try {
      return (await response.json()) as unknown;
    } catch {
      return undefined;
    }
  }
  try {
    return await response.text();
  } catch {
    return undefined;
  }
}

export function problemFromBody(
  body: unknown,
  status: number,
  fallbackRequestId: string,
): ApiError {
  const problem: ProblemBody =
    body !== null && typeof body === 'object' ? (body as ProblemBody) : {};

  let message = problem.message;
  if (!message && typeof body === 'string' && body.trim().length > 0) {
    message = body.trim().slice(0, 300);
  }
  if (!message) {
    message =
      status === 401
        ? 'Your session is not valid. Sign in again.'
        : status === 403
          ? 'You do not have access to this resource.'
          : status === 404
            ? 'The requested resource was not found.'
            : status === 429
              ? 'Too many requests. Try again shortly.'
              : status >= 500
                ? 'The service is temporarily unavailable.'
                : 'The request could not be completed.';
  }

  return new ApiError({
    status,
    code: problem.code ?? `http_${status}`,
    message,
    requestId: problem.request_id ?? fallbackRequestId,
  });
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  auth?: boolean;
  timeoutMs?: number;
  headers?: Record<string, string>;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const {
    method = 'GET',
    body,
    auth = true,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    headers = {},
  } = options;

  const requestId = newRequestId();
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);

  const finalHeaders: Record<string, string> = {
    Accept: 'application/json',
    'X-Request-ID': requestId,
    ...headers,
  };
  if (body !== undefined) finalHeaders['Content-Type'] = 'application/json';
  const token = auth ? getAccessToken() : null;
  if (token) {
    finalHeaders.Authorization = `Bearer ${token}`;
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers: finalHeaders,
      credentials: 'include',
      signal: controller.signal,
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    });
  } catch (error) {
    const aborted =
      error instanceof DOMException && error.name === 'AbortError';
    throw new ApiError({
      status: 0,
      code: aborted ? 'timeout' : 'network_error',
      message: aborted
        ? 'The service did not respond in time.'
        : 'The service could not be reached. Check your connection and try again.',
      requestId,
    });
  } finally {
    clearTimeout(timeout);
  }

  const responseRequestId =
    response.headers.get('x-request-id') ?? requestId;

  if (!response.ok) {
    const error = problemFromBody(
      await readBody(response),
      response.status,
      responseRequestId,
    );
    const retryAfter = parseRetryAfter(response.headers.get('retry-after'));
    const failure =
      retryAfter === undefined
        ? error
        : new ApiError({
            status: error.status,
            code: error.code,
            message: error.message,
            requestId: error.requestId,
            retryAfterSeconds: retryAfter,
          });

    if (response.status === 401 && !path.startsWith('/auth/login') && !path.startsWith('/auth/refresh')) {
      emitUnauthorized();
    }
    throw failure;
  }

  const parsed = await readBody(response);
  if (parsed === undefined) return undefined as T;
  return parsed as T;
}

export function appendQueryValue(
  params: URLSearchParams,
  key: string,
  value: string | number | null | undefined,
): void {
  if (value === null || value === undefined) return;
  if (typeof value === 'string' && value.trim().length === 0) return;
  params.set(key, typeof value === 'string' ? value : String(value));
}

export async function requestMultipart<T>(path: string, form: FormData): Promise<T> {
  const requestId = newRequestId();
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);

  const headers: Record<string, string> = {
    Accept: 'application/json',
    'X-Request-ID': requestId,
  };
  const token = getAccessToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: 'POST',
      headers,
      credentials: 'include',
      body: form,
      signal: controller.signal,
    });
  } catch (error) {
    const aborted =
      error instanceof DOMException && error.name === 'AbortError';
    throw new ApiError({
      status: 0,
      code: aborted ? 'timeout' : 'network_error',
      message: aborted
        ? 'The service did not respond in time.'
        : 'The service could not be reached. Check your connection and try again.',
      requestId,
    });
  } finally {
    clearTimeout(timeout);
  }

  const responseRequestId = response.headers.get('x-request-id') ?? requestId;
  if (!response.ok) {
    const failure = problemFromBody(
      await readBody(response),
      response.status,
      responseRequestId,
    );
    if (response.status === 401) emitUnauthorized();
    throw failure;
  }
  const parsed = await readBody(response);
  return parsed as T;
}
