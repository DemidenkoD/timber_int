import { useState, type FormEvent } from 'react';
import { Button } from '@/components/ui/Button';
import {
  adjustCaseMetric,
  type CaseDetailResponse,
  type CaseMetricField,
  type User,
} from '@/lib/api';
import { FeedbackNotice, type Feedback } from './FeedbackNotice';
import {
  CASE_HELPER_CLASS,
  CASE_INPUT_CLASS,
  CASE_LABEL_CLASS,
  formatNumber,
  optionalNumber,
} from './format';
import { mutationFailure } from './mutations';
import { hasManager } from './workflow';

interface MetricAdjustmentPanelProps {
  detail: CaseDetailResponse;
  user: User | null;
  refreshing: boolean;
  onRefresh: () => void;
}

export function MetricAdjustmentPanel({
  detail,
  user,
  refreshing,
  onRefresh,
}: MetricAdjustmentPanelProps) {
  const [field, setField] = useState<CaseMetricField>('acquired_volume_m3');
  const [value, setValue] = useState('');
  const [reason, setReason] = useState('');
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);

  const closed = detail.status === 'CLOSED';
  const manager = hasManager(user);
  const volumeMissing = detail.acquired_volume_m3 === null;
  const numericValue = optionalNumber(value);
  const reasonTooShort = reason.trim().length < 10;
  const disabled =
    pending ||
    refreshing ||
    !closed ||
    !manager ||
    numericValue === undefined ||
    numericValue < 0 ||
    reasonTooShort ||
    (field === 'acquired_volume_m3' && volumeMissing);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (disabled || numericValue === undefined) return;
    setPending(true);
    setFeedback(null);
    try {
      const updated = await adjustCaseMetric(
        detail.region_id,
        detail.id,
        {
          field,
          value: numericValue,
          reason: reason.trim(),
          version: detail.version,
        },
        detail.mode,
      );
      setFeedback({
        tone: 'success',
        message: `Metric ${field} adjusted at version ${updated.version}. The correction and reason are audited; the close values stay otherwise immutable.`,
      });
      setValue('');
      setReason('');
      onRefresh();
    } catch (error) {
      const failure = mutationFailure(error, detail.version, 'metric adjustment');
      setFeedback(failure.feedback);
      if (failure.stale) onRefresh();
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-4">
      <FeedbackNotice feedback={feedback} />

      <dl className="grid grid-cols-2 gap-3 text-xs">
        <div>
          <dt className="font-semibold uppercase tracking-wide text-slate-500">
            Acquired volume
          </dt>
          <dd className="mt-0.5 text-slate-800">
            {volumeMissing
              ? 'Not recorded (loss close — never stored as 0)'
              : `${formatNumber(detail.acquired_volume_m3)} m³`}
          </dd>
        </div>
        <div>
          <dt className="font-semibold uppercase tracking-wide text-slate-500">
            Effort
          </dt>
          <dd className="mt-0.5 text-slate-800">
            {detail.effort_hours === null
              ? 'Not recorded'
              : `${formatNumber(detail.effort_hours, 2)} h`}
          </dd>
        </div>
      </dl>

      {!closed ? (
        <p className="rounded-md border border-slate-300 bg-slate-50 px-3 py-2 text-xs text-slate-700">
          Only a CLOSED case's evaluation metrics can be adjusted. This case is{' '}
          {detail.status}; the server would reject the request with 409.
        </p>
      ) : !manager ? (
        <p className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-950">
          Only a MANAGER may adjust evaluation metrics. The server enforces this;
          the disabled form is a convenience only.
        </p>
      ) : (
        <p className="text-[11px] leading-relaxed text-slate-500">
          Close metrics are written once on the close transition. A correction is
          an audited <span className="font-mono">case.metric_adjusted</span> event,
          never a silent overwrite.
        </p>
      )}

      <form className="space-y-3" onSubmit={submit} aria-label="Adjust case metric">
        <label className={CASE_LABEL_CLASS}>
          Metric
          <select
            className={CASE_INPUT_CLASS}
            value={field}
            disabled={pending || refreshing || !closed || !manager}
            onChange={(event) =>
              setField(event.target.value as CaseMetricField)
            }
          >
            <option value="acquired_volume_m3" disabled={volumeMissing}>
              acquired_volume_m3{volumeMissing ? ' (not recorded)' : ''}
            </option>
            <option value="effort_hours">effort_hours</option>
          </select>
        </label>

        <label className={CASE_LABEL_CLASS}>
          Corrected value
          <input
            type="number"
            inputMode="decimal"
            min={0}
            step={field === 'acquired_volume_m3' ? '0.001' : '0.01'}
            className={CASE_INPUT_CLASS}
            value={value}
            disabled={pending || refreshing || !closed || !manager}
            onChange={(event) => setValue(event.target.value)}
          />
        </label>

        <div>
          <label className={CASE_LABEL_CLASS} htmlFor="metric-reason">
            Adjustment reason (required, at least 10 characters)
          </label>
          <textarea
            id="metric-reason"
            className={CASE_INPUT_CLASS}
            rows={2}
            maxLength={500}
            value={reason}
            disabled={pending || refreshing || !closed || !manager}
            onChange={(event) => setReason(event.target.value)}
          />
          <p className={CASE_HELPER_CLASS}>
            The reason is required by the API and copied into the audit row.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" size="sm" disabled={disabled} isLoading={pending}>
            Apply adjustment
          </Button>
          <span className="font-mono text-[11px] text-slate-500">
            version {detail.version}
          </span>
        </div>
      </form>
    </div>
  );
}
