import { Link, useSearchParams } from 'react-router-dom';
import { FreshnessBadge, ModeBadge } from '@/components/ui/ModeBadges';
import { HelpTip } from '@/components/ui/HelpTip';
import { FeedStatusBadge } from '@/shell/components/FeedStatusBadge';
import type { Mode } from '@/lib/api';
import type { RegionDefinition } from '@/lib/regions';
import {
  buildProviderRows,
  freshnessSummaryText,
  integrationHealthLabel,
  overallDataStatus,
  type ProviderRow,
} from '@/components/layout/freshness';
import { useRegionFreshness } from '@/components/layout/useRegionFreshness';

interface FreshnessStripProps {
  region: RegionDefinition;
  /**
   * Namespace override for tests and embedders. The persistent shell reads the
   * `mode` search parameter used by the cases/stockpile pages, so switching to
   * REPLAY refreshes the strip and is labelled as REPLAY here.
   */
  mode?: Mode;
}

/**
 * One-line integration-health summary for every region page (D-82).
 *
 * The bordered card is gone. What remains is the label, one aggregate badge and
 * a `?` disclosure whose popover holds the per-provider rows, the explanatory
 * summary and the link to `/admin/integrations`. The badge is never a
 * reassuring word alone: a degraded aggregate names the providers that are not
 * actual, and a region-request failure is printed next to the badge, so the
 * honest state is provable without opening the popover (D-79/B1).
 */
export function FreshnessStrip({ region, mode: modeOverride }: FreshnessStripProps) {
  const [searchParams] = useSearchParams();
  const urlMode: Mode = searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
  const mode = modeOverride ?? urlMode;

  const snapshot = useRegionFreshness(region.code, mode);
  const rows = buildProviderRows(
    {
      regionFailure: snapshot.regionFailure,
      points: snapshot.points,
      warnings: snapshot.warnings,
      manifest: snapshot.manifest,
    },
    mode,
  );
  const overall = overallDataStatus(snapshot.regionPhase, rows);
  const badgeLabel = integrationHealthLabel(overall, rows);
  const summary = freshnessSummaryText(
    region.name,
    mode,
    snapshot.regionPhase,
    snapshot.regionFailure,
    rows,
  );

  return (
    <section
      aria-label="Integration health check"
      className="mb-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px]"
    >
      <span className="font-semibold uppercase tracking-[0.12em] text-slate-600">
        Integration health check
      </span>
      <span data-testid="freshness-overall">
        <FreshnessBadge status={overall} label={badgeLabel} />
      </span>
      <ModeBadge mode={mode} />
      <HelpTip label="Integration health check">
        <div className="space-y-2">
          <ul className="space-y-1.5">
            {rows.map((row) => (
              <ProviderCard key={row.key} row={row} />
            ))}
          </ul>
          <p>{summary}</p>
          <p>
            <Link
              to="/admin/integrations"
              className="font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            >
              View integration health
            </Link>
          </p>
        </div>
      </HelpTip>
      {snapshot.regionFailure ? (
        <p
          role="status"
          className="min-w-0 basis-full text-[11px] leading-snug text-red-900"
        >
          {snapshot.regionPhase === 'error'
            ? 'Region scope request FAILED — '
            : 'Region scope unavailable — '}
          {snapshot.regionFailure}
        </p>
      ) : null}
      <p className="sr-only" aria-live="polite">
        Integration health for {region.name}: {badgeLabel}, {mode} namespace.
      </p>
    </section>
  );
}

function ProviderCard({ row }: { row: ProviderRow }) {
  return (
    <li className="rounded-md border border-slate-200/80 bg-slate-50/80 px-2.5 py-1.5">
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <span className="text-xs font-semibold text-slate-800">{row.name}</span>
        <FeedStatusBadge state={row.state} />
      </div>
      <p className="mt-0.5 text-[11px] leading-snug text-slate-500">{row.detail}</p>
    </li>
  );
}
