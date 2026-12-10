import { Button } from '@/components/ui/Button';
import { RefreshIcon } from '@/components/ui/icons';
import type { RegionAlertsResponse, RegionWarningsResponse } from '@/lib/api';
import type { Loadable } from '@/lib/loadable';

interface AlertsToolbarProps {
  alerts: Loadable<RegionAlertsResponse>;
  warnings: Loadable<RegionWarningsResponse>;
  filteredAlertsCount: number;
  filteredWarningsCount: number;
  isFilteringLeads: boolean;
  anyLoading: boolean;
  onRefresh: () => void;
}

/**
 * Jump links and the single feed refresh control. Kept out of the page so the
 * route component only owns data loading and filter state.
 */
export function AlertsToolbar({
  alerts,
  warnings,
  filteredAlertsCount,
  filteredWarningsCount,
  isFilteringLeads,
  anyLoading,
  onRefresh,
}: AlertsToolbarProps) {
  return (
    <nav
      aria-label="Alert sections"
      className="mb-3 flex flex-wrap items-center justify-between gap-2 text-xs"
    >
      <div className="flex flex-wrap items-center gap-2">
        <a
          href="#internal-alerts"
          className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-1.5 font-medium text-slate-700 shadow-sm transition-colors hover:border-slate-300 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
        >
          <span>Jump to internal alerts</span>
          {alerts.kind === 'loaded' ? (
            <span className="font-mono text-[11px] text-slate-500">
              ({filteredAlertsCount}
              {isFilteringLeads ? `/${alerts.data.items.length}` : ''})
            </span>
          ) : null}
        </a>
        <a
          href="#official-warnings"
          className="inline-flex items-center gap-1.5 rounded-md border border-amber-300 bg-amber-50/70 px-3 py-1.5 font-medium text-amber-950 shadow-sm transition-colors hover:bg-amber-100/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
        >
          <span>Jump to official warnings</span>
          {warnings.kind === 'loaded' ? (
            <span className="font-mono text-[11px] text-amber-800">
              ({filteredWarningsCount}
              {isFilteringLeads ? `/${warnings.data.warnings.length}` : ''})
            </span>
          ) : null}
        </a>
      </div>
      <Button
        type="button"
        size="sm"
        variant="secondary"
        leadingIcon={<RefreshIcon />}
        isLoading={anyLoading}
        onClick={onRefresh}
      >
        Refresh feeds
      </Button>
    </nav>
  );
}
