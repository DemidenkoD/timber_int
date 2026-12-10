import { Badge } from '@/components/ui/Badge';
import { cn } from '@/lib/cn';
import {
  SEVERITY_ORDER,
  SEVERITY_TIER_META,
  type SeverityClass,
} from '@/lib/severity';
import type { HiddenCountsState } from '@/alerts/alertsModel';

interface AlertsFilterBarProps {
  showAllTiers: boolean;
  onToggleShowAll: () => void;
  hiddenCounts: HiddenCountsState;
  hiddenTotal: number | null;
  severityFilter: SeverityClass | 'ALL';
  onSeverityFilterChange: (next: SeverityClass | 'ALL') => void;
  severityCounts: Record<SeverityClass, number>;
  totalLoadedLeads: number;
  searchQuery: string;
  onSearchQueryChange: (value: string) => void;
  isFilteringLeads: boolean;
  onClearFilters: () => void;
}

/**
 * The IMPACTFUL lens and the severity/search triage bar. Filter state stays in
 * the route component. The hidden counts are feed-derived and never presented
 * as an all-clear.
 */
export function AlertsFilterBar({
  showAllTiers,
  onToggleShowAll,
  hiddenCounts,
  hiddenTotal,
  severityFilter,
  onSeverityFilterChange,
  severityCounts,
  totalLoadedLeads,
  searchQuery,
  onSearchQueryChange,
  isFilteringLeads,
  onClearFilters,
}: AlertsFilterBarProps) {
  return (
    <>
      <section
        aria-label="Impact lens"
        className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200/90 bg-white px-3.5 py-2 text-xs shadow-panel"
      >
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={showAllTiers ? 'info' : 'neutral'}>
            {showAllTiers ? 'Showing all tiers' : 'Impactful only'}
          </Badge>
          <span className="text-slate-700" data-testid="alerts-hidden-counts">
            {hiddenCounts.kind === 'loading' ? (
              <>Hidden by the lens: … loading (no count is claimed).</>
            ) : hiddenCounts.kind === 'unavailable' ? (
              <>
                Hidden by the lens: UNKNOWN — a feed did not load. This is not an
                all-clear.
              </>
            ) : (
              <>
                Hidden by the lens over loaded rows: {hiddenCounts.advisory}{' '}
                advisory · {hiddenCounts.context} context ·{' '}
                {hiddenCounts.unknown} unknown. The workspace server hidden
                counts remain authoritative for the region.
              </>
            )}
          </span>
          <span className="text-slate-500">
            {hiddenCounts.kind === 'ready' && hiddenTotal === 0
              ? 'A quiet list is not an all-clear.'
              : 'This is never an all-clear.'}
          </span>
        </div>
        <button
          type="button"
          aria-pressed={showAllTiers}
          onClick={onToggleShowAll}
          className="rounded text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
        >
          {showAllTiers ? 'Show impactful only' : 'Show all'}
        </button>
      </section>

      <section
        aria-label="Severity triage and search"
        className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200/90 bg-white px-3.5 py-2.5 shadow-panel"
      >
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by severity tier">
          <span className="mr-1 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Lead severity
          </span>
          <button
            type="button"
            aria-pressed={severityFilter === 'ALL'}
            onClick={() => onSeverityFilterChange('ALL')}
            className={cn(
              'inline-flex min-h-7 items-center gap-1 rounded-full border px-2.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600',
              severityFilter === 'ALL'
                ? 'border-ink bg-ink text-white'
                : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100',
            )}
          >
            <span>All tiers</span>
            <span className="font-mono text-[10px] opacity-80">
              ({totalLoadedLeads})
            </span>
          </button>
          {SEVERITY_ORDER.map((tier) => {
            const meta = SEVERITY_TIER_META[tier];
            const active = severityFilter === tier;
            return (
              <button
                key={tier}
                type="button"
                aria-pressed={active}
                onClick={() => onSeverityFilterChange(active ? 'ALL' : tier)}
                className={cn(
                  'inline-flex min-h-7 items-center gap-1 rounded-full border px-2.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600',
                  active
                    ? 'border-brand-700 bg-brand-700 text-white'
                    : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50',
                )}
              >
                <span>{meta.label}</span>
                <span className="font-mono text-[10px] opacity-80">
                  ({severityCounts[tier]})
                </span>
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label
            htmlFor="alerts-search"
            className="text-[11px] font-semibold uppercase tracking-wide text-slate-500"
          >
            Search
          </label>
          <input
            id="alerts-search"
            type="search"
            value={searchQuery}
            onChange={(event) => onSearchQueryChange(event.target.value)}
            placeholder="Headline, type, point, source…"
            className="min-h-8 w-56 rounded-md border border-slate-300 bg-white px-2.5 text-xs text-slate-900 placeholder:text-slate-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          />
          {isFilteringLeads ? (
            <button
              type="button"
              onClick={onClearFilters}
              className="rounded text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            >
              Clear
            </button>
          ) : null}
        </div>
      </section>
    </>
  );
}
