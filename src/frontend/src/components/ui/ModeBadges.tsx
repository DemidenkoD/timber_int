import type { ReactNode } from 'react';
import { Badge } from '@/components/ui/Badge';
import { LockIcon } from '@/components/ui/icons';
import type { Mode } from '@/lib/api';
import type { DataStatus } from '@/components/states/data-status';
import { cn } from '@/lib/cn';

/** Phase 1 is always LIVE and always AI-free. */
export const CURRENT_MODE: Mode = 'LIVE';

export function ModeBadge({ mode }: { mode: Mode }) {
  const live = mode === 'LIVE';
  return (
    <Badge
      tone={live ? 'success' : 'warning'}
      title={
        live
          ? 'Live operational namespace'
          : 'Replay namespace — synthetic scenario data'
      }
    >
      <span
        aria-hidden="true"
        className={cn(
          'h-1.5 w-1.5 rounded-full',
          live ? 'bg-emerald-600' : 'bg-amber-600',
        )}
      />
      {mode}
    </Badge>
  );
}

export function AiBadge({ onDark = false }: { onDark?: boolean }) {
  return (
    <Badge
      tone="neutral"
      className={
        onDark
          ? 'border-slate-400 bg-slate-900/40 text-slate-100'
          : 'border-slate-400 bg-white text-slate-700'
      }
      icon={<LockIcon className={onDark ? 'text-slate-300' : 'text-slate-500'} />}
      title="Phase 1 is deterministic and AI-free. No AI provider is called."
    >
      AI OFF
    </Badge>
  );
}

const statusTone: Record<DataStatus, 'neutral' | 'success' | 'warning' | 'danger' | 'info'> = {
  LOADING: 'neutral',
  FRESH: 'success',
  STALE: 'warning',
  PARTIAL: 'warning',
  ERROR: 'danger',
  UNKNOWN: 'neutral',
};

export function FreshnessBadge({
  status,
  label,
  className,
}: {
  status: DataStatus;
  /** Optional context-aware text (D-82 aggregate label). Defaults to Actual. */
  label?: string;
  className?: string;
}) {
  const text = label ?? (status === 'FRESH' ? 'Actual' : status);
  return (
    <Badge
      tone={statusTone[status]}
      className={cn(status === 'UNKNOWN' && 'border-dashed text-slate-600', className)}
      title={
        status === 'UNKNOWN'
          ? 'Integration health: UNKNOWN — no successful data has been received. Unknown is not an all-clear.'
          : `Integration health: ${text}`
      }
    >
      <span aria-hidden="true" className="text-[10px] leading-none">
        ●
      </span>
      {text}
    </Badge>
  );
}

export function OfficialWarningBadge({ provider }: { provider?: string }) {
  return (
    <Badge tone="official" icon={<span aria-hidden="true">⚠</span>} title="Official warning — distinct from internal rule alerts">
      Official warning{provider ? ` · ${provider}` : ''}
    </Badge>
  );
}

export function InternalAlertBadge() {
  return (
    <Badge tone="info" icon={<span aria-hidden="true">◆</span>} title="Internal rule-based alert">
      Internal alert
    </Badge>
  );
}

export function StatusText({ children }: { children: ReactNode }) {
  return <span className="text-xs font-medium text-slate-600">{children}</span>;
}
