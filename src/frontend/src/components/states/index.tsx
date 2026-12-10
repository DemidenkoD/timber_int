import type { ReactNode } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { AlertTriangleIcon, CheckIcon, InfoIcon, RefreshIcon } from '@/components/ui/icons';
import { cn } from '@/lib/cn';

interface StateFrameProps {
  children: ReactNode;
  className?: string;
  role?: 'status' | 'alert' | 'region';
  busy?: boolean;
}

function StateFrame({ children, className, role = 'status', busy }: StateFrameProps) {
  return (
    <div
      role={role === 'region' ? undefined : role}
      aria-busy={busy || undefined}
      className={cn(
        'rounded-lg border border-dashed border-slate-300 bg-slate-50/70 px-4 py-4',
        className,
      )}
    >
      {children}
    </div>
  );
}

function StateHeading({ children }: { children: ReactNode }) {
  return <h3 className="text-sm font-semibold text-slate-900">{children}</h3>;
}

function StateBody({ children }: { children: ReactNode }) {
  return <p className="mt-1 max-w-prose text-sm leading-relaxed text-slate-600">{children}</p>;
}

export function LoadingState({
  label = 'data',
  className,
}: {
  label?: string;
  className?: string;
}) {
  return (
    <StateFrame className={className} busy>
      <div className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className="h-3 w-3 animate-spin rounded-full border-2 border-slate-400 border-t-transparent"
        />
        <StateHeading>Loading {label}</StateHeading>
      </div>
      <p className="mt-1 text-xs text-slate-500">
        Waiting for a fresh response. Cached values are not shown as current.
      </p>
      <div className="mt-3 space-y-2" aria-hidden="true">
        <div className="h-2.5 w-3/4 animate-pulse rounded bg-slate-200" />
        <div className="h-2.5 w-1/2 animate-pulse rounded bg-slate-200" />
        <div className="h-2.5 w-2/3 animate-pulse rounded bg-slate-200" />
      </div>
    </StateFrame>
  );
}

export function EmptyState({
  title,
  description,
  action,
  className,
}: {
  title: string;
  description: string;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <StateFrame className={className}>
      <div className="flex items-start gap-2.5">
        <InfoIcon className="mt-0.5 shrink-0 text-slate-500" />
        <div>
          <StateHeading>{title}</StateHeading>
          <StateBody>{description}</StateBody>
          {action ? <div className="mt-3">{action}</div> : null}
        </div>
      </div>
    </StateFrame>
  );
}

export function ErrorState({
  title = 'Could not load data',
  message,
  requestId,
  onRetry,
  className,
}: {
  title?: string;
  message: string;
  requestId?: string;
  onRetry?: () => void;
  className?: string;
}) {
  return (
    <StateFrame role="alert" className={cn('border-red-200 bg-red-50/60', className)}>
      <div className="flex items-start gap-2.5">
        <AlertTriangleIcon className="mt-0.5 shrink-0 text-red-700" />
        <div>
          <StateHeading>{title}</StateHeading>
          <StateBody>{message}</StateBody>
          {requestId ? (
            <p className="mt-2 text-xs text-slate-600">
              Request ID:{' '}
              <code className="rounded bg-white px-1.5 py-0.5 font-mono text-[11px] text-slate-800">
                {requestId}
              </code>
            </p>
          ) : null}
          {onRetry ? (
            <Button
              className="mt-3"
              size="sm"
              variant="secondary"
              onClick={onRetry}
              leadingIcon={<RefreshIcon />}
            >
              Retry
            </Button>
          ) : null}
        </div>
      </div>
    </StateFrame>
  );
}

export function PartialState({
  title = 'Partial coverage',
  description,
  missing = [],
  className,
}: {
  title?: string;
  description: string;
  missing?: string[];
  className?: string;
}) {
  return (
    <StateFrame className={cn('border-amber-200 bg-amber-50/60', className)}>
      <div className="flex items-start gap-2.5">
        <AlertTriangleIcon className="mt-0.5 shrink-0 text-amber-700" />
        <div>
          <Badge tone="warning">PARTIAL</Badge>
          <div className="mt-2">
            <StateHeading>{title}</StateHeading>
            <StateBody>{description}</StateBody>
          </div>
          {missing.length > 0 ? (
            <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-slate-700">
              {missing.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          ) : null}
        </div>
      </div>
    </StateFrame>
  );
}

export function StaleState({
  title = 'Stale data',
  description,
  lastGoodAt = 'UNKNOWN',
  className,
}: {
  title?: string;
  description: string;
  lastGoodAt?: string;
  className?: string;
}) {
  return (
    <StateFrame className={cn('border-amber-200 bg-amber-50/60', className)}>
      <div className="flex items-start gap-2.5">
        <AlertTriangleIcon className="mt-0.5 shrink-0 text-amber-700" />
        <div>
          <Badge tone="warning">STALE</Badge>
          <div className="mt-2">
            <StateHeading>{title}</StateHeading>
            <StateBody>{description}</StateBody>
            <p className="mt-2 text-xs text-slate-600">
              Last good data:{' '}
              <span className="font-mono text-[11px] text-slate-800">{lastGoodAt}</span>
            </p>
          </div>
        </div>
      </div>
    </StateFrame>
  );
}

export function UnknownState({
  title = 'Data unavailable',
  description,
  className,
}: {
  title?: string;
  description: string;
  className?: string;
}) {
  return (
    <StateFrame className={cn('border-slate-300 bg-white', className)}>
      <div className="flex items-start gap-2.5">
        <span
          aria-hidden="true"
          className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full border border-dashed border-slate-400 font-mono text-[11px] font-bold text-slate-500"
        >
          ?
        </span>
        <div>
          <Badge tone="neutral" className="border-dashed">
            UNKNOWN
          </Badge>
          <div className="mt-2">
            <StateHeading>{title}</StateHeading>
            <StateBody>{description}</StateBody>
            <p className="mt-2 text-xs font-medium text-slate-600">
              No data is not the same as no hazard. This view is not an all-clear.
            </p>
          </div>
        </div>
      </div>
    </StateFrame>
  );
}

export function FreshState({
  title,
  description,
  className,
}: {
  title: string;
  description: string;
  className?: string;
}) {
  return (
    <StateFrame className={cn('border-emerald-200 bg-emerald-50/50', className)}>
      <div className="flex items-start gap-2.5">
        <CheckIcon className="mt-0.5 shrink-0 text-emerald-700" />
        <div>
          <Badge tone="success">FRESH</Badge>
          <div className="mt-2">
            <StateHeading>{title}</StateHeading>
            <StateBody>{description}</StateBody>
          </div>
        </div>
      </div>
    </StateFrame>
  );
}
