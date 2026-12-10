import type {
  Mode,
  OrderPeriod,
  OverviewRegionRow,
  OverviewRegionsResponse,
} from '@/lib/apiGlobal';
import { EmptyState, ErrorState, LoadingState, PartialState } from '@/components/states';
import { HelpTip } from '@/components/ui/HelpTip';
import type { Loadable } from '@/pages/global/reporting';
import type {
  RegionSort,
  RegionSortKey,
  ScopeRegionLabel,
} from '@/pages/global/overview/model';
import { RegionActivityTable } from '@/pages/global/overview/RegionActivityTable';

export interface RegionActivitySectionReport {
  rows: Loadable<OverviewRegionsResponse>;
  labels: ScopeRegionLabel[];
  visibleRows: OverviewRegionRow[];
  sortedRows: OverviewRegionRow[];
  sort: RegionSort;
  onSort: (key: RegionSortKey) => void;
  mode: Mode;
  /** @deprecated Legacy selector on the separate Global → Regions screen. */
  period?: OrderPeriod;
  reloadRows: () => void;
  outOfScopeRowCount: number;
  missingRegionIds: string[];
}

interface RegionActivitySectionProps {
  report: RegionActivitySectionReport;
  /** @deprecated Legacy `period_start`; the v0.3 overview omits it. */
  periodStart?: string;
  headingId?: string;
  title?: string;
  description?: string;
}

const DEFAULT_DESCRIPTION =
  'A region row opens its workspace. Every count opens the matching filtered region list; nothing on this screen mutates data.';

/**
 * The region activity block shared by the Global Overview and the Global
 * Regions destination (specs/08 §4.2, D-60). Both screens render the same
 * `GET /overview/regions` rows at the same reference instant; only the
 * surrounding chrome differs, so the honesty rules live here once:
 *
 * - a row outside the envelope scope is withheld and counted;
 * - an included region with no row is named, never silently dropped;
 * - an empty result is explicitly incomplete, never an all-clear;
 * - `UNKNOWN` stays `UNKNOWN` and no mutation control is offered.
 */
export function RegionActivitySection({
  report,
  periodStart,
  headingId = 'region-activity-heading',
  title = 'Region activity',
  description = DEFAULT_DESCRIPTION,
}: RegionActivitySectionProps) {
  const { rows, labels, visibleRows, sortedRows, sort, onSort, mode, period } = report;

  return (
    <section aria-labelledby={headingId}>
      <div className="mb-2 flex flex-wrap items-center gap-1.5">
        <h2 id={headingId} className="text-sm font-semibold text-slate-900">
          {title}
        </h2>
        <HelpTip label={title}>{description}</HelpTip>
      </div>

      {rows.kind === 'loading' ? (
        <LoadingState label="region activity" />
      ) : rows.kind === 'error' ? (
        <ErrorState
          title="Region activity could not be loaded"
          message={rows.failure.message}
          requestId={rows.failure.requestId}
          onRetry={report.reloadRows}
        />
      ) : rows.kind === 'loaded' ? (
        <div className="space-y-3">
          {report.outOfScopeRowCount > 0 ? (
            <PartialState
              title="Rows outside the reporting scope were withheld"
              description={`${report.outOfScopeRowCount} returned region row(s) are not in the envelope's included regions and are not shown. The server scope is authoritative.`}
            />
          ) : null}
          {report.missingRegionIds.length > 0 ? (
            <PartialState
              title="Region rows incomplete"
              description={`${report.missingRegionIds.length} included region(s) have no row in this response. The table is not an empty board; the response is incomplete.`}
              missing={report.missingRegionIds.map(
                (id) => labels.find((label) => label.id === id)?.code ?? 'UNKNOWN',
              )}
            />
          ) : null}
          {visibleRows.length > 0 ? (
            <RegionActivityTable
              rows={sortedRows}
              sort={sort}
              onSort={onSort}
              mode={mode}
              period={period}
              periodStart={periodStart}
            />
          ) : (
            <EmptyState
              title="No region row was returned"
              description="The report scope names regions but this response returned no row for any of them. This is incomplete, not an all-clear."
            />
          )}
        </div>
      ) : null}
    </section>
  );
}
