import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import type {
  CaseDetailResponse,
  CaseTransitionRequest,
  OpportunityStatus,
  User,
} from '@/lib/api';
import { createCaseTransition } from '@/lib/api';
import { EmptyState } from '@/components/states';
import { FeedbackNotice, type Feedback } from './FeedbackNotice';
import {
  CASE_HELPER_CLASS,
  CASE_INPUT_CLASS,
  CASE_LABEL_CLASS,
  formatNumber,
  optionalNumber,
} from './format';
import { mutationFailure } from './mutations';
import {
  canRunTransition,
  roleExplanation,
  transitionsFor,
  type TransitionSpec,
} from './workflow';

interface TransitionPanelProps {
  detail: CaseDetailResponse;
  user: User | null;
  refreshing: boolean;
  onRefresh: () => void;
}

function roundM3(value: number): number {
  return Math.round(value * 1000) / 1000;
}

/**
 * One matrix transition at a time (ADR-0020 §3.1):
 *
 * - `OPEN -> IN_PROGRESS`: optional owner assignment, contractor-contact guard;
 * - `IN_PROGRESS -> IN_TRANSPORT`: manager, not the owner, reason and the D-98
 *   confirmation reference/date, blocked by C-05 `409 COMPLIANCE_INCOMPLETE`;
 * - `IN_PROGRESS -> FAILED`: specialist/manager, reason, no acquire/effort;
 * - `IN_TRANSPORT -> CLOSED`: manager, reason, acquired volume > 0, effort and
 *   per-line volumes whose sum must equal the case total.
 *
 * The browser never authorises: it renders the server's refusal verbatim.
 */
