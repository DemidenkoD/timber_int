import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { formatDateTime } from '@/lib/format';
import type { Mode, OverviewContractorRow } from '@/lib/apiGlobal';
import {
  acquiredVolumeText,
  approvalTone,
  contractorDetailHref,
  coverageText,
  historyCountText,
  successRateDisplay,
} from '@/pages/global/contractors/model';

interface ContractorTableProps {
  rows: OverviewContractorRow[];
  mode: Mode;
}

/**
 * Contractor list with derived acquisition history (specs/08 §4.6). The case
 * count is always visible as the denominator. No row offers eligibility,
 * ranking or approval actions: those are separate, server-enforced decisions.
 */
export function ContractorTable({ rows, mode }: ContractorTableProps) {
  return (
    <div
      className="table-scroll focus-visible:outline-none"
      tabIndex={0}
      role="region"
      aria-label="Global contractor table, scrollable"
    >
      <table aria-label="Global contractors" className="w-full border-collapse text-sm">
        <caption className="sr-only">
          Contractors with coverage in at least one included region. Acquisition
          figures derive only from awarded, closed cases and are shown with the
          closed-case denominator. No history is UNKNOWN, never zero. Performance
          is context only and never changes approval status or rank.
        </caption>
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50 text-xs text-slate-700">
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Contractor
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Approval
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Coverage regions
            </th>
            <th scope="col" className="px-2.5 py-2 text-right font-semibold">
              Closed cases
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Success rate
            </th>
            <th scope="col" className="px-2.5 py-2 text-right font-semibold">
              Acquired volume
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Last acquisition
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const rate = successRateDisplay(row);
            return (
              <tr
                key={row.contractor_id}
                data-testid={`contractor-row-${row.contractor_id}`}
                className="border-b border-slate-100 align-top hover:bg-slate-50/70"
              >
                <th scope="row" className="px-2.5 py-2 text-left font-medium">
                  <Link
                    to={contractorDetailHref(row.contractor_id, mode)}
                    aria-label={`Open contractor history for ${row.name}`}
                    className="font-semibold text-slate-900 underline decoration-slate-300 underline-offset-2 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1"
                  >
                    {row.name}
                  </Link>
                </th>
                <td className="whitespace-nowrap px-2.5 py-2 text-xs">
                  <Badge tone={approvalTone(row.approval_status)}>
                    {row.approval_status}
                  </Badge>
                </td>
                <td className="px-2.5 py-2 text-xs text-slate-700" title={coverageText(row)}>
                  {row.coverage_regions.length === 0 ? (
                    <span className="text-slate-500">No coverage region</span>
                  ) : (
                    row.coverage_regions.map((region) => (
                      <span
                        key={region.id}
                        className="mr-1 inline-block rounded bg-slate-200/70 px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-700"
                      >
                        {region.code}
                      </span>
                    ))
                  )}
                </td>
                <td
                  className="whitespace-nowrap px-2.5 py-2 text-right font-mono text-sm"
                  title="Awarded, closed cases. This is the denominator for every derived figure."
                >
                  {row.closed_cases}
                </td>
                <td
                  className="whitespace-nowrap px-2.5 py-2 text-xs"
                  data-testid={`contractor-rate-${row.contractor_id}`}
                >
                  {rate.known ? (
                    <span className="font-mono text-sm">{rate.text}</span>
                  ) : (
                    <span
                      className="rounded border border-dashed border-slate-400 px-1.5 py-0.5 font-semibold text-slate-600"
                      title="No closed awarded case; UNKNOWN is not 0% or 'n/a'."
                    >
                      UNKNOWN
                    </span>
                  )}
                  <span className="block text-[10px] text-slate-500">
                    {historyCountText(row)}
                  </span>
                </td>
                <td
                  className="whitespace-nowrap px-2.5 py-2 text-right font-mono text-sm"
                  data-testid={`contractor-volume-${row.contractor_id}`}
                >
                  {acquiredVolumeText(row)}
                </td>
                <td className="whitespace-nowrap px-2.5 py-2 text-xs text-slate-600">
                  {row.last_acquisition_at ? formatDateTime(row.last_acquisition_at) : 'UNKNOWN'}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
