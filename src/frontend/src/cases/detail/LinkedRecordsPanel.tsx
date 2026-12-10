import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Panel } from '@/components/ui/Panel';
import type { CaseDetailResponse } from '@/lib/api';
import { shortId } from '@/cases/format';

function linkedIds(ids: string[], label: string) {
  if (ids.length === 0) {
    return (
      <p className="text-xs text-slate-500">
        No linked {label} returned by the API.
      </p>
    );
  }
  return (
    <ul className="space-y-0.5 font-mono text-[11px] text-slate-700">
      {ids.map((id) => (
        <li key={id} title={id}>
          {shortId(id)}
        </li>
      ))}
    </ul>
  );
}

/**
 * Linked alerts and contractor ids exactly as returned by the API. Empty lists
 * are explicit, never an all-clear; nothing here rewrites shortlist eligibility.
 */
export function LinkedRecordsPanel({
  detail,
  regionCode,
  contractorNameById,
}: {
  detail: CaseDetailResponse;
  regionCode: string;
  contractorNameById: Map<string, string>;
}) {
  return (
    <Panel
      id="case-links"
      title="Linked records"
      description="Identifiers and alert summaries returned by the API. Empty lists are explicit, never an all-clear."
    >
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-1">
        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Trigger &amp; context alerts
          </h3>
          <div className="mt-1.5">
            {detail.linked_alerts && detail.linked_alerts.length > 0 ? (
              <ul className="space-y-2 text-xs">
                {detail.linked_alerts.map((linked) => (
                  <li
                    key={linked.id}
                    className="rounded border border-slate-200 bg-slate-50/70 px-2.5 py-2"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <span className="font-medium text-slate-900">
                        {linked.headline}
                      </span>
                      <Badge tone="neutral">{linked.relationship}</Badge>
                    </div>
                    <p className="mt-0.5 text-[11px] text-slate-600">
                      {linked.alert_type} · {linked.provider}
                      {linked.source_record_id
                        ? ` · ${linked.source_record_id}`
                        : ''}
                    </p>
                    <div className="mt-1">
                      <Link
                        to={`/r/${regionCode}/alerts?alert=${encodeURIComponent(
                          linked.id,
                        )}`}
                        className="text-[11px] font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                      >
                        View in alerts
                      </Link>
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              linkedIds(detail.trigger_alert_ids, 'trigger alerts')
            )}
          </div>
        </div>
        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Contractors
          </h3>
          <div className="mt-1">
            {detail.contractor_ids.length === 0 ? (
              linkedIds(detail.contractor_ids, 'contractors')
            ) : (
              <ul className="space-y-1 text-xs">
                {detail.contractor_ids.map((id) => {
                  const name = contractorNameById.get(id);
                  return (
                    <li key={id} className="flex items-center justify-between gap-2">
                      <span className="text-slate-800" title={id}>
                        {name ? (
                          <span className="font-medium">{name}</span>
                        ) : (
                          <span className="font-mono text-[11px] text-slate-700">
                            {shortId(id)}
                          </span>
                        )}
                      </span>
                      <Link
                        to={`/r/${regionCode}/contractors`}
                        className="text-[11px] font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900"
                      >
                        Directory
                      </Link>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>
      </div>
      <div className="mt-4 space-y-2 border-t border-slate-200 pt-3">
        <p className="text-[11px] leading-relaxed text-slate-500">
          Linked alerts do not rewrite deterministic shortlist
          eligibility. Shortlist evaluation is displayed in its own
          panel above. The case point or its UNKNOWN fallback never
          invents a coordinate.
        </p>
        <Badge tone="neutral" className="border-dashed">
          Unknowns stay UNKNOWN
        </Badge>
      </div>
    </Panel>
  );
}