export function TransitionPanel({
  detail,
  user,
  refreshing,
  onRefresh,
}: TransitionPanelProps) {
  const specs = useMemo(() => transitionsFor(detail.status), [detail.status]);
  const [target, setTarget] = useState<OpportunityStatus | ''>(
    specs[0]?.to ?? '',
  );
  const [reason, setReason] = useState('');
  const [ownerId, setOwnerId] = useState('');
  const [confirmationReference, setConfirmationReference] = useState('');
  const [confirmedAt, setConfirmedAt] = useState('');
  const [volume, setVolume] = useState('');
  const [effort, setEffort] = useState('');
  const [lineVolumes, setLineVolumes] = useState<Record<string, string>>({});
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);

  useEffect(() => {
    setTarget((current) =>
      specs.some((spec) => spec.to === current)
        ? current
        : (specs[0]?.to ?? ''),
    );
  }, [specs]);

  useEffect(() => {
    setLineVolumes(
      Object.fromEntries(
        detail.species_lines.map((line) => [
          line.id,
          line.acquired_volume_m3 === null
            ? ''
            : String(line.acquired_volume_m3),
        ]),
      ),
    );
  }, [detail]);

  const selected: TransitionSpec | undefined = specs.find(
    (spec) => spec.to === target,
  );
  const roleAllowed = selected ? canRunTransition(user, selected) : false;
  const isOwner = user !== null && detail.owner_id === user.id;
  const sodBlocked = Boolean(selected?.forbidOwner && isOwner);
  const anyRoleAllowed = specs.some((spec) => canRunTransition(user, spec));

  const volumeNumber = optionalNumber(volume);
  const effortNumber = optionalNumber(effort);
  const reasonMissing = Boolean(selected?.reasonRequired && !reason.trim());
  const confirmationMissing = Boolean(
    selected?.confirmation &&
      (!confirmationReference.trim() || !confirmedAt),
  );
  const closeVolumeMissing =
    selected?.close === 'REQUIRED_BOTH' &&
    (volumeNumber === undefined || volumeNumber <= 0);
  const effortMissing =
    selected?.close === 'REQUIRED_BOTH' &&
    (effortNumber === undefined || effortNumber < 0);

  const lineValues = detail.species_lines.map((line) =>
    optionalNumber(lineVolumes[line.id] ?? ''),
  );
  const closeHasLines =
    selected?.close === 'REQUIRED_BOTH' && detail.species_lines.length > 0;
  const missingLineVolume = closeHasLines
    ? lineValues.some((value) => value === undefined || value < 0)
    : false;
  const lineSum = missingLineVolume
    ? null
    : lineValues.reduce<number>((sum, value) => sum + (value ?? 0), 0);
  const caseTotal = volumeNumber;
  const lineDelta =
    closeHasLines && lineSum !== null && caseTotal !== undefined
      ? roundM3(lineSum - caseTotal)
      : null;
  const lineMismatch = lineDelta !== null && lineDelta !== 0;

  const hasContractorContact = detail.communications.some(
    (communication) => communication.contractor_id !== null,
  );
  const contactGuardBlocked = Boolean(
    selected?.assignment && !hasContractorContact,
  );
  const latestReview = detail.compliance_reviews[0] ?? null;
  const compliancePassed = latestReview?.decision === 'PASSED';

  const disabled =
    pending ||
    refreshing ||
    !selected ||
    !roleAllowed ||
    sodBlocked ||
    reasonMissing ||
    confirmationMissing ||
    closeVolumeMissing ||
    effortMissing ||
    missingLineVolume ||
    lineMismatch;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected || disabled) return;

    const body: CaseTransitionRequest = {
      to: selected.to,
      version: detail.version,
    };
    if (selected.reasonRequired) body.reason = reason.trim();
    if (selected.assignment && ownerId.trim()) {
      body.owner_id = ownerId.trim();
    }
    if (selected.confirmation) {
      body.confirmation_reference = confirmationReference.trim();
      body.confirmed_at = confirmedAt;
    }
    if (selected.close === 'REQUIRED_BOTH') {
      body.acquired_volume_m3 = volumeNumber;
      body.effort_hours = effortNumber;
      if (detail.species_lines.length > 0) {
        body.species_lines = detail.species_lines.map((line) => ({
          id: line.id,
          acquired_volume_m3: optionalNumber(lineVolumes[line.id] ?? '') ?? 0,
        }));
      }
    }

    setPending(true);
    setFeedback(null);
    try {
      const updated = await createCaseTransition(detail.id, body);
      setFeedback({
        tone: 'success',
        message: `The server accepted ${detail.status} → ${updated.status} at version ${updated.version}. The case and its evidence are being re-read.`,
      });
      setReason('');
      setOwnerId('');
      setConfirmationReference('');
      setConfirmedAt('');
      setVolume('');
      setEffort('');
      onRefresh();
    } catch (error) {
      const failure = mutationFailure(
        error,
        detail.version,
        `transition to ${selected.to}`,
      );
      setFeedback(failure.feedback);
      if (failure.stale) onRefresh();
    } finally {
      setPending(false);
    }
  }

  if (specs.length === 0) {
    return (
      <EmptyState
        title="Terminal case — no transitions"
        description={`${detail.status} is terminal. The server rejects every transition and every award, species-line or evidence action here with 409; the history stays readable.`}
      />
    );
  }

  if (!anyRoleAllowed) {
    return (
      <div className="space-y-3">
        <p className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs leading-relaxed text-amber-950">
          This account holds no operational role for {detail.status}. ADMIN alone
          does not imply SPECIALIST or MANAGER, so no transition control is
          offered. A multi-role account that also holds SPECIALIST or MANAGER may
          act; the server remains the authorization.
        </p>
        <ul className="list-disc space-y-1 pl-5 text-xs text-slate-700">
          {specs.map((spec) => (
            <li key={spec.to}>
              {spec.label} ({detail.status} → {spec.to}) — {roleExplanation(spec)}
            </li>
          ))}
        </ul>
      </div>
    );
  }

  return (
    <form className="space-y-4" onSubmit={submit} aria-label="Case transition">
      <FeedbackNotice feedback={feedback} />

      <div>
        <div className="flex items-center gap-1.5">
          <label className={CASE_LABEL_CLASS} htmlFor="transition-target">
            Allowed transition
          </label>
          <HelpTip label="Case transition">
            The server re-checks the five-state matrix, your role, segregation of
            duties, the version token and the guard evidence. Refusals are shown
            verbatim below.
          </HelpTip>
        </div>
        <select
          id="transition-target"
          className={CASE_INPUT_CLASS}
          value={target}
          disabled={pending || refreshing}
          onChange={(event) =>
            setTarget(event.target.value as OpportunityStatus)
          }
        >
          {specs.map((spec) => (
            <option key={spec.to} value={spec.to}>
              {spec.label} ({spec.to}
              {spec.role === 'MANAGER' ? ' · manager' : ''})
            </option>
          ))}
        </select>
      </div>

      {selected?.guard ? (
        <p className="rounded-md border border-sky-200 bg-sky-50/70 px-3 py-2 text-xs leading-relaxed text-sky-950">
          {selected.guard}
        </p>
      ) : null}

      {!roleAllowed ? (
        <p
          role="status"
          className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs leading-relaxed text-amber-950"
        >
          {selected ? roleExplanation(selected) : null}
        </p>
      ) : null}

      {sodBlocked ? (
        <p
          role="status"
          className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs leading-relaxed text-amber-950"
        >
          Segregation of duties: the case owner cannot confirm their own
          acquisition. The server enforces this; the disabled control is only a
          convenience. A different manager must record the transport
          confirmation.
        </p>
      ) : null}

      {contactGuardBlocked ? (
        <p
          role="status"
          className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs leading-relaxed text-amber-950"
        >
          No contractor communication is logged yet. The server refuses{' '}
          OPEN → IN_PROGRESS until at least one communication with a contractor
          exists; logging one below does not satisfy the guard for this request.
        </p>
      ) : null}

      {selected?.assignment ? (
        <div>
          <label className={CASE_LABEL_CLASS} htmlFor="transition-owner">
            Assign owner (optional user UUID)
          </label>
          <input
            id="transition-owner"
            className={CASE_INPUT_CLASS}
            value={ownerId}
            disabled={pending || refreshing}
            autoComplete="off"
            onChange={(event) => setOwnerId(event.target.value)}
          />
          <p className={CASE_HELPER_CLASS}>
            Leaving this blank assigns the acting user. A manager may name
            another active SPECIALIST/MANAGER with region access; a specialist
            may only assign themselves. The server validates the target.
          </p>
        </div>
      ) : null}

      {selected?.reasonRequired ? (
        <div>
          <label className={CASE_LABEL_CLASS} htmlFor="transition-reason">
            Reason (required)
          </label>
          <textarea
            id="transition-reason"
            className={CASE_INPUT_CLASS}
            value={reason}
            maxLength={500}
            rows={3}
            disabled={pending || refreshing}
            onChange={(event) => setReason(event.target.value)}
          />
          <p className={CASE_HELPER_CLASS}>
            The reason is recorded in the audit row
            {selected.close ? ' and as the closure reason' : ''}.
            {reasonMissing ? (
              <span className="ml-1 font-medium text-amber-800">
                A non-blank reason is required for this transition.
              </span>
            ) : null}
          </p>
        </div>
      ) : null}

      {selected?.confirmation ? (
        <fieldset className="space-y-3 rounded-md border border-slate-200 bg-slate-50/60 px-3 py-3">
          <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-slate-600">
            Transport confirmation (D-98)
          </legend>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className={CASE_LABEL_CLASS}>
              Confirmation reference (required)
              <input
                className={CASE_INPUT_CLASS}
                value={confirmationReference}
                maxLength={200}
                disabled={pending || refreshing}
                autoComplete="off"
                placeholder="Purchase order, contract or lot reference"
                onChange={(event) =>
                  setConfirmationReference(event.target.value)
                }
              />
            </label>
            <label className={CASE_LABEL_CLASS}>
              Confirmed on (required)
              <input
                type="date"
                className={CASE_INPUT_CLASS}
                value={confirmedAt}
                disabled={pending || refreshing}
                onChange={(event) => setConfirmedAt(event.target.value)}
              />
            </label>
          </div>
          <p className={CASE_HELPER_CLASS}>
            Both values are written once by this edge and are read-only
            afterwards. A contractor claim is never promoted to a confirmation.
            The latest checklist v1 review must be PASSED; otherwise the server
            returns{' '}
            <span className="font-mono">409 COMPLIANCE_INCOMPLETE</span> and
            nothing is written.{' '}
            <a
              href="#case-compliance"
              className="font-medium text-brand-800 underline underline-offset-4"
            >
              Review the compliance checklist
            </a>
            .
          </p>
          {confirmationMissing ? (
            <p className="text-[11px] font-medium text-amber-800">
              A confirmation reference and date are required before this
              transition can be sent.
            </p>
          ) : null}
          {!compliancePassed ? (
            <div
              role="status"
              className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-[11px] leading-relaxed text-amber-950"
            >
              <p className="font-semibold">
                Compliance has no PASSED review on file for the latest group.
              </p>
              {latestReview && latestReview.core_missing.length > 0 ? (
                <p className="mt-1">
                  Blocking core items:{' '}
                  <span className="font-mono">
                    {latestReview.core_missing.join(', ')}
                  </span>
                  .
                </p>
              ) : (
                <p className="mt-1">
                  No latest review is recorded. The server will refuse this edge
                  with 409 COMPLIANCE_INCOMPLETE until a PASSED review exists.
                </p>
              )}
            </div>
          ) : null}
        </fieldset>
      ) : null}

      {selected?.close === 'REQUIRED_BOTH' ? (
        <div className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className={CASE_LABEL_CLASS}>
              Acquired volume (m³, required, &gt; 0)
              <input
                type="number"
                inputMode="decimal"
                min={0}
                step="0.001"
                className={CASE_INPUT_CLASS}
                value={volume}
                disabled={pending || refreshing}
                onChange={(event) => setVolume(event.target.value)}
              />
            </label>
            <label className={CASE_LABEL_CLASS}>
              Effort (hours, required)
              <input
                type="number"
                inputMode="decimal"
                min={0}
                step="0.01"
                className={CASE_INPUT_CLASS}
                value={effort}
                disabled={pending || refreshing}
                onChange={(event) => setEffort(event.target.value)}
              />
            </label>
          </div>
          <p className={CASE_HELPER_CLASS}>
            Closing a confirmed acquisition requires an acquired volume greater
            than zero and effort hours. Both are written once here; later
            corrections are audited metric adjustments. CLOSED is terminal.
          </p>

          {detail.species_lines.length > 0 ? (
            <div
              className="table-scroll"
              role="region"
              aria-label="Per-line close volumes table"
              tabIndex={0}
            >
              <table
                className="w-full min-w-[640px] border-collapse text-left text-sm"
                aria-label="Per-line acquired volumes"
              >
                <caption className="sr-only">
                  Per-line acquired volumes for the close. Their sum must equal
                  the case total; the server re-checks and rejects a mismatch.
                </caption>
                <thead>
                  <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                    <th scope="col" className="px-2 py-2 font-semibold">
                      Species
                    </th>
                    <th scope="col" className="px-2 py-2 text-right font-semibold">
                      Acquired m³
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {detail.species_lines.map((line, index) => (
                    <tr
                      key={line.id}
                      className="border-b border-slate-100 last:border-0"
                    >
                      <th
                        scope="row"
                        className="px-2 py-2 text-left font-medium italic"
                      >
                        {line.species.scientific_name}
                      </th>
                      <td className="px-2 py-2 text-right">
                        <label
                          className="sr-only"
                          htmlFor={`close-line-${line.id}`}
                        >
                          Close line {index + 1} acquired volume
                        </label>
                        <input
                          id={`close-line-${line.id}`}
                          type="number"
                          inputMode="decimal"
                          min={0}
                          step="0.001"
                          className={`${CASE_INPUT_CLASS} mt-0 text-right`}
                          value={lineVolumes[line.id] ?? ''}
                          disabled={pending || refreshing}
                          onChange={(event) =>
                            setLineVolumes((current) => ({
                              ...current,
                              [line.id]: event.target.value,
                            }))
                          }
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="rounded-md border border-slate-200 bg-slate-50/60 px-3 py-2 text-xs text-slate-700">
              This case has no species line, so the close records only the
              case-level acquired volume and effort.
            </p>
          )}

          <p
            className={
              lineMismatch
                ? 'rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-950'
                : 'rounded-md border border-slate-200 bg-slate-50/60 px-3 py-2 text-xs leading-relaxed text-slate-700'
            }
            data-testid="close-sum-preview"
          >
            {!closeHasLines ? (
              <>No species line exists; the case total is the only acquired volume.</>
            ) : missingLineVolume ? (
              <>
                <span className="font-semibold">Σ preview:</span> one or more
                lines have no volume yet.
              </>
            ) : (
              <>
                <span className="font-semibold">Σ line volumes</span> ={' '}
                {formatNumber(lineSum ?? 0)} m³ ·{' '}
                <span className="font-semibold">case total</span> ={' '}
                {caseTotal === undefined
                  ? '—'
                  : `${formatNumber(caseTotal)} m³`}
                {lineMismatch ? (
                  <>
                    {' '}· Δ = {formatNumber(lineDelta)} m³. The close is
                    rejected until the line sum equals the case total; the server
                    also re-checks with 422 SPECIES_LINE_TOTAL_MISMATCH.
                  </>
                ) : null}
              </>
            )}
          </p>
          {lineMismatch ? (
            <p
              role="status"
              className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-950"
            >
              The species-line acquired volumes do not sum to the case total.
              No close request has been sent; adjust the values so they agree.
            </p>
          ) : null}
        </div>
      ) : null}

      {selected?.to === 'FAILED' ? (
        <p className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
          FAILED is the terminal failure path. No acquired volume or effort is
          recorded and no later transition exists.
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="submit"
          size="sm"
          disabled={disabled}
          isLoading={pending}
        >
          Apply transition
        </Button>
        <span className="font-mono text-[11px] text-slate-500">
          Sending version {detail.version}
        </span>
        {refreshing ? (
          <span role="status" className="text-[11px] text-slate-500">
            Re-reading the case…
          </span>
        ) : null}
      </div>
    </form>
  );
}
