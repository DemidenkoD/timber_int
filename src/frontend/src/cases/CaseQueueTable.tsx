import { Link } from 'react-router-dom';
import { HelpTip } from '@/components/ui/HelpTip';
import type { CaseRecord, Mode } from '@/lib/api';
import { formatNumber, formatUtcInstant, shortId } from './format';
import { PrioritySummary, CaseStatusBadge } from './status';

interface CaseQueueTableProps {
  items: CaseRecord[];
  regionCode: string;
  mode: Mode;
}

export function CaseQueueTable({ items, regionCode, mode }: CaseQueueTableProps) {
  return (
    <div
      className="table-scroll"
      role="region"
      aria-label="Case queue table"
      tabIndex={0}
    >
      <table className="w-full min-w-[880px] border-collapse text-left text-sm">
        <caption className="sr-only">
          Cases returned by the API for {regionCode} in the {mode} namespace.
          Each row links to the case detail.
        </caption>
        <thead>
          <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
            <th scope="col" className="px-2 py-2 font-semibold">Case</th>
            <th scope="col" className="px-2 py-2 font-semibold">Status</th>
            <th scope="col" className="px-2 py-2 font-semibold">
              <span className="inline-flex items-center gap-1">
                Priority
                <HelpTip label="Priority">
                  Deterministic priority-v2 score, 0–100. Each present factor —
                  severity, urgency, stock gap, freshness — is normalised to 0–1
                  and weighted; score = 100 × Σ(weight × normalised) ÷ Σ(all
                  weights). A missing factor adds nothing and lowers confidence =
                  Σ(present weights) ÷ Σ(all weights), so the state can be
                  COMPUTED, PARTIAL or UNKNOWN. Stock gap = to_acquire ÷ desired,
                  clamped 0–1, from the global stockpile. The server computes it;
                  the browser never re-derives.
                </HelpTip>
              </span>
            </th>
            <th scope="col" className="px-2 py-2 font-semibold">Owner</th>
            <th scope="col" className="px-2 py-2 font-semibold">Outcome</th>
            <th scope="col" className="px-2 py-2 font-semibold">Version</th>
            <th scope="col" className="px-2 py-2 font-semibold">
              <span className="sr-only">Open</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => {
            const label = item.reference;
            return (
              <tr
                key={item.id}
                className="border-b border-slate-100 transition-colors last:border-0 hover:bg-slate-50/80"
              >
                <td className="px-2 py-2 align-top">
                  <Link
                    to={`/r/${regionCode}/cases/${item.id}?mode=${mode}`}
                    className="font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-2"
                    title={item.id}
                  >
                    {label}
                  </Link>
                  <p
                    className="mt-0.5 font-mono text-[11px] text-slate-500"
                    title={item.case_key}
                  >
                    {shortId(item.id)}
                  </p>
                </td>
                <td className="px-2 py-2 align-top">
                  <CaseStatusBadge status={item.status} />
                </td>
                <td className="px-2 py-2 align-top">
                  <PrioritySummary item={item} />
                </td>
                <td className="px-2 py-2 align-top text-xs text-slate-700">
                  {item.owner_id ? (
                    <span className="font-mono" title={item.owner_id}>
                      {shortId(item.owner_id)}
                    </span>
                  ) : (
                    <span className="text-slate-500">Unassigned</span>
                  )}
                </td>
                <td className="px-2 py-2 align-top text-xs text-slate-700">
                  <p title="acquired_volume_m3 as returned by the API">
                    Volume: {formatNumber(item.acquired_volume_m3)} m³
                    {item.acquired_volume_m3 === null ? ' (not recorded)' : ''}
                  </p>
                  <p title="effort_hours as returned by the API">
                    Effort: {formatNumber(item.effort_hours, 2)} h
                    {item.effort_hours === null ? ' (not recorded)' : ''}
                  </p>
                  <p className="text-[11px] text-slate-500">
                    Closed: {formatUtcInstant(item.closed_at)}
                  </p>
                </td>
                <td className="px-2 py-2 align-top font-mono text-xs text-slate-700">
                  v{item.version}
                </td>
                <td className="px-2 py-2 align-top text-right">
                  <Link
                    to={`/r/${regionCode}/cases/${item.id}?mode=${mode}`}
                    aria-label={`Open case ${label}`}
                    className="text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-2"
                  >
                    Open
                  </Link>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
