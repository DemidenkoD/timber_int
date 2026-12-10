import { useEffect, useMemo, useState } from 'react';
import { Button } from '@/components/ui/Button';
import type { CaseDetailResponse } from '@/lib/api';
import { setAwardedContractor } from '@/lib/apiCases';
import type { ContractorPickerOption } from '@/cases/CommunicationsPanel';
import { FeedbackNotice, type Feedback } from '@/cases/FeedbackNotice';
import {
  CASE_HELPER_CLASS,
  CASE_INPUT_CLASS,
  CASE_LABEL_CLASS,
} from '@/cases/format';
import { mutationFailure } from '@/cases/mutations';

/**
 * Audited award field action (D-64). Not a transition: it changes no status,
 * priority, compliance or rank. The returned `Case` is rendered; no local guess
 * is shown. A terminal case is read-only.
 */
export function AwardPanel({
  detail,
  contractors,
  terminal,
  canAward,
  refreshing,
  onRefresh,
}: {
  detail: CaseDetailResponse;
  contractors: ContractorPickerOption[];
  terminal: boolean;
  canAward: boolean;
  refreshing: boolean;
  onRefresh: () => void;
}) {
  const [selected, setSelected] = useState(detail.awarded_contractor?.id ?? '');
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [returned, setReturned] = useState<string | null>(null);

  useEffect(() => {
    setSelected(detail.awarded_contractor?.id ?? '');
  }, [detail]);

  const options = useMemo(() => {
    const map = new Map(contractors.map((item) => [item.id, item]));
    if (detail.awarded_contractor && !map.has(detail.awarded_contractor.id)) {
      map.set(detail.awarded_contractor.id, {
        id: detail.awarded_contractor.id,
        name: detail.awarded_contractor.name,
        status: 'AWARDED',
      });
    }
    return Array.from(map.values());
  }, [contractors, detail.awarded_contractor]);

  async function write(contractorId: string | null) {
    if (terminal || pending) return;
    setPending(true);
    setFeedback(null);
    setReturned(null);
    try {
      const updated = await setAwardedContractor(
        detail.id,
        { contractor_id: contractorId, version: detail.version },
        detail.mode,
      );
      const name = updated.awarded_contractor?.name ?? 'UNKNOWN';
      setReturned(name);
      setFeedback({
        tone: 'success',
        message:
          contractorId === null
            ? `The server cleared the assigned contractor at version ${updated.version}.`
            : `The server recorded ${name} as the assigned contractor at version ${updated.version}.`,
      });
      onRefresh();
    } catch (error) {
      const failure = mutationFailure(error, detail.version, 'award change');
      setFeedback(failure.feedback);
      if (failure.stale) onRefresh();
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-3">
      <FeedbackNotice feedback={feedback} />
      <p className="text-sm text-slate-800">
        Current award:{' '}
        {detail.awarded_contractor ? (
          <span className="font-medium">{detail.awarded_contractor.name}</span>
        ) : (
          <span className="font-semibold">UNKNOWN</span>
        )}
      </p>
      {returned ? (
        <p role="status" className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-950">
          Server returned:{' '}
          <span className="font-semibold" data-testid="award-returned">
            {returned}
          </span>
        </p>
      ) : null}

      {terminal ? (
        <p className="rounded-md border border-dashed border-slate-300 bg-white px-3 py-2 text-xs leading-relaxed text-slate-600">
          Terminal case: the award is immutable. Setting or clearing it returns
          409, so no control is offered. An UNKNOWN here is not “no contractor
          needed”.
        </p>
      ) : (
        <>
          {!canAward ? (
            <p className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs leading-relaxed text-amber-950">
              Only a SPECIALIST or MANAGER with access to the case region may set
              or clear the award. ADMIN alone is refused by the server (403).
            </p>
          ) : null}
          <label className={CASE_LABEL_CLASS} htmlFor="awarded-contractor">
            Assigned contractor
          </label>
          <select
            id="awarded-contractor"
            className={CASE_INPUT_CLASS}
            value={selected}
            disabled={pending || refreshing}
            onChange={(event) => setSelected(event.target.value)}
          >
            <option value="">No contractor selected</option>
            {options.map((option) => (
              <option key={option.id} value={option.id}>
                {option.name} · {option.status}
              </option>
            ))}
          </select>
          <p className={CASE_HELPER_CLASS}>
            The award records what happened; it does not authorise a purchase and
            does not change approval, eligibility or shortlist rank.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              disabled={!canAward || !selected || pending || refreshing}
              isLoading={pending}
              onClick={() => write(selected)}
            >
              Set award
            </Button>
            <Button
              size="sm"
              variant="secondary"
              disabled={
                !canAward || !detail.awarded_contractor || pending || refreshing
              }
              onClick={() => write(null)}
            >
              Clear award
            </Button>
            <span className="font-mono text-[11px] text-slate-500">
              version {detail.version}
            </span>
          </div>
        </>
      )}
    </div>
  );
}
