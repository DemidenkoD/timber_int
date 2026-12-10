import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { formatDateTime } from '@/lib/format';
import type { Mode, OverviewContractorDetailResponse } from '@/lib/apiGlobal';
import { withQuery } from '@/components/layout/globalNav';
import {
  acquiredVolumeText,
  approvalTone,
  historyCountText,
  successRateDisplay,
} from '@/pages/global/contractors/model';
import { formatVolume } from '@/pages/global/overview/model';
import { outcomeTone } from '@/pages/global/cases/model';

interface ContractorDetailProps {
  detail: OverviewContractorDetailResponse;
  mode: Mode;
  onClose: () => void;
}

/**
 * Contractor detail (specs/08 §4.6). Summary, per-region history and recent
 * closed cases are all derived from awarded, closed cases and restricted to the
 * included regions. No figure is an eligibility or ranking input.
 */
export function ContractorDetail({ detail, mode, onClose }: ContractorDetailProps) {
  const contractor = detail.contractor;
  const rate = successRateDisplay(contractor);

  return (
    <div data-testid="contractor-detail" className="space-y-4">
      <section
        aria-label="Contractor summary"
        className="rounded-lg border border-slate-200/90 bg-white p-4 shadow-panel"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-lg font-semibold tracking-tight text-slate-950">
                {contractor.name}
              </h2>
              <Badge tone={approvalTone(contractor.approval_status)}>
                {contractor.approval_status}
              </Badge>
              <Badge tone="warning">Fictional data</Badge>
            </div>
            <p className="mt-1 text-xs text-slate-600">
              Coverage:{' '}
              {contractor.coverage_regions.length === 0
                ? 'No coverage region'
                : contractor.coverage_regions.map((region) => region.code).join(', ')}
            </p>
          </div>
          <Button size="sm" variant="secondary" onClick={onClose}>
            Back to contractors
          </Button>
        </div>

        <dl className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
          <div className="rounded-md border border-slate-200/90 bg-slate-50/60 px-3 py-2">
            <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
              Closed awarded cases
            </dt>
            <dd className="mt-0.5 font-mono text-lg font-semibold text-slate-950">
              {contractor.closed_cases}
            </dd>
            <dd className="text-[10px] text-slate-500">the denominator</dd>
          </div>
          <div className="rounded-md border border-slate-200/90 bg-slate-50/60 px-3 py-2">
            <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
              Success rate
            </dt>
            <dd className="mt-0.5 font-mono text-lg font-semibold text-slate-950">
              {rate.known ? rate.text : 'UNKNOWN'}
            </dd>
            <dd className="text-[10px] text-slate-500">
              {contractor.closed_cases === 0
                ? 'no closed awarded case'
                : `${contractor.successful_cases} successful / ${contractor.closed_cases} closed`}
            </dd>
          </div>
          <div className="rounded-md border border-slate-200/90 bg-slate-50/60 px-3 py-2">
            <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
              Acquired volume
            </dt>
            <dd className="mt-0.5 font-mono text-lg font-semibold text-slate-950">
              {acquiredVolumeText(contractor)}
            </dd>
            <dd className="text-[10px] text-slate-500">
              {historyCountText(contractor)}
            </dd>
          </div>
          <div className="rounded-md border border-slate-200/90 bg-slate-50/60 px-3 py-2">
            <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
              Last acquisition
            </dt>
            <dd className="mt-0.5 text-sm font-semibold text-slate-950">
              {contractor.last_acquisition_at
                ? formatDateTime(contractor.last_acquisition_at)
                : 'UNKNOWN'}
            </dd>
            <dd className="text-[10px] text-slate-500">
              {contractor.failed_cases} failed · {contractor.successful_cases} successful
            </dd>
          </div>
        </dl>

        <p className="mt-3 rounded-md border border-amber-200 bg-amber-50/60 px-3 py-2 text-xs leading-relaxed text-amber-950">
          Performance is context only. It never changes approval status,
          eligibility, shortlist rank, priority or a compliance decision. A
          contractor with no closed awarded case is UNKNOWN, never 0.
        </p>
      </section>

      <section
        aria-label="Per-region history"
        className="rounded-lg border border-slate-200/90 bg-white shadow-panel"
      >
        <div className="border-b border-slate-200/80 bg-slate-50/70 px-4 py-2.5">
          <h3 className="text-sm font-semibold text-slate-900">Per-region history</h3>
          <p className="mt-0.5 text-xs text-slate-600">
            Only closed, awarded cases in the included regions. Each row carries
            its own closed-case denominator.
          </p>
        </div>
        {detail.regions.length === 0 ? (
          <p className="px-4 py-4 text-xs text-slate-600">
            No per-region history was returned. This is UNKNOWN, not a zero
            record.
          </p>
        ) : (
          <div className="table-scroll" tabIndex={0} role="region" aria-label="Per-region history table, scrollable">
            <table aria-label="Contractor per-region history" className="w-full border-collapse text-sm">
              <caption className="sr-only">
                Awarded, closed cases per included region. Each row's closed-case
                count is the denominator for its own figures; a region with no
                closed case is UNKNOWN, not zero.
              </caption>
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-xs text-slate-700">
                  <th scope="col" className="px-3 py-2 text-left font-semibold">Region</th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold">Closed cases</th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold">Successful</th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold">Acquired m³</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold">Last acquisition</th>
                </tr>
              </thead>
              <tbody>
                {detail.regions.map((region) => (
                  <tr key={region.region_id} className="border-b border-slate-100">
                    <th scope="row" className="px-3 py-2 text-left font-medium">
                      {region.region_code}
                    </th>
                    <td className="px-3 py-2 text-right font-mono">{region.closed_cases}</td>
                    <td className="px-3 py-2 text-right font-mono">{region.successful_cases}</td>
                    <td className="px-3 py-2 text-right font-mono">
                      {region.closed_cases === 0 || region.acquired_volume_m3_total === null
                        ? 'UNKNOWN'
                        : formatVolume(region.acquired_volume_m3_total)}
                    </td>
                    <td className="px-3 py-2 text-xs text-slate-600">
                      {region.last_acquisition_at
                        ? formatDateTime(region.last_acquisition_at)
                        : 'UNKNOWN'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section
        aria-label="Recent closed cases"
        className="rounded-lg border border-slate-200/90 bg-white shadow-panel"
      >
        <div className="border-b border-slate-200/80 bg-slate-50/70 px-4 py-2.5">
          <h3 className="text-sm font-semibold text-slate-900">Recent closed cases</h3>
          <p className="mt-0.5 text-xs text-slate-600">
            {detail.count} case{detail.count === 1 ? '' : 's'} on this page of the
            report. Every row opens the region case page that owns the record.
          </p>
        </div>
        {detail.recent_cases.length === 0 ? (
          <p className="px-4 py-4 text-xs text-slate-600">
            No closed awarded case is recorded for this contractor. The history is
            UNKNOWN, not zero performance.
          </p>
        ) : (
          <ul className="divide-y divide-slate-100">
            {detail.recent_cases.map((row) => (
              <li
                key={row.case_id}
                className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-2"
              >
                <div className="min-w-0">
                  <Link
                    to={withQuery(
                      `/r/${row.region_code}/cases/${row.case_id}`,
                      mode === 'REPLAY' ? { mode: 'REPLAY' } : {},
                    )}
                    aria-label={`Open case ${row.reference} in ${row.region_code}`}
                    title={row.case_key}
                    className="font-semibold text-slate-900 underline decoration-slate-300 underline-offset-2 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1"
                  >
                    {row.reference}
                  </Link>
                  <span className="ml-1.5 text-xs text-slate-600">{row.title}</span>
                </div>
                <div className="flex items-center gap-2 text-xs text-slate-600">
                  <span className="rounded bg-slate-200/70 px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-700">
                    {row.region_code}
                  </span>
                  <Badge tone={outcomeTone(row.outcome)}>{row.outcome}</Badge>
                  <span>{row.closed_at ? formatDateTime(row.closed_at) : 'UNKNOWN'}</span>
                  <span className="font-mono">{formatVolume(row.acquired_volume_m3)}</span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
