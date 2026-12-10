import { Badge } from '@/components/ui/Badge';
import { cn } from '@/lib/cn';
import type { FeedState } from '@/shell/feedStatus';

const TONES: Record<
  FeedState,
  'success' | 'warning' | 'danger' | 'neutral'
> = {
  FRESH: 'success',
  STALE: 'warning',
  PARTIAL: 'warning',
  FAILED: 'danger',
  UNKNOWN: 'neutral',
};

export function FeedStatusBadge({
  state,
  className,
}: {
  state: FeedState;
  className?: string;
}) {
  return (
    <Badge
      tone={TONES[state]}
      className={cn(
        state === 'UNKNOWN' && 'border-dashed text-slate-600',
        className,
      )}
      title={
        state === 'UNKNOWN'
          ? 'Freshness is unknown. Unknown is not an all-clear.'
          : state === 'FAILED'
            ? 'The provider failed. Last-good data, if any, may be stale.'
            : `Provider freshness: ${state}`
      }
    >
      <span aria-hidden="true" className="text-[10px] leading-none">
        ●
      </span>
      {state}
    </Badge>
  );
}
