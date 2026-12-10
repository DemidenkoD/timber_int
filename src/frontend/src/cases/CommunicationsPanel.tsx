import { useEffect, useState, type FormEvent } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import {
  addCaseCommunication,
  type CaseDetailResponse,
  type CommunicationChannel,
  type CommunicationDirection,
  type User,
} from '@/lib/api';
import { EmptyState } from '@/components/states';
import { FeedbackNotice, type Feedback } from './FeedbackNotice';
import {
  CASE_HELPER_CLASS,
  CASE_INPUT_CLASS,
  CASE_LABEL_CLASS,
  dateTimeLocalToIso,
  formatUtcInstant,
  nowDateTimeLocalValue,
  shortId,
} from './format';
import { mutationFailure } from './mutations';
import { hasEvidenceRole } from './workflow';

const CHANNELS: CommunicationChannel[] = ['EMAIL', 'PHONE', 'SMS', 'MEETING', 'OTHER'];
const DIRECTIONS: CommunicationDirection[] = ['OUTBOUND', 'INBOUND'];

export interface ContractorPickerOption {
  id: string;
  name: string;
  status?: string;
}

interface CommunicationsPanelProps {
  detail: CaseDetailResponse;
  user: User | null;
  refreshing: boolean;
  onRefresh: () => void;
  contractorOptions?: ContractorPickerOption[];
  prefillContractorId?: string | null;
  onPrefillConsumed?: () => void;
}

