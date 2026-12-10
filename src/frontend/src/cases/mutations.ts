import { ApiError } from '@/lib/api';
import type { Feedback } from './FeedbackNotice';
import { toFailure } from './format';

export interface MutationFailure {
  feedback: Feedback;
  /** True when the write lost the version race; the caller must re-read. */
  stale: boolean;
}

/**
 * Turn a failed mutation into honest operator copy.
 *
 * `STALE_VERSION` means the write did not apply: the case is re-read and the
 * operator is told to review the new version before retrying. No optimistic
 * success is shown anywhere.
 */
export function mutationFailure(
  error: unknown,
  version: number,
  action: string,
): MutationFailure {
  if (error instanceof ApiError && error.code === 'STALE_VERSION') {
    return {
      stale: true,
      feedback: {
        tone: 'stale',
        message: `The case changed since version ${version} was loaded. Your ${action} was NOT applied. The case has been re-read; review the current version before retrying.`,
        code: error.code,
        requestId: error.requestId,
      },
    };
  }

  if (error instanceof ApiError && error.code === 'COMPLIANCE_CLOSED') {
    return {
      stale: false,
      feedback: {
        tone: 'error',
        message: `${error.message} The acquisition is already confirmed (IN_TRANSPORT) or the case is terminal, so the server closed compliance evidence submission. No review was stored.`,
        code: error.code,
        requestId: error.requestId,
      },
    };
  }

  if (error instanceof ApiError && error.code === 'COMPLIANCE_INCOMPLETE') {
    return {
      stale: false,
      feedback: {
        tone: 'error',
        message: `${error.message} The server blocked the transport confirmation: the latest checklist review is not PASSED, or core evidence is missing, expired or UNKNOWN. Nothing was written. Fix the compliance checklist and submit a new review before retrying.`,
        code: error.code,
        requestId: error.requestId,
      },
    };
  }

  const failure = toFailure(error);
  return {
    stale: false,
    feedback: {
      tone: 'error',
      message: failure.message,
      ...(failure.code ? { code: failure.code } : {}),
      ...(failure.requestId ? { requestId: failure.requestId } : {}),
    },
  };
}
