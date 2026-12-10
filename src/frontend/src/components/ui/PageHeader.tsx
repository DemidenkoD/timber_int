import type { ReactNode } from 'react';
import type { DataStatus } from '@/components/states/data-status';
import { Badge } from '@/components/ui/Badge';
import { HelpTip } from '@/components/ui/HelpTip';
import { FreshnessBadge, ModeBadge, CURRENT_MODE } from '@/components/ui/ModeBadges';
import { useIntegrationHealthStripVisible } from '@/components/ui/integrationHealth';
import type { Mode } from '@/lib/api';
import type { RegionDefinition } from '@/lib/regions';
import { cn } from '@/lib/cn';

interface PageHeaderProps {
  title: string;
  /**
   * Short, always-visible subtitle or current-state statement (e.g. a count or
   * a `UNKNOWN` line). Do not put an explanation here — use `help` (D-79).
   */
  description?: string;
  /**
   * Explanation of how the screen works, rendered in a `?` popover beside the
   * title (D-79). State, counts, scope and mode labels stay in `description`,
   * the region block or the badges; they are never hidden here.
   */
  help?: ReactNode;
  region?: RegionDefinition;
  /**
   * Integration health for this page. Rendered as the header badge only when
   * the shell's persistent strip is not on screen (D-82): region routes get the
   * single strip label, while the global destination and `/admin` render it
   * here so they never lose the health label.
   */
  status?: DataStatus;
  /**
   * Namespace shown in the header badge. Defaults to the Phase 1 LIVE
   * namespace; pages that expose an explicit REPLAY view pass it through so
   * the chrome never claims LIVE for replay rows.
   */
  mode?: Mode;
  eyebrow?: string;
  actions?: ReactNode;
  className?: string;
}

export function PageHeader({
  title,
  description,
  help,
  region,
  status = 'UNKNOWN',
  mode = CURRENT_MODE,
  eyebrow,
  actions,
  className,
}: PageHeaderProps) {
  // Exactly one integration-health label on screen: the shell strip owns it
  // where the strip renders; elsewhere the header supplies it (D-82).
  const stripVisible = useIntegrationHealthStripVisible();
  // The region note is an explanation, not state: the scope label below already
  // states the current scope. It joins the page explanation instead of
  // repeating itself as a permanent paragraph (D-79).
  const regionExplanation = region
    ? 'Region geometry and scope are operational approximations.'
    : null;
  const helpContent =
    help || regionExplanation ? (
      <>
        {help}
        {help && regionExplanation ? ' ' : null}
        {regionExplanation}
      </>
    ) : null;

  return (
    <header className={cn('mb-4 border-b border-slate-200/90 pb-3.5', className)}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          {eyebrow ? (
            <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
              {eyebrow}
            </p>
          ) : null}
          <div className="mt-0.5 flex flex-wrap items-center gap-1.5">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-950 sm:text-[26px]">
              {title}
            </h1>
            {helpContent ? <HelpTip label={title}>{helpContent}</HelpTip> : null}
          </div>
          {description ? (
            <p className="mt-1 max-w-3xl text-sm leading-relaxed text-slate-600">
              {description}
            </p>
          ) : null}
          {region ? (
            <p className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm text-slate-700">
              <span className="rounded bg-slate-200/70 px-1.5 py-0.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-slate-700">
                {region.code}
              </span>
              <span className="font-medium">{region.name}</span>
              <span className="text-xs text-slate-500">
                Scope: {region.scopeNote}
              </span>
            </p>
          ) : null}
        </div>
        {!stripVisible || actions ? (
          <div className="flex flex-wrap items-center gap-2">
            {stripVisible ? null : (
              <>
                <ModeBadge mode={mode} />
                <FreshnessBadge status={status} />
              </>
            )}
            {actions}
          </div>
        ) : null}
      </div>
    </header>
  );
}

interface EmptyScopeProps {
  title?: string;
  message?: string;
}

/** Shown when the account has no permitted region: no tabs and no data. */
export function NoPermittedRegion({
  title = 'No permitted region',
  message = 'Your account has no region scope. Ask an administrator to assign at least one region before using the operational workspace.',
}: EmptyScopeProps) {
  return (
    <div className="mx-auto max-w-2xl py-10">
      <div className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center shadow-panel">
        <Badge tone="warning">No region access</Badge>
        <h1 className="mt-4 text-xl font-semibold tracking-tight text-slate-950">
          {title}
        </h1>
        <p className="mx-auto mt-2 max-w-md text-sm leading-relaxed text-slate-600">
          {message}
        </p>
        <p className="mt-4 text-xs text-slate-500">
          No operational data is displayed without a region. This is not an
          all-clear.
        </p>
      </div>
    </div>
  );
}
