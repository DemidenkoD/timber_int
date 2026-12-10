import { ApiError } from '@/lib/api';

export interface LoadFailure {
  message: string;
  requestId?: string;
  status?: number;
}

export type Loadable<T> =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'loaded'; data: T }
  | { kind: 'error'; failure: LoadFailure };

export function toFailure(error: unknown): LoadFailure {
  if (error instanceof ApiError) {
    return {
      message: error.message,
      requestId: error.requestId,
      status: error.status,
    };
  }
  if (error instanceof Error) {
    return { message: error.message };
  }
  return { message: 'The service could not be reached.' };
}
