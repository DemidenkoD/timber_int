import { useEffect, useRef } from 'react';
import { cn } from '@/lib/cn';

export type FeedbackTone = 'error' | 'stale' | 'success' | 'notice';

export interface Feedback {
  tone: FeedbackTone;
  message: string;
  code?: string;
  requestId?: string;
}

const TONES: Record<FeedbackTone, string> = {
  error: 'border-red-200 bg-red-50/70 text-red-950',
  stale: 'border-amber-300 bg-amber-50 text-amber-950',
  success: 'border-emerald-200 bg-emerald-50/70 text-emerald-950',
  notice: 'border-sky-200 bg-sky-50/70 text-sky-950',
};

/**
 * Async mutation feedback. Errors get `role="alert"`; successes and notices get
 * `role="status"`. The container is focused when it appears so a keyboard user
 * is not left on a submit button that no longer applies.
 */
export function FeedbackNotice({ feedback }: { feedback: Feedback | null }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (feedback) ref.current?.focus();
  }, [feedback]);

  if (!feedback) return null;

  const assertive = feedback.tone === 'error' || feedback.tone === 'stale';

  return (
    <div
      ref={ref}
      tabIndex={-1}
      role={assertive ? 'alert' : 'status'}
      aria-live={assertive ? 'assertive' : 'polite'}
      className={cn(
        'rounded-md border px-3 py-2 text-xs leading-relaxed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1',
        TONES[feedback.tone],
      )}
    >
      <span className="font-semibold">
        {feedback.tone === 'stale'
          ? 'Change not applied — stale version.'
          : feedback.tone === 'error'
            ? 'The server refused this change.'
            : feedback.tone === 'success'
              ? 'Recorded by the server.'
              : 'Notice.'}
      </span>{' '}
      <span>{feedback.message}</span>
      {feedback.code ? (
        <span className="ml-1 font-mono text-[11px] opacity-80">({feedback.code})</span>
      ) : null}
      {feedback.requestId ? (
        <span className="mt-1 block font-mono text-[11px] opacity-70">
          Request ID: {feedback.requestId}
        </span>
      ) : null}
    </div>
  );
}
