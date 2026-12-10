import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import type { Mode } from '@/lib/api';
import { cn } from '@/lib/cn';
import type {
  WorkspaceHidden,
  WorkspaceWindow,
  WorkspaceWindows,
} from '@/lib/apiWorkspace';
import {
  isoToRegionLocalInput,
  regionLocalInputToIso,
} from '@/lib/formatLabels';
import { formatLocal, formatUtc } from '@/map/time';

interface AcquisitionBarProps {
  window: WorkspaceWindow;
  windows: WorkspaceWindows | null;
  hidden: WorkspaceHidden | null;
  showAll: boolean;
  asOf: string | null;
  referenceAt: string | null;
  timeZone?: string;
  mode?: Mode;
  loading: boolean;
  failed: boolean;
  canCreate: boolean;
  onCreateCase: () => void;
  onWindowChange: (value: WorkspaceWindow) => void;
  onToggleShowAll: (showAll: boolean) => void;
  onAsOfChange: (iso: string | null) => void;
}

const WINDOW_OPTIONS: ReadonlyArray<{
  value: WorkspaceWindow;
  label: string;
  countKey: keyof WorkspaceWindows;
}> = [
  { value: 'now', label: 'Active now', countKey: 'active_now' },
  { value: 'next_24h', label: 'Next 24h', countKey: 'next_24h' },
  { value: 'next_72h', label: 'Next 72h', countKey: 'next_72h' },
  { value: 'all', label: 'All', countKey: 'all' },
];

function parseReference(value: string | null): Date | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/**
 * Acquisition-window selector + D-61 lens honesty line (D-66).
 *
 * The four windows map directly to the workspace `window` query. The selector
 * never hides rows silently: the hidden advisory/context/unknown counts are
 * always rendered beside the "Show all" control.
 */
export function AcquisitionBar({
  window,
  windows,
  hidden,
  showAll,
  asOf,
  referenceAt,
  timeZone,
  mode = 'LIVE',
  loading,
  failed,
  canCreate,
  onCreateCase,
  onWindowChange,
  onToggleShowAll,
  onAsOfChange,
}: AcquisitionBarProps) {
  const reference = parseReference(referenceAt);
  const hiddenTotal = hidden
    ? hidden.advisory_count + hidden.context_count + hidden.unknown_count
    : null;
  const replay = mode !== 'LIVE';
  const createDisabled = !canCreate || replay;
  const createTitle = replay
    ? 'REPLAY is read-only. Case creation is disabled in this mode.'
    : canCreate
      ? undefined
      : 'No CASE_OPEN permission; the server enforces this.';
  const effectiveZone = timeZone || 'UTC';

  return (
    <section
      aria-label="Acquisition window and impact lens"
      className="space-y-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 shadow-panel"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          role="group"
          aria-label="Acquisition window"
          className="inline-flex flex-wrap overflow-hidden rounded-md border border-slate-300"
        >
          {WINDOW_OPTIONS.map((option) => {
            const active = window === option.value;
            const count = windows ? windows[option.countKey] : null;
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                onClick={() => onWindowChange(option.value)}
                className={cn(
                  'inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600',
                  active
                    ? 'bg-brand-700 text-white'
                    : 'bg-white text-slate-700 hover:bg-slate-50',
                )}
              >
                <span>{option.label}</span>
                <span
                  className={cn(
                    'font-mono text-[10px]',
                    active ? 'text-white/80' : 'text-slate-500',
                  )}
                >
                  {loading ? '…' : failed || count === null ? '?' : `(${count})`}
                </span>
              </button>
            );
          })}
        </div>

        <Button
          type="button"
          size="sm"
          onClick={onCreateCase}
          disabled={createDisabled}
          title={createTitle}
        >
          Create case
        </Button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t border-slate-100 pt-2">
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          <Badge tone={showAll ? 'info' : 'neutral'}>
            {showAll ? 'Showing all tiers' : 'Impactful only'}
          </Badge>
          <span className="text-slate-700" data-testid="hidden-counts">
            Hidden by the lens:{' '}
            {hidden
              ? `${hidden.advisory_count} advisory · ${hidden.context_count} context · ${hidden.unknown_count} unknown`
              : failed
                ? 'UNKNOWN — the lens counts could not be loaded.'
                : 'loading…'}
          </span>
          <button
            type="button"
            aria-pressed={showAll}
            onClick={() => onToggleShowAll(!showAll)}
            disabled={failed}
            className="rounded text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 disabled:text-slate-400"
          >
            {showAll ? 'Show impactful only' : 'Show all'}
          </button>
          <span className="text-slate-500">
            {hiddenTotal !== null && hiddenTotal === 0
              ? 'A quiet board is not an all-clear.'
              : 'This is never an all-clear.'}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[11px] text-slate-600">
          <p className="leading-relaxed" role="status">
            Reference:{' '}
            <span className="font-medium text-slate-800">
              {reference
                ? `${formatUtc(reference)} · ${formatLocal(reference, timeZone)} local`
                : 'UNKNOWN — the workspace time is not available.'}
            </span>
          </p>
          <label className="flex flex-wrap items-center gap-1.5">
            <span>Reference time (optional)</span>
            <input
              type="datetime-local"
              aria-label="Reference time (optional)"
              value={isoToRegionLocalInput(asOf, effectiveZone)}
              onChange={(event) => {
                const value = event.target.value;
                if (!value) {
                  onAsOfChange(null);
                  return;
                }
                onAsOfChange(regionLocalInputToIso(value, effectiveZone));
              }}
              className="min-h-7 rounded-md border border-slate-300 bg-white px-2 text-[11px] text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            />
          </label>
          {asOf ? (
            <button
              type="button"
              onClick={() => onAsOfChange(null)}
              className="rounded text-[11px] font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            >
              Use clock
            </button>
          ) : null}
        </div>
      </div>
    </section>
  );
}
