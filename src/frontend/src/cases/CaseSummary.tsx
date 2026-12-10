import type { ReactNode } from 'react';
import { Badge } from '@/components/ui/Badge';
import { HelpTip } from '@/components/ui/HelpTip';
import { statusLabel } from '@/shell/statusLabel';
import type { CaseDetailResponse } from '@/lib/api';
import {
  formatConfidence,
  formatNumber,
  formatUtcInstant,
  shortId,
} from './format';
import { CaseStatusBadge, PrioritySummary } from './status';

function Field({
  label,
  children,
  title,
}: {
  label: string;
  children: ReactNode;
  title?: string;
}) {
  return (
    <div className="rounded-md border border-slate-200/70 bg-slate-50/50 px-3 py-2">
      <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
        {label}
      </dt>
      <dd className="mt-0.5 text-sm text-slate-800" title={title}>
        {children}
      </dd>
    </div>
  );
}

/** Header-level identity of the case: id, status, priority, mode and version. */
export function CaseSummary({ detail }: { detail: CaseDetailResponse }) {
  const overrideActive =
    detail.human_severity_override !== null ||
    detail.severity_override_by !== null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <CaseStatusBadge status={detail.status} />
        <Badge tone="neutral" title="Mode stored on the case row">
          {detail.mode}
        </Badge>
        <Badge tone="neutral" title="Optimistic-concurrency token for every case write">
          version {detail.version}
        </Badge>
        <Badge
          tone="info"
          title="Confidence returned by the deterministic priority scorer"
        >
          confidence{' '}
          {detail.priority_components === null ||
          detail.priority_components.score_state === 'UNKNOWN'
            ? 'UNKNOWN'
            : formatConfidence(detail.confidence)}
        </Badge>
      </div>

      <dl className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Case reference" title="D-81 short display reference from the API">
          <span className="font-mono">{detail.reference}</span>
        </Field>
        <Field label="Case key (internal)" title={detail.case_key}>
          <span className="font-mono text-[11px] text-slate-600">
            {detail.case_key ?? 'UNKNOWN'}
          </span>
        </Field>
        <Field label="Case id" title={detail.id}>
          <span className="font-mono text-xs">{shortId(detail.id)}</span>
        </Field>
        <Field label="Status" title={detail.status}>
          {statusLabel(detail.status)}
        </Field>
        <Field label="Priority score" title="Deterministic priority score, 0–100">
          <PrioritySummary item={detail} />
        </Field>
        <Field label="Owner" title={detail.owner_id ?? 'owner_id is null'}>
          {detail.owner_id ? (
            <span className="font-mono text-xs">{shortId(detail.owner_id)}</span>
          ) : (
            <span className="text-slate-600">Unassigned (owner_id null)</span>
          )}
        </Field>
        <Field label="Region id" title={detail.region_id}>
          <span className="font-mono text-xs">{shortId(detail.region_id)}</span>
        </Field>
        <Field label="Namespace">{detail.mode}</Field>
        <Field label="Version" title="Every write must present this token">
          <span className="font-mono">{detail.version}</span>
        </Field>
        <Field
          label="Case point"
          title="D-95 representative monitoring point; null means the location is UNKNOWN"
        >
          {detail.point ? (
            <span>
              {detail.point.name}{' '}
              <span className="font-mono text-[11px] text-slate-600">
                ({detail.point.lat.toFixed(3)}, {detail.point.lon.toFixed(3)})
              </span>
            </span>
          ) : (
            <span className="font-semibold">UNKNOWN — no point</span>
          )}
        </Field>
        <Field
          label="Outcome"
          title="Derived by the server; never a writable status"
        >
          {detail.outcome}
        </Field>
        <Field
          label="Confirmation ref."
          title="D-98 confirmation reference, written once on IN_PROGRESS → IN_TRANSPORT"
        >
          {detail.confirmation_reference ?? (
            <span className="text-slate-600">Not recorded</span>
          )}
        </Field>
        <Field label="Confirmed on" title="D-98 confirmation date">
          {detail.confirmed_at ?? (
            <span className="text-slate-600">Not recorded</span>
          )}
        </Field>
        <Field label="Acquired volume" title="acquired_volume_m3">
          {detail.acquired_volume_m3 === null
            ? 'Not recorded'
            : `${formatNumber(detail.acquired_volume_m3)} m³`}
        </Field>
        <Field label="Effort" title="effort_hours">
          {detail.effort_hours === null
            ? 'Not recorded'
            : `${formatNumber(detail.effort_hours, 2)} h`}
        </Field>
        <Field label="Closed at">{formatUtcInstant(detail.closed_at)}</Field>
        <Field label="Closure reason">
          {detail.closure_reason ?? <span className="text-slate-500">—</span>}
        </Field>
        <Field label="Created" title="Not part of the Case response schema">
          {detail.created_at
            ? formatUtcInstant(detail.created_at)
            : 'UNKNOWN — not returned'}
        </Field>
        <Field label="Updated" title="Not part of the Case response schema">
          {detail.updated_at
            ? formatUtcInstant(detail.updated_at)
            : 'UNKNOWN — not returned'}
        </Field>
      </dl>

      <div className="rounded-md border border-slate-200 bg-slate-50/80 px-3 py-2 text-xs leading-relaxed text-slate-700">
        <div className="flex items-center gap-1.5">
          <h3 className="font-semibold text-slate-900">
            Human severity override
          </h3>
          <HelpTip label="Severity override record">
            Priority is unchanged by the override feature; the stored provider
            label remains source provenance.
          </HelpTip>
        </div>
        {overrideActive ? (
          <>
            <p className="mt-1">
              Level:{' '}
              <span className="font-mono">{detail.human_severity_override ?? '—'}</span>{' '}
              · provider label snapshotted at override:{' '}
              <span className="font-mono">
                {detail.human_severity_override_raw ?? 'UNKNOWN'}
              </span>
            </p>
            <p>
              Reason: {detail.severity_override_reason ?? '—'} · by{' '}
              <span className="font-mono">{shortId(detail.severity_override_by)}</span> ·{' '}
              {formatUtcInstant(detail.severity_override_at)}
            </p>
          </>
        ) : (
          <p className="mt-1">No human severity override is recorded.</p>
        )}
      </div>
    </div>
  );
}