export function CommunicationsPanel({
  detail,
  user,
  refreshing,
  onRefresh,
  contractorOptions = [],
  prefillContractorId = null,
  onPrefillConsumed,
}: CommunicationsPanelProps) {
  const [channel, setChannel] = useState<CommunicationChannel>('EMAIL');
  const [direction, setDirection] = useState<CommunicationDirection>('OUTBOUND');
  const [occurredAt, setOccurredAt] = useState(nowDateTimeLocalValue());
  const [summary, setSummary] = useState('');
  const [body, setBody] = useState('');
  const [contractorId, setContractorId] = useState('');
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);

  useEffect(() => {
    if (!prefillContractorId) return;
    setContractorId(prefillContractorId);
    onPrefillConsumed?.();
  }, [prefillContractorId, onPrefillConsumed]);

  const occurredIso = dateTimeLocalToIso(occurredAt);
  const allowed = hasEvidenceRole(user);
  const disabled =
    pending ||
    refreshing ||
    !allowed ||
    !occurredIso ||
    summary.trim().length === 0;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (disabled || !occurredIso) return;
    setPending(true);
    setFeedback(null);
    try {
      const created = await addCaseCommunication(detail.id, {
        channel,
        direction,
        occurred_at: occurredIso,
        summary: summary.trim(),
        version: detail.version,
        ...(body.trim() ? { body: body.trim() } : {}),
        ...(contractorId.trim() ? { contractor_id: contractorId.trim() } : {}),
      });
      setFeedback({
        tone: 'success',
        message: `Communication ${created.id} recorded. The server bumped the case version; the detail is being re-read. No message was sent.`,
      });
      setSummary('');
      setBody('');
      setContractorId('');
      setOccurredAt(nowDateTimeLocalValue());
      onRefresh();
    } catch (error) {
      const failure = mutationFailure(
        error,
        detail.version,
        'communication log entry',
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

      <p className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-700">
        This is a manual record of a communication that already happened. No
        outbound email, SMS, call or meeting invitation is ever sent from this
        screen, in LIVE or REPLAY.
      </p>

      {detail.communications.length === 0 ? (
        <EmptyState
          title="No communications recorded"
          description="The contact log returned by the API is empty. This is not evidence that no contact happened, and it is not a compliance all-clear. The server guard still requires a logged contractor communication before CONTRACTOR_CONTACTED."
        />
      ) : (
        <ol className="space-y-3" aria-label="Communication history, newest first">
          {detail.communications.map((item) => (
            <li
              key={item.id}
              className="rounded-md border border-slate-200 bg-white px-3 py-2"
            >
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={item.direction === 'INBOUND' ? 'info' : 'neutral'}>
                  {item.direction}
                </Badge>
                <Badge tone="neutral">{item.channel}</Badge>
                <span className="text-[11px] text-slate-500">
                  Occurred {formatUtcInstant(item.occurred_at)}
                </span>
              </div>
              <p className="mt-1.5 text-sm font-medium text-slate-900">
                {item.summary}
              </p>
              {item.body ? (
                <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-slate-700">
                  {item.body}
                </p>
              ) : (
                <p className="mt-1 text-[11px] text-slate-500">No body recorded.</p>
              )}
              <p className="mt-1.5 text-[11px] text-slate-500">
                Contractor:{' '}
                <span className="font-mono" title={item.contractor_id ?? undefined}>
                  {item.contractor_id ? shortId(item.contractor_id) : 'none linked'}
                </span>{' '}
                · logged by{' '}
                <span className="font-mono">{shortId(item.created_by)}</span> at{' '}
                {formatUtcInstant(item.created_at)}
              </p>
            </li>
          ))}
        </ol>
      )}

      <form className="space-y-3 border-t border-slate-200 pt-4" onSubmit={submit} aria-label="Log communication">
        <div className="grid gap-3 sm:grid-cols-3">
          <label className={CASE_LABEL_CLASS}>
            Channel
            <select
              className={CASE_INPUT_CLASS}
              value={channel}
              disabled={pending || refreshing || !allowed}
              onChange={(event) =>
                setChannel(event.target.value as CommunicationChannel)
              }
            >
              {CHANNELS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <label className={CASE_LABEL_CLASS}>
            Direction
            <select
              className={CASE_INPUT_CLASS}
              value={direction}
              disabled={pending || refreshing || !allowed}
              onChange={(event) =>
                setDirection(event.target.value as CommunicationDirection)
              }
            >
              {DIRECTIONS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <label className={CASE_LABEL_CLASS}>
            Occurred at (local)
            <input
              type="datetime-local"
              className={CASE_INPUT_CLASS}
              value={occurredAt}
              disabled={pending || refreshing || !allowed}
              onChange={(event) => setOccurredAt(event.target.value)}
            />
          </label>
        </div>

        <label className={CASE_LABEL_CLASS}>
          Summary (required)
          <input
            className={CASE_INPUT_CLASS}
            value={summary}
            maxLength={512}
            disabled={pending || refreshing || !allowed}
            onChange={(event) => setSummary(event.target.value)}
          />
        </label>

        <label className={CASE_LABEL_CLASS}>
          Body (optional)
          <textarea
            className={CASE_INPUT_CLASS}
            rows={3}
            maxLength={4000}
            value={body}
            disabled={pending || refreshing || !allowed}
            onChange={(event) => setBody(event.target.value)}
          />
        </label>

        <div className="space-y-1.5">
          {contractorOptions.length > 0 ? (
            <label className={CASE_LABEL_CLASS}>
              Select from shortlist / regional contractors (optional)
              <select
                aria-label="Pick contractor for communication"
                className={CASE_INPUT_CLASS}
                value={
                  contractorOptions.some((option) => option.id === contractorId)
                    ? contractorId
                    : ''
                }
                disabled={pending || refreshing || !allowed}
                onChange={(event) => {
                  if (event.target.value) setContractorId(event.target.value);
                }}
              >
                <option value="">Choose contractor to fill UUID…</option>
                {contractorOptions.map((option) => (
                  <option key={option.id} value={option.id}>
                    {option.name}
                    {option.status ? ` (${option.status})` : ''}
                  </option>
                ))}
              </select>
            </label>
          ) : null}

          <label className={CASE_LABEL_CLASS}>
            Contractor user/entity UUID (optional)
            <input
              className={CASE_INPUT_CLASS}
              value={contractorId}
              disabled={pending || refreshing || !allowed}
              autoComplete="off"
              onChange={(event) => setContractorId(event.target.value)}
            />
            <span className={CASE_HELPER_CLASS}>
              An INBOUND communication linked to a contractor is the claim the
              server uses for AVAILABILITY_REPORTED. This log never verifies
              availability.
            </span>
          </label>
        </div>

        {!allowed ? (
          <p className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-950">
            Only an ADMIN, SPECIALIST or MANAGER may log evidence; the server also
            enforces region scope.
          </p>
        ) : null}

        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" size="sm" disabled={disabled} isLoading={pending}>
            Log communication
          </Button>
          <span className="font-mono text-[11px] text-slate-500">
            version {detail.version}
          </span>
          {!occurredIso ? (
            <span className="text-[11px] font-medium text-amber-800">
              Enter a valid occurrence time with a local date and time.
            </span>
          ) : null}
        </div>
      </form>
    </div>
  );
}
