/**
 * Shared presentation for the admin read surfaces (T1-17b).
 *
 * The status rules are deliberate: `UNKNOWN` is a neutral dashed badge, never
 * green, and never labelled `OK`; only the backend can report `OK`.
 */

import type { ReactNode } from 'react';
import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { ModeBadge } from '@/components/ui/ModeBadges';
import type {
  CoverageState,
  Mode,
  ProviderFreshness,
  ProviderStatus,
} from '@/lib/api';
import { cn } from '@/lib/cn';
import {
  ADMIN_INPUT_CLASS,
  ADMIN_LABEL_CLASS,
  formatUtcInstant,
} from './format';

/** An ISO instant rendered in explicit UTC; missing values stay `—`. */
export function UtcTime({ value }: { value: string | null | undefined }) {
  const label = formatUtcInstant(value);
  if (label === '—') {
    return <span className="text-slate-500">—</span>;
  }
  return (
    <time dateTime={value ?? undefined} title={value ?? undefined} className="whitespace-nowrap">
      {label}
    </time>
  );
}

/** A permission state: no partial data, no stack trace, no invented rows. */
export function ForbiddenState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div
      role="status"
      className="rounded-md border border-dashed border-slate-300 bg-white px-4 py-5"
    >
      <Badge tone="neutral" className="border-dashed">
        <span aria-hidden="true">⛔</span>
        403 · no access
      </Badge>
      <h3 className="mt-2 text-sm font-semibold text-slate-900">{title}</h3>
      <p className="mt-1 max-w-prose text-sm leading-relaxed text-slate-600">
        {description}
      </p>
      <p className="mt-2 text-xs text-slate-500">
        Access is enforced by the API. No data is shown for this request.
      </p>
      {action ? <div className="mt-3">{action}</div> : null}
    </div>
  );
}

/** LIVE/REPLAY selector with a visible namespace badge beside it. */
export function ModeSelect({
  id,
  value,
  onChange,
  label = 'Data namespace',
  badgeMode,
}: {
  id: string;
  value: Mode;
  onChange: (mode: Mode) => void;
  label?: string;
  /**
   * Namespace the surrounding data actually belongs to when filters are
   * submit-on-apply. Defaults to `value` (the control and the badge agree).
   */
  badgeMode?: Mode;
}) {
  const shownMode = badgeMode ?? value;
  return (
    <div className="flex items-end gap-2">
      <label htmlFor={id} className={ADMIN_LABEL_CLASS}>
        {label}
        <select
          id={id}
          className={ADMIN_INPUT_CLASS}
          value={value}
          onChange={(event) =>
            onChange(event.target.value === 'REPLAY' ? 'REPLAY' : 'LIVE')
          }
        >
          <option value="LIVE">LIVE</option>
          <option value="REPLAY">REPLAY</option>
        </select>
      </label>
      <span className="pb-2" title="Namespace of the data currently shown">
        <span className="sr-only">Applied namespace: </span>
        <ModeBadge mode={shownMode} />
      </span>
    </div>
  );
}

/** Replay rows must never be mistaken for production history (C-04, D-35). */
export function NamespaceNote({ mode }: { mode: Mode }) {
  if (mode !== 'REPLAY') return null;
  return (
    <p
      role="status"
      className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-950"
    >
      Replay namespace — not production history.
    </p>
  );
}

const providerStatusTone: Record<ProviderStatus, BadgeTone> = {
  OK: 'success',
  DEGRADED: 'warning',
  FAILED: 'danger',
  UNKNOWN: 'neutral',
};

/** Only the backend may report OK; unknown is never green or called OK. */
export function ProviderStatusBadge({ status }: { status: ProviderStatus }) {
  const unknown = status === 'UNKNOWN';
  return (
    <Badge
      tone={providerStatusTone[status]}
      className={cn(unknown && 'border-dashed text-slate-600')}
      title={
        unknown
          ? 'No verified provider status. Unknown is not an all-clear.'
          : `Provider status: ${status}`
      }
    >
      {status}
    </Badge>
  );
}

const freshnessTone: Record<ProviderFreshness, BadgeTone> = {
  FRESH: 'success',
  STALE: 'warning',
  UNKNOWN: 'neutral',
};

export function ProviderFreshnessBadge({
  freshness,
}: {
  freshness: ProviderFreshness;
}) {
  const unknown = freshness === 'UNKNOWN';
  return (
    <Badge
      tone={freshnessTone[freshness]}
      className={cn(unknown && 'border-dashed text-slate-600')}
      title={
        unknown
          ? 'Freshness is unknown because no successful fetch is recorded.'
          : `Data freshness: ${freshness}`
      }
    >
      {freshness}
    </Badge>
  );
}

/**
 * `OK` means at least one enabled threshold rule resolved for this
 * region/mode/instant; it does not prove that every expected rule is
 * configured. `NONE` means no rule is in force. An unexpected value is shown
 * as UNKNOWN and is never presented as coverage (C-09, BR-08).
 */
export function CoverageBanner({ coverage }: { coverage: CoverageState | string }) {
  const normalized = coverage === 'OK' || coverage === 'NONE' ? coverage : 'UNKNOWN';
  const tone: BadgeTone =
    normalized === 'OK' ? 'success' : normalized === 'NONE' ? 'warning' : 'neutral';
  return (
    <div
      className={cn(
        'rounded-md border px-3 py-2',
        normalized === 'OK'
          ? 'border-emerald-200 bg-emerald-50/60'
          : normalized === 'NONE'
            ? 'border-amber-300 bg-amber-50'
            : 'border-dashed border-slate-300 bg-white',
      )}
    >
      <p className="flex flex-wrap items-center gap-2 text-sm font-semibold text-slate-900">
        <span>RULE COVERAGE: {normalized}</span>
        <Badge tone={tone} className={cn(normalized === 'UNKNOWN' && 'border-dashed')}>
          {normalized}
        </Badge>
      </p>
      <p className="mt-1 text-xs leading-relaxed text-slate-600">
        {normalized === 'OK'
          ? 'At least one enabled threshold rule is in force for this region, mode and instant. Rule alerts can fire, but this does not prove that every expected rule is configured.'
          : normalized === 'NONE'
            ? 'No threshold rule is in force for this region and namespace at this instant. Rule alerts cannot be produced; this is not an all-clear.'
            : 'Coverage could not be interpreted. Treat the effective list as incomplete.'}
      </p>
    </div>
  );
}
