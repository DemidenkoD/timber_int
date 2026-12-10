import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { formatDateTime } from '@/lib/format';
import { statusLabel } from '@/shell/statusLabel';
import type { Mode, OverviewCaseRow } from '@/lib/apiGlobal';
import { withQuery } from '@/components/layout/globalNav';
import {
  formatPriority,
  outcomeTone,
  recordTimestampKey,
  shortId,
  speciesSummary,
} from '@/pages/global/cases/model';

interface CaseTableProps {
  rows: OverviewCaseRow[];
  mode: Mode;
}

/**
 * Read-only global case rows (specs/08 §4.5). Every row deep-links to the
 * region case page that owns transitions, approvals and awards; no mutation
 * control exists here. `awarded_contractor: null` renders UNKNOWN, never "not
 * required". Confidence is not part of the reporting row, so it is shown as
 * UNKNOWN rather than inferred.
 */
export function CaseTable({ rows, mode }: CaseTableProps) {
  return (
    <div
      className="table-scroll focus-visible:outline-none"
      tabIndex={0}
      role="region"
      aria-label="Global case table, scrollable"
    >
      <table aria-label="Global cases" className="w-full border-collapse text-sm">
        <caption className="sr-only">
          Cases grouped by the server-derived outcome. The assigned contractor is
          UNKNOWN when the case has none. This report row does not carry
          confidence, an updated time or species names, so those columns are not
          shown. Timestamps are created and closed only. Rows link to the region
          case page.
        </caption>
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50 text-xs text-slate-700">
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Case
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Region
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Species line ids
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Priority
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Status
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Outcome
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Assigned contractor
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Owner id
            </th>
            <th
              scope="col"
              className="px-2.5 py-2 text-left font-semibold"
              title="The report row supplies created_at and closed_at only; no updated_at is available."
            >
              Created / closed
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const species = speciesSummary(row);
            const stampKey = recordTimestampKey(row);
            return (
              <tr
                key={row.case_id}
                data-testid={`case-row-${row.case_id}`}
                className="border-b border-slate-100 align-top hover:bg-slate-50/70"
              >
                <th scope="row" className="max-w-[22rem] px-2.5 py-2 text-left font-medium">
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
                  <span className="mt-0.5 block truncate text-xs font-normal text-slate-600" title={row.title}>
                    {row.title}
                  </span>
                </th>
                <td className="whitespace-nowrap px-2.5 py-2">
                  <span className="rounded bg-slate-200/70 px-1.5 py-0.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-slate-700">
                    {row.region_code}
                  </span>
                </td>
                <td
                  className="max-w-[16rem] px-2.5 py-2 text-xs text-slate-700"
                  data-testid={`case-species-${row.case_id}`}
                  title={species.title}
                >
                  {species.count === 0 ? (
                    <span className="text-slate-500">{species.text}</span>
                  ) : (
                    species.text
                  )}
                </td>
                <td className="whitespace-nowrap px-2.5 py-2">
                  <span className="font-mono text-sm font-semibold text-slate-900">
                    {formatPriority(row.priority_score)}
                  </span>
                </td>
                <td className="whitespace-nowrap px-2.5 py-2 text-xs text-slate-700">
                  {statusLabel(row.status)}
                </td>
                <td className="whitespace-nowrap px-2.5 py-2">
                  <Badge tone={outcomeTone(row.outcome)}>{row.outcome}</Badge>
                </td>
                <td className="px-2.5 py-2 text-xs">
                  {row.awarded_contractor ? (
                    <span className="font-medium text-slate-800">
                      {row.awarded_contractor.name}
                    </span>
                  ) : (
                    <span
                      className="rounded border border-dashed border-slate-400 px-1.5 py-0.5 font-semibold text-slate-600"
                      title="No assigned contractor is recorded. UNKNOWN is not 'not required'."
                    >
                      UNKNOWN
                    </span>
                  )}
                </td>
                <td
                  className="whitespace-nowrap px-2.5 py-2 font-mono text-xs text-slate-700"
                  title={row.owner_id ?? 'No owner is assigned.'}
                >
                  {row.owner_id ? shortId(row.owner_id) : 'UNKNOWN'}
                </td>
                <td
                  className="whitespace-nowrap px-2.5 py-2 text-xs text-slate-600"
                  data-testid={`case-stamp-${row.case_id}`}
                  title={stampKey === 'closed_at' ? 'Closed at' : 'Created at'}
                >
                  {stampKey === 'closed_at' ? 'Closed ' : 'Created '}
                  {formatDateTime(row[stampKey])}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
