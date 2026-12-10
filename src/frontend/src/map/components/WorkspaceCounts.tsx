import { Link, useInRouterContext } from 'react-router-dom';
import type { Mode } from '@/lib/api';
import type {
  WorkspaceResponse,
  WorkspaceWindow,
  WorkspaceWindows,
} from '@/lib/apiWorkspace';
import { cn } from '@/lib/cn';

const WINDOW_LABELS: Record<WorkspaceWindow, string> = {
  now: 'Active now',
  next_24h: 'Next 24h',
  next_72h: 'Next 72h',
  all: 'All',
};

/** The workspace `windows` object uses `active_now`; the URL uses `now`. */
const WINDOW_COUNT_KEYS: Record<WorkspaceWindow, keyof WorkspaceWindows> = {
  now: 'active_now',
  next_24h: 'next_24h',
  next_72h: 'next_72h',
  all: 'all',
};

interface WorkspaceCountsProps {
  regionCode: string;
  window: WorkspaceWindow;
  mode?: Mode;
  /** The server projection; `null` while it is loading or after a failure. */
  workspace: WorkspaceResponse | null;
  loading: boolean;
  failed: boolean;
  className?: string;
}

/**
 * D-85: one compact count line in the workspace header, above the map.
 *
 * Every number is server-published: the selected window's impactful count from
 * `windows`, the open-case count from `open_cases` and the new
 * `awaiting_approval` field. The line never adds up or re-derives a count, so a
 * loading workspace reads `…` and a failed one reads `UNKNOWN`, never `0`.
 *
 * The counts are deliberately not links: the Cases list filters are draft
 * state, not URL state, so a per-count link would land on an unfiltered table
 * and misstate the number. One `Work queue →` link opens the unfiltered queue.
 */
export function WorkspaceCounts({
  regionCode,
  window,
  mode = 'LIVE',
  workspace,
  loading,
  failed,
  className,
}: WorkspaceCountsProps) {
  const inRouter = useInRouterContext();
  const windowLabel = WINDOW_LABELS[window];
  const pending = loading || (!workspace && !failed);
  const workQueueHref =
    mode === 'REPLAY'
      ? `/r/${regionCode}/cases?mode=REPLAY`
      : `/r/${regionCode}/cases`;
  const linkClassName =
    'whitespace-nowrap rounded font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600';

  const impactful = failed
    ? 'UNKNOWN'
    : pending || workspace === null
      ? '…'
      : String(workspace.windows[WINDOW_COUNT_KEYS[window]]);
  const openCases = failed
    ? 'UNKNOWN'
    : pending || workspace === null
      ? '…'
      : String(workspace.open_cases.length);
  const awaitingApproval = failed
    ? 'UNKNOWN'
    : pending || workspace === null
      ? '…'
      : String(workspace.awaiting_approval);

  return (
    <div
      role="group"
      aria-label="Workspace counts"
      data-testid="workspace-counts"
      className={cn(
        'flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5 text-xs text-slate-600',
        className,
      )}
    >
      <span className="whitespace-nowrap font-medium text-slate-800">
        {windowLabel}
      </span>
      <span aria-hidden="true" className="text-slate-400">
        {' · '}
      </span>
      <span className="inline-flex items-baseline gap-1 whitespace-nowrap">
        <span
          data-testid="workspace-count-impactful"
          title={`Impactful alerts in the ${windowLabel} window`}
          className="font-mono text-xs font-semibold text-slate-900"
        >
          {impactful}
        </span>{' '}
        <span>impactful</span>
      </span>
      <span aria-hidden="true" className="text-slate-400">
        {' · '}
      </span>
      <span className="inline-flex items-baseline gap-1 whitespace-nowrap">
        <span
          data-testid="workspace-count-open-cases"
          className="font-mono text-xs font-semibold text-slate-900"
        >
          {openCases}
        </span>{' '}
        <span>open cases</span>
      </span>
      <span aria-hidden="true" className="text-slate-400">
        {' · '}
      </span>
      <span className="inline-flex items-baseline gap-1 whitespace-nowrap">
        <span
          data-testid="workspace-count-awaiting-approval"
          className="font-mono text-xs font-semibold text-slate-900"
        >
          {awaitingApproval}
        </span>{' '}
        <span>awaiting approval</span>
      </span>
      <span aria-hidden="true" className="text-slate-400">
        {' · '}
      </span>
      {inRouter ? (
        <Link to={workQueueHref} className={linkClassName}>
          Work queue →
        </Link>
      ) : (
        <a href={workQueueHref} className={linkClassName}>
          Work queue →
        </a>
      )}
    </div>
  );
}
