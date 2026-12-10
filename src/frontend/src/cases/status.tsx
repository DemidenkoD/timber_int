import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { statusLabel, statusTone } from '@/shell/statusLabel';
import { formatConfidence, formatScore } from './format';
import type {
  CaseRecord,
  ComplianceDecisionValue,
  ComplianceItemStatusValue,
} from '@/lib/api';

/** Status is always shown as text as well as a colour, never colour-only. */
export function CaseStatusBadge({ status }: { status: string }) {
  return (
    <Badge
      tone={statusTone(status)}
      title={`Case status as returned by the API: ${status}`}
    >
      {statusLabel(status)}
    </Badge>
  );
}

/**
 * The compliance decision is computed by the server (D-49). `PENDING` is not a
 * pass and must never read as an approval.
 */
export function ComplianceDecisionBadge({
  decision,
}: {
  decision: ComplianceDecisionValue | string;
}) {
  if (decision === 'PASSED') {
    return (
      <Badge tone="success" title="Server-computed decision: this review passed the core gate">
        PASSED
      </Badge>
    );
  }
  if (decision === 'PENDING') {
    return (
      <Badge
        tone="warning"
        title="Server-computed decision: PENDING means the core gate is not satisfied and this review cannot approve the case"
      >
        PENDING · will not approve
      </Badge>
    );
  }
  if (decision === 'BLOCKED' || decision === 'REJECTED') {
    return (
      <Badge tone="danger" title={`Server-computed decision: ${decision}`}>
        {decision}
      </Badge>
    );
  }
  return (
    <Badge tone="neutral" className="border-dashed" title="Unrecognised decision value">
      {decision || 'UNKNOWN'}
    </Badge>
  );
}

const ITEM_TONES: Record<string, BadgeTone> = {
  VALID: 'success',
  MISSING: 'danger',
  EXPIRED: 'danger',
  UNKNOWN: 'neutral',
};

export type ChecklistItemKind = 'CORE' | 'ADVISORY' | 'UNKNOWN';

export function ComplianceItemStatusBadge({
  status,
  kind = 'UNKNOWN',
}: {
  status: ComplianceItemStatusValue | string;
  kind?: ChecklistItemKind;
}) {
  const advisoryWarning = kind === 'ADVISORY' && status !== 'VALID';
  const tone = advisoryWarning ? 'warning' : (ITEM_TONES[status] ?? 'neutral');
  return (
    <Badge
      tone={tone}
      className={status === 'UNKNOWN' && !advisoryWarning ? 'border-dashed' : undefined}
      title={`Checklist item status as submitted: ${status}${
        advisoryWarning
          ? ' · advisory warning (never blocks)'
          : kind === 'CORE'
            ? ' · core gate'
            : ''
      }`}
    >
      {status}
    </Badge>
  );
}

/**
 * Priority is deterministic and always explained by the stored components.
 * `priority_components === null` means the case was never scored, and a
 * component `score_state === "UNKNOWN"` means the scalar score is not a real
 * priority; both are rendered UNKNOWN rather than as the lowest priority.
 */
export function PrioritySummary({ item }: { item: CaseRecord }) {
  const components = item.priority_components;
  const unscored = components === null || components.score_state === 'UNKNOWN';
  return (
    <div>
      <p className="text-sm font-semibold text-slate-900">
        {unscored ? 'UNKNOWN' : formatScore(item.priority_score)}
        <span className="ml-1 text-xs font-normal text-slate-500">/ 100</span>
      </p>
      <p className="text-[11px] text-slate-500">
        Confidence {unscored ? 'UNKNOWN' : formatConfidence(item.confidence)}
      </p>
      {components ? (
        <p className="mt-0.5 text-[11px] text-slate-500">
          Score state {components.score_state} · weights v{components.weights_version}
        </p>
      ) : (
        <p
          className="mt-0.5 text-[11px] font-medium text-slate-600"
          title="The API returned no priority components; the explanation is unknown."
        >
          Explanation UNKNOWN — not scored
        </p>
      )}
    </div>
  );
}

