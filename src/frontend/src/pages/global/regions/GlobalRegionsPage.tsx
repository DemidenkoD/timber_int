import { Badge } from '@/components/ui/Badge';
import { PageHeader } from '@/components/ui/PageHeader';
import { EmptyState, ErrorState, LoadingState } from '@/components/states';
import { headerStatus } from '@/pages/global/reporting';
import {
  ReadOnlyNote,
  ReportGeneratedLine,
} from '@/pages/global/reportingViews';
import { PeriodSelector } from '@/pages/global/overview/PeriodSelector';
import { RegionActivitySection } from '@/pages/global/overview/RegionActivitySection';
import { ScopeBanner } from '@/pages/global/overview/ScopeBanner';
import { useGlobalRegions } from '@/pages/global/regions/useGlobalRegions';

/**
 * Global Regions (T1-48, specs/08 §4.2/§3, D-60).
 *
 * The per-region overview: how successful and how active each region in the
 * reporting scope is, for one period. Reads `GET /overview/regions` directly
 * (no `/overview/overview` waterfall) alongside the `/regions` directory, with
 * the same empty-scope, withheld-row and missing-region honesty rules as the
 * Global Overview.
 */
export function GlobalRegionsPage() {
  const regions = useGlobalRegions();
  const {
    mode,
    period,
    changePeriod,
    data,
    directory,
    scope,
    periodStart,
    periodEnd,
    generatedAt,
    coverage,
    labels,
  } = regions;

  const regionsData = data.kind === 'loaded' ? data.data : null;
  const partialLabel = coverage?.partialLabel ?? '';

  return (
    <div data-testid="global-regions-page">
      <PageHeader
        eyebrow="Global reporting · read-only"
        title="Global regions"
        help="How active and how successful each region in your reporting scope is, for one period: open and closed cases, order m³ target/received/potential, active orders and alerts by impact tier. A region row opens its workspace; nothing here mutates data."
        status={headerStatus(data)}
        mode={regionsData?.mode ?? mode}
        actions={
          coverage && !coverage.empty ? (
            <Badge tone={coverage.partial ? 'warning' : 'neutral'}>
              {coverage.partial ? partialLabel : 'Complete scope'}
            </Badge>
          ) : undefined
        }
      />

      {data.kind === 'loading' ? (
        <LoadingState label="global regions" />
      ) : data.kind === 'error' ? (
        <ErrorState
          title="Global regions could not be loaded"
          message={data.failure.message}
          requestId={data.failure.requestId}
          onRetry={regions.reload}
        />
      ) : regionsData && scope && coverage && coverage.empty ? (
        <div data-testid="empty-scope" className="space-y-3">
          <EmptyState
            title="No region in the reporting scope"
            description={scope.coverage_note}
          />
          <p className="rounded-lg border border-dashed border-slate-300 bg-white px-4 py-3 text-xs leading-relaxed text-slate-600">
            This report is empty, not an all-clear. No region figure is shown,
            and the absence of a row is not evidence that a region has no cases
            or no alerts. Ask an administrator about your reporting scope.
          </p>
        </div>
      ) : regionsData &&
        scope &&
        coverage &&
        periodStart &&
        periodEnd &&
        generatedAt ? (
        <div className="space-y-4">
          <PeriodSelector
            period={period}
            periodStart={periodStart}
            periodEnd={periodEnd}
            onChange={changePeriod}
            scopeNote="applies to the region activity table"
          />

          <ScopeBanner
            scope={scope}
            labels={labels}
            partialLabel={partialLabel}
            pending={directory.pending}
          />

          <ReportGeneratedLine
            generatedAt={generatedAt}
            mode={regionsData.mode}
            label="Global regions report"
          />

          <RegionActivitySection
            report={regions}
            periodStart={periodStart}
            headingId="global-regions-activity-heading"
            title="Region activity"
            description="The same server rows as the global Overview, for this period. Case counts are current; order m³ columns are each region's REGIONAL ledger only and are never added to a GLOBAL row."
          />

          <ReadOnlyNote />
        </div>
      ) : null}
    </div>
  );
}
