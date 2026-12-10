/**
 * Minimal JSON request helper for the v0.2 clients (`apiWorkspace`, `apiCases`).
 *
 * `src/lib/api.ts` is shared and read-only for this task, and its `request`
 * helper is not exported. This module reuses only its exported base URL,
 * access-token accessor and error type — it does not re-implement the shared
 * client, and it never contacts a provider directly.
 */

import { API_BASE_URL, ApiError, getAccessToken } from '@/lib/api';

interface ProblemBody {
  code?: string;
  message?: string;
  request_id?: string;
  detail?: unknown;
}

export interface JsonRequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  signal?: AbortSignal;
  fallbackMessage?: string;
}

function newRequestId(): string {
  const cryptoRef = globalThis.crypto;
  if (cryptoRef && typeof cryptoRef.randomUUID === 'function') {
    return cryptoRef.randomUUID();
  }
  return `req-${Date.now().toString(36)}-${Math.random().toString(16).slice(2)}`;
}

function defaultMessage(status: number): string {
  if (status === 401) return 'Your session is not valid. Sign in again.';
  if (status === 403) return 'You do not have access to this resource.';
  if (status === 404) return 'The requested resource was not found.';
  if (status === 409) return 'The request conflicts with the current state.';
  if (status === 422) return 'The request was rejected by validation.';
  if (status === 429) return 'Too many requests. Try again shortly.';
  if (status >= 500) return 'The service is temporarily unavailable.';
  return 'The request could not be completed.';
}

async function readProblem(response: Response): Promise<ProblemBody> {
  const contentType = response.headers.get('content-type') ?? '';
  if (contentType.includes('application/json')) {
    try {
      const parsed = (await response.json()) as unknown;
      if (parsed !== null && typeof parsed === 'object') {
        return parsed as ProblemBody;
      }
      return {};
    } catch {
      return {};
    }
  }
  try {
    const text = await response.text();
    return text.trim().length > 0 ? { message: text.trim() } : {};
  } catch {
    return {};
  }
}

export async function requestJson<T>(
  path: string,
  options: JsonRequestOptions = {},
): Promise<T> {
  const token = getAccessToken();
  const requestId = newRequestId();
  const headers: Record<string, string> = {
    Accept: 'application/json',
    'X-Request-ID': requestId,
  };
  if (options.body !== undefined) headers['Content-Type'] = 'application/json';
  if (token) headers.Authorization = `Bearer ${token}`;

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: options.method ?? 'GET',
      credentials: 'include',
      headers,
      ...(options.body !== undefined
        ? { body: JSON.stringify(options.body) }
        : {}),
      ...(options.signal ? { signal: options.signal } : {}),
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw error;
    }
    throw new ApiError({
      status: 0,
      code: 'network_error',
      message:
        options.fallbackMessage ??
        'The service could not be reached. Check your connection and try again.',
      requestId,
    });
  }

  const responseRequestId =
    response.headers.get('x-request-id') ?? requestId;

  if (!response.ok) {
    const body = await readProblem(response);
    throw new ApiError({
      status: response.status,
      code: body.code ?? `http_${response.status}`,
      // A server message is rendered verbatim, including 403/422 codes.
      message:
        body.message ??
        options.fallbackMessage ??
        defaultMessage(response.status),
      requestId: body.request_id ?? responseRequestId,
    });
  }

  if (response.status === 204) return undefined as T;
  const contentType = response.headers.get('content-type') ?? '';
  if (contentType.includes('application/json')) {
    return (await response.json()) as T;
  }
  return (await response.text()) as T;
}
