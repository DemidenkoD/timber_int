import { Badge } from '@/components/ui/Badge';
import { PageHeader } from '@/components/ui/PageHeader';
import { EmptyState, ErrorState, LoadingState } from '@/components/states';
import { formatDateTime } from '@/lib/format';
import { headerStatus } from '@/pages/global/reporting';
import { ScopeBanner } from '@/pages/global/overview/ScopeBanner';
import { RegionActivitySection } from '@/pages/global/overview/RegionActivitySection';
import { StockpileBlock } from '@/pages/global/overview/StockpileBlock';
import { useRegionActivity } from '@/pages/global/overview/useRegionActivity';

function KpiTile({ label, value }: { label: string; value: number | undefined }) {
  return (
    <div className="rounded-md border border-slate-200/90 bg-white px-3 py-2">
      <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
        {label}
      </dt>
      <dd className="mt-0.5 font-mono text-lg font-semibold text-slate-950">
        {value === undefined || !Number.isFinite(value) ? 'UNKNOWN' : value}
      </dd>
    </div>
  );
}

/**
 * Global Overview (T1-37, specs/08 §4.2, D-60/D-89).
 *
 * Read-only: this screen renders `GET /overview/*` only. The portfolio counts
 * and the region activity rows are the current server projection; the global
 * stockpile block is the point-in-time contract v0.3 replacement for the
 * retired order ledger. No stock figure is attributed to a region, derived
 * series are never added together, and UNKNOWN never renders as zero.
 */
export function GlobalOverviewPage() {
  const activity = useRegionActivity();
  const {
    mode,
    overview,
    overviewData,
    directory,
    scope,
    coverage,
    labels,
  } = activity;

  const partialLabel = coverage?.partialLabel ?? '';

  return (
    <div>
      <PageHeader
        eyebrow="Global reporting · read-only"
        title="Global overview"
        help="Portfolio position across the regions in your reporting scope, plus the global stockpile plan. Counts and stock are current server state; actions start in the region workspace, never here."
        status={headerStatus(overview)}
        mode={overviewData?.mode ?? mode}
        actions={
          coverage && !coverage.empty ? (
            <Badge tone={coverage.partial ? 'warning' : 'neutral'}>
              {coverage.partial ? partialLabel : 'Complete scope'}
            </Badge>
          ) : undefined
        }
      />

      {overview.kind === 'loading' ? (
        <LoadingState label="global overview" />
      ) : overview.kind === 'error' ? (
        <ErrorState
          title="Global overview could not be loaded"
          message={overview.failure.message}
          requestId={overview.failure.requestId}
          onRetry={activity.reloadOverview}
        />
      ) : overviewData && scope && coverage && coverage.empty ? (
        <div data-testid="empty-scope" className="space-y-3">
          <EmptyState
            title="No region in the reporting scope"
            description={scope.coverage_note}
          />
          <p className="rounded-lg border border-dashed border-slate-300 bg-white px-4 py-3 text-xs leading-relaxed text-slate-600">
            The global report is empty, not an all-clear. No portfolio total is
            shown, and no absence of rows is evidence of safe conditions. Ask an
            administrator about your reporting scope.
          </p>
        </div>
      ) : overviewData && scope && coverage ? (
        <div className="space-y-4">
          <ScopeBanner
            scope={scope}
            labels={labels}
            partialLabel={partialLabel}
            pending={directory.pending}
          />

          <p className="text-xs text-slate-600">
            Report generated {formatDateTime(overviewData.generated_at)} ·{' '}
            {overviewData.mode} namespace · a read-only server projection, not a
            live provider feed.
          </p>

          <section aria-labelledby="portfolio-snapshot-heading">
            <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
              <h2
                id="portfolio-snapshot-heading"
                className="text-sm font-semibold text-slate-900"
              >
                Portfolio snapshot
              </h2>
              <p className="text-[11px] text-slate-600">
                Current server counts across the included regions — not filtered
                by a period selector.
              </p>
            </div>
            <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-5">
              <KpiTile label="Included regions" value={overviewData.kpis.regions_included} />
              <KpiTile label="Open cases" value={overviewData.kpis.open_cases} />
              <KpiTile label="Awaiting approval" value={overviewData.kpis.awaiting_approval} />
              <KpiTile label="Closed cases" value={overviewData.kpis.closed_cases} />
              <KpiTile label="Successful cases" value={overviewData.kpis.successful_cases} />
              <KpiTile label="Failed cases" value={overviewData.kpis.failed_cases} />
              <KpiTile label="Impactful alerts" value={overviewData.kpis.impactful_alerts} />
              <KpiTile label="Advisory alerts" value={overviewData.kpis.advisory_alerts} />
              <KpiTile label="Context events" value={overviewData.kpis.context_events} />
              <KpiTile
                label="Species with stock gap"
                value={overviewData.kpis.stock_species_with_gap}
              />
            </dl>
            <p className="mt-1.5 text-[11px] leading-relaxed text-slate-600">
              Advisory and context alerts are shown separately from impactful
              alerts. A zero here is a server count, never an all-clear for
              hazard. `Species with stock gap` is a count of species, never a
              quantity; the global stockpile block below carries the m³ figures.
            </p>
          </section>

          <StockpileBlock
            stock={overviewData.stock}
            generatedAt={formatDateTime(overviewData.generated_at)}
          />

          <RegionActivitySection report={activity} />

          <p className="rounded-md border border-slate-200/90 bg-white px-3 py-2 text-[11px] leading-relaxed text-slate-600">
            Read-only surface: no create, edit, transition or approval control
            exists on the global tab. Region links open the workspace that owns
            those actions; stock edits live on the global Stockpile screen and
            are role-gated by the server.
          </p>
        </div>
      ) : null}
    </div>
  );
}
