import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { EmptyState, LoadingState, UnknownState } from '@/components/states';
import type { ShortlistResponse } from '@/lib/api';

interface ShortlistPanelProps {
  status: 'idle' | 'loading' | 'loaded' | 'error';
  data: ShortlistResponse | null;
  errorMessage?: string;
  regionCode: string;
  canWrite: boolean;
  onLogOutreach: (contractorId: string) => void;
}

export function ShortlistPanel({
  status,
  data,
  errorMessage,
  regionCode,
  canWrite,
  onLogOutreach,
}: ShortlistPanelProps) {
  const [showExcluded, setShowExcluded] = useState(false);

  if (status === 'loading' || status === 'idle') {
    return <LoadingState label="contractor shortlist" />;
  }

  if (status === 'error' || !data) {
    return (
      <UnknownState
        title="Contractor shortlist unavailable"
        description={
          errorMessage
            ? `The shortlist endpoint did not return a payload (${errorMessage}). Eligibility is UNKNOWN and never inferred.`
            : 'The shortlist endpoint did not return a payload. Eligibility is UNKNOWN and never inferred.'
        }
      />
    );
  }

  const modeQuery = data.mode === 'REPLAY' ? '?mode=REPLAY' : '';

  return (
    <div className="space-y-3 text-xs">
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone={data.eligible_count > 0 ? 'success' : 'neutral'}>
          {data.eligible_count} eligible
        </Badge>
        <Badge tone="neutral">{data.excluded_count} excluded</Badge>
        {data.restricted_material ? (
          <Badge tone="warning">Restricted material gate active</Badge>
        ) : null}
        {data.required_capabilities.map((cap) => (
          <Badge key={cap} tone="info">
            Requires {cap}
          </Badge>
        ))}
      </div>

      {data.notice ? (
        <p className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-950">
          {data.notice}
        </p>
      ) : null}

      {data.eligible.length === 0 ? (
        <EmptyState
          title="No eligible contractors for this case"
          description={`Out of ${data.candidate_count} candidate contractor(s) in ${data.region_code ?? regionCode}, none satisfied all deterministic shortlist gates. Directory presence is coverage, not availability.`}
        />
      ) : (
        <ul className="space-y-2.5" aria-label="Eligible contractors shortlist">
          {data.eligible.map((entry) => (
            <li
              key={entry.contractor_id}
              data-shortlist-contractor={entry.contractor_id}
              className="rounded-md border border-slate-200 bg-white px-3 py-2.5"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <p className="font-semibold text-slate-900">
                    #{entry.rank} · {entry.name}
                  </p>
                  <p className="mt-0.5 text-[11px] text-slate-600">
                    {entry.country} · {entry.coverage_level} coverage ·{' '}
                    {entry.approval_status} · open workload{' '}
                    {entry.workload_open_cases}
                    {entry.fictional ? ' · FICTIONAL' : ''}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {canWrite ? (
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      onClick={() => onLogOutreach(entry.contractor_id)}
                    >
                      Log outreach
                    </Button>
                  ) : null}
                  <Link
                    to={`/r/${regionCode}/contractors${modeQuery}`}
                    className="text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                  >
                    Directory
                  </Link>
                </div>
              </div>

              <div className="mt-2 flex flex-wrap gap-1">
                {entry.matched_capabilities.map((cap) => (
                  <Badge key={cap} tone="success">
                    {cap}
                  </Badge>
                ))}
                {entry.unmatched_capabilities.map((cap) => (
                  <Badge key={cap} tone="neutral" className="border-dashed">
                    No {cap}
                  </Badge>
                ))}
              </div>

              {entry.reasons.length > 0 ? (
                <p className="mt-1.5 text-[11px] text-slate-600">
                  {entry.reasons.join(' · ')}
                </p>
              ) : null}
            </li>
          ))}
        </ul>
      )}

      {data.excluded.length > 0 ? (
        <div className="border-t border-slate-200 pt-2">
          <button
            type="button"
            aria-expanded={showExcluded}
            onClick={() => setShowExcluded((open) => !open)}
            className="rounded text-xs font-medium text-slate-700 underline underline-offset-4 hover:text-slate-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          >
            {showExcluded
              ? `Hide excluded contractors (${data.excluded.length})`
              : `Show excluded contractors (${data.excluded.length})`}
          </button>

          {showExcluded ? (
            <ul
              className="mt-2 space-y-1.5"
              aria-label="Excluded contractors"
            >
              {data.excluded.map((item) => (
                <li
                  key={item.contractor_id}
                  className="rounded border border-slate-200 bg-slate-50/70 px-2.5 py-2 text-[11px]"
                >
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <span className="font-semibold text-slate-800">
                      {item.name} ({item.country})
                    </span>
                    <div className="flex flex-wrap gap-1">
                      {item.reason_codes.map((code) => (
                        <Badge key={code} tone="warning">
                          {code}
                        </Badge>
                      ))}
                    </div>
                  </div>
                  <p className="mt-1 text-slate-600">{item.reason}</p>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
