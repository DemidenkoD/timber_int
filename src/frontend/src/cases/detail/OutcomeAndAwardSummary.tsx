import { Badge } from '@/components/ui/Badge';
import type { CaseDetailResponse } from '@/lib/api';
import { outcomeTone } from '@/shell/statusLabel';
import { formatConfidence, shortId } from '@/cases/format';

/** Header-level outcome and award. The outcome is rendered, never re-derived. */
export function OutcomeAndAwardSummary({
  detail,
  regionCode,
  regionName,
}: {
  detail: CaseDetailResponse;
  regionCode: string;
  regionName: string;
}) {
  return (
    <dl
      className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4"
      aria-label="Outcome and assigned contractor"
    >
      <div className="rounded-md border border-slate-200/70 bg-slate-50/50 px-3 py-2">
        <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
          Outcome
        </dt>
        <dd className="mt-0.5 text-sm text-slate-800" data-testid="case-outcome-summary">
          <Badge
            tone={outcomeTone(detail.outcome)}
            title="Derived by the server on every read; never re-derived from status"
          >
            {detail.outcome}
          </Badge>
          <span className="mt-1 block text-[11px] text-slate-500">
            Server-derived read-model group (D-91).
          </span>
        </dd>
      </div>
      <div className="rounded-md border border-slate-200/70 bg-slate-50/50 px-3 py-2">
        <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
          Assigned contractor
        </dt>
        <dd className="mt-0.5 text-sm text-slate-800" data-testid="case-award-summary">
          {detail.awarded_contractor ? (
            <>
              <span className="font-medium">{detail.awarded_contractor.name}</span>
              <span
                className="mt-0.5 block font-mono text-[11px] text-slate-500"
                title={detail.awarded_contractor.id}
              >
                {shortId(detail.awarded_contractor.id)}
              </span>
            </>
          ) : (
            <>
              <span className="font-medium">UNKNOWN</span>
              <span className="mt-0.5 block text-[11px] text-slate-500">
                No contractor is recorded as awarded. That is not “no contractor
                needed”.
              </span>
            </>
          )}
        </dd>
      </div>
      <div className="rounded-md border border-slate-200/70 bg-slate-50/50 px-3 py-2">
        <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
          Region
        </dt>
        <dd className="mt-0.5 text-sm text-slate-800">
          {regionName} <span className="font-mono text-[11px]">({regionCode})</span>
        </dd>
      </div>
      <div className="rounded-md border border-slate-200/70 bg-slate-50/50 px-3 py-2">
        <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
          Confidence
        </dt>
        <dd className="mt-0.5 text-sm text-slate-800">
          {detail.priority_components === null ||
          detail.priority_components.score_state === 'UNKNOWN'
            ? 'UNKNOWN'
            : formatConfidence(detail.confidence)}
          <span className="mt-0.5 block text-[11px] text-slate-500">
            From the stored deterministic priority explanation.
          </span>
        </dd>
      </div>
    </dl>
  );
}
