import { useEffect, useState, type FormEvent } from 'react';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import {
  clearCaseSeverityOverride,
  setCaseSeverityOverride,
  type CaseDetailResponse,
  type SeverityOverrideLevel,
  type User,
} from '@/lib/api';
import { FeedbackNotice, type Feedback } from './FeedbackNotice';
import {
  CASE_HELPER_CLASS,
  CASE_INPUT_CLASS,
  CASE_LABEL_CLASS,
  formatUtcInstant,
  shortId,
} from './format';
import { mutationFailure } from './mutations';
import { hasSpecialistOrManager, TERMINAL_STATUSES } from './workflow';

const LEVELS: SeverityOverrideLevel[] = ['LOW', 'MEDIUM', 'HIGH', 'EXTREME'];

interface SeverityOverridePanelProps {
  detail: CaseDetailResponse;
  user: User | null;
  refreshing: boolean;
  onRefresh: () => void;
}

export function SeverityOverridePanel({
  detail,
  user,
  refreshing,
  onRefresh,
}: SeverityOverridePanelProps) {
  const [level, setLevel] = useState<SeverityOverrideLevel>(
    detail.human_severity_override ?? 'MEDIUM',
  );
  const [reason, setReason] = useState('');
  const [clearReason, setClearReason] = useState('');
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);

  useEffect(() => {
    if (detail.human_severity_override) {
      setLevel(detail.human_severity_override);
    }
  }, [detail.human_severity_override]);

  const terminal = TERMINAL_STATUSES.has(detail.status);
  const allowed = hasSpecialistOrManager(user) && !terminal;
  const reasonTooShort = reason.trim().length < 10;
  const overrideActive =
    detail.human_severity_override !== null ||
    detail.severity_override_by !== null;
  const setDisabled = pending || refreshing || !allowed || reasonTooShort;

  async function submitSet(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (setDisabled) return;
    setPending(true);
    setFeedback(null);
    try {
      const updated = await setCaseSeverityOverride(
        detail.region_id,
        detail.id,
        {
          human_severity_override: level,
          severity_override_reason: reason.trim(),
          version: detail.version,
        },
        detail.mode,
      );
      setFeedback({
        tone: 'success',
        message: `Override recorded at version ${updated.version}. The provider label was snapshotted by the server; priority score and components are unchanged.`,
      });
      setReason('');
      onRefresh();
    } catch (error) {
      const failure = mutationFailure(
        error,
        detail.version,
        'severity override',
      );
      setFeedback(failure.feedback);
      if (failure.stale) onRefresh();
    } finally {
      setPending(false);
    }
  }

  async function clearOverride() {
    if (pending || refreshing || !allowed || !overrideActive) return;
    setPending(true);
    setFeedback(null);
    try {
      const updated = await clearCaseSeverityOverride(detail.region_id, detail.id, {
        mode: detail.mode,
        version: detail.version,
        ...(clearReason.trim() ? { reason: clearReason.trim() } : {}),
      });
      setFeedback({
        tone: 'success',
        message: `Override cleared at version ${updated.version}. The provider's stored severity is restored for display; priority is unchanged.`,
      });
      setClearReason('');
      onRefresh();
    } catch (error) {
      const failure = mutationFailure(
        error,
        detail.version,
        'severity override clear',
      );
      setFeedback(failure.feedback);
      if (failure.stale) onRefresh();
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-4">
      <FeedbackNotice feedback={feedback} />

      <div className="rounded-md border border-slate-200 bg-slate-50/80 px-3 py-2 text-xs leading-relaxed text-slate-700">
        <div className="flex items-center gap-1.5">
          <h3 className="font-semibold text-slate-900">Current display state</h3>
          <HelpTip label="Current display state">
            The override is display, triage and notification only. It never
            changes the priority score, its components or the linked weather
            alert provenance.
          </HelpTip>
        </div>
        {overrideActive ? (
          <p className="mt-1">
            Override{' '}
            <span className="font-mono">
              {detail.human_severity_override ?? '—'}
            </span>{' '}
            · provider label{' '}
            <span className="font-mono">
              {detail.human_severity_override_raw ?? 'UNKNOWN'}
            </span>{' '}
            · reason {detail.severity_override_reason ?? '—'} · by{' '}
            <span className="font-mono">{shortId(detail.severity_override_by)}</span>{' '}
            · {formatUtcInstant(detail.severity_override_at)}
          </p>
        ) : (
          <p className="mt-1">No override is active.</p>
        )}
      </div>

      {terminal ? (
        <p className="rounded-md border border-slate-300 bg-slate-50 px-3 py-2 text-xs text-slate-700">
          The case is {detail.status}; a terminal case rejects a severity
          override with 409 (server rule).
        </p>
      ) : !hasSpecialistOrManager(user) ? (
        <p className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-950">
          Only a SPECIALIST or MANAGER may record an override. ADMIN alone is
          denied by the server; this control is disabled as a convenience only.
        </p>
      ) : null}

      <form className="space-y-3" onSubmit={submitSet} aria-label="Set severity override">
        <label className={CASE_LABEL_CLASS}>
          Normalised severity level
          <select
            className={CASE_INPUT_CLASS}
            value={level}
            disabled={pending || refreshing || !allowed}
            onChange={(event) =>
              setLevel(event.target.value as SeverityOverrideLevel)
            }
          >
            {LEVELS.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>

        <div>
          <label className={CASE_LABEL_CLASS} htmlFor="override-reason">
            Override reason (required, at least 10 characters)
          </label>
          <textarea
            id="override-reason"
            className={CASE_INPUT_CLASS}
            rows={2}
            maxLength={500}
            value={reason}
            disabled={pending || refreshing || !allowed}
            onChange={(event) => setReason(event.target.value)}
          />
          <p className={CASE_HELPER_CLASS}>
            {reason.trim().length}/10 minimum non-blank characters. The reason is
            audited; the provider label is never accepted from the browser.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="submit"
            size="sm"
            disabled={setDisabled}
            isLoading={pending}
          >
            {overrideActive ? 'Replace override' : 'Record override'}
          </Button>
          <span className="font-mono text-[11px] text-slate-500">
            version {detail.version}
          </span>
        </div>
      </form>

      <div className="border-t border-slate-200 pt-3">
        <label className={CASE_LABEL_CLASS} htmlFor="clear-override-reason">
          Clear reason (optional audit note)
        </label>
        <input
          id="clear-override-reason"
          className={CASE_INPUT_CLASS}
          value={clearReason}
          maxLength={500}
          disabled={pending || refreshing || !allowed || !overrideActive}
          onChange={(event) => setClearReason(event.target.value)}
        />
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <Button
            type="button"
            size="sm"
            variant="secondary"
            disabled={pending || refreshing || !allowed || !overrideActive}
            onClick={clearOverride}
          >
            Clear override
          </Button>
          {!overrideActive ? (
            <span className="text-[11px] text-slate-500">
              No override to clear.
            </span>
          ) : (
            <span className="font-mono text-[11px] text-slate-500">
              version {detail.version}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
