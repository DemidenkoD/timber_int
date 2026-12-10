import { useEffect, useState, type FormEvent } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import {
  submitCaseCompliance,
  type CaseComplianceReview,
  type CaseDetailResponse,
  type ComplianceChecklistEntry,
  type ComplianceItemInput,
  type ComplianceItemStatusValue,
  type User,
} from '@/lib/api';
import { UnknownState } from '@/components/states';
import { FeedbackNotice, type Feedback } from './FeedbackNotice';
import {
  CASE_HELPER_CLASS,
  CASE_INPUT_CLASS,
  CASE_LABEL_CLASS,
  formatUtcInstant,
  shortId,
} from './format';
import { mutationFailure } from './mutations';
import {
  ComplianceDecisionBadge,
  ComplianceItemStatusBadge,
  type ChecklistItemKind,
} from './status';
import { hasEvidenceRole, EVIDENCE_OPEN_STATUSES } from './workflow';

const ITEM_STATUSES: ComplianceItemStatusValue[] = [
  'VALID',
  'MISSING',
  'EXPIRED',
  'UNKNOWN',
];

interface CompliancePanelProps {
  detail: CaseDetailResponse;
  user: User | null;
  refreshing: boolean;
  onRefresh: () => void;
}

function labelFor(entries: ComplianceChecklistEntry[], code: string): string {
  return entries.find((entry) => entry.code === code)?.label ?? code;
}

export function CompliancePanel({
  detail,
  user,
  refreshing,
  onRefresh,
}: CompliancePanelProps) {
  // The compliance block is additive (T1-15b). An older 200 response may omit
  // it; absent data is UNKNOWN, never a reason to white-screen the page.
  const checklist = detail.compliance_checklist ?? {
    version: 'unknown',
    core: [],
    advisory: [],
  };
  const reviews = detail.compliance_reviews ?? [];
  const core = checklist.core;
  const advisory = checklist.advisory;
  const allEntries = [...core, ...advisory];
  const codesKey = allEntries.map((entry) => entry.code).join('|');
  const coreCodes = new Set(core.map((entry) => entry.code));
  const advisoryCodes = new Set(advisory.map((entry) => entry.code));

  function kindFor(code: string): ChecklistItemKind {
    if (coreCodes.has(code)) return 'CORE';
    if (advisoryCodes.has(code)) return 'ADVISORY';
    return 'UNKNOWN';
  }

  const [statuses, setStatuses] = useState<
    Record<string, ComplianceItemStatusValue>
  >({});
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [evidence, setEvidence] = useState<Record<string, string>>({});
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);

  useEffect(() => {
    const next: Record<string, ComplianceItemStatusValue> = {};
    for (const code of codesKey ? codesKey.split('|') : []) {
      next[code] = 'UNKNOWN';
    }
    setStatuses(next);
    setNotes({});
    setEvidence({});
  }, [codesKey, detail.id]);

  const latest: CaseComplianceReview | null = reviews[0] ?? null;
  const evidenceOpen = EVIDENCE_OPEN_STATUSES.has(detail.status);
  const allowed = hasEvidenceRole(user) && evidenceOpen;
  const disabled =
    pending ||
    refreshing ||
    !allowed ||
    !evidenceOpen ||
    allEntries.length === 0;

  function prefillFromLatest() {
    if (!latest) return;
    const nextStatuses: Record<string, ComplianceItemStatusValue> = {};
    const nextNotes: Record<string, string> = {};
    const nextEvidence: Record<string, string> = {};
    for (const entry of allEntries) {
      nextStatuses[entry.code] = 'UNKNOWN';
    }
    for (const item of latest.items) {
      nextStatuses[item.item] = item.status;
      if (item.note) nextNotes[item.item] = item.note;
      if (item.evidence_document_id) {
        nextEvidence[item.item] = item.evidence_document_id;
      }
    }
    setStatuses(nextStatuses);
    setNotes(nextNotes);
    setEvidence(nextEvidence);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (disabled) return;
    const items: ComplianceItemInput[] = allEntries.map((entry) => {
      const note = notes[entry.code]?.trim();
      const documentId = evidence[entry.code];
      return {
        item: entry.code,
        status: statuses[entry.code] ?? 'UNKNOWN',
        ...(note ? { note } : {}),
        ...(documentId ? { evidence_document_id: documentId } : {}),
      };
    });

    setPending(true);
    setFeedback(null);
    try {
      const review = await submitCaseCompliance(detail.id, {
        checklist_version: checklist.version,
        items,
        version: detail.version,
      });
      setFeedback({
        tone: 'success',
        message:
          review.decision === 'PASSED'
            ? `Review ${review.id} stored. The server computed PASSED. The transport confirmation is still a separate manager transition and is refused for the case owner.`
            : `Review ${review.id} stored. The server computed ${review.decision}; this review does not pass the core gate. The case detail is being re-read.`,
      });
      onRefresh();
    } catch (error) {
      const failure = mutationFailure(
        error,
        detail.version,
        'compliance review',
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

      <div className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-700">
        <div className="flex items-center gap-1.5">
          <h3 className="font-semibold text-slate-900">
            Checklist {checklist.version}
          </h3>
          <HelpTip label="Compliance checklist">
            The core/advisory split and the review decision are returned by the
            API. This screen renders them verbatim and never computes the pass/fail
            result.
          </HelpTip>
        </div>
      </div>

      {latest ? (
        <div className="rounded-md border border-slate-300 bg-white px-3 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <ComplianceDecisionBadge decision={latest.decision} />
            <Badge tone="neutral">checklist {latest.checklist_version}</Badge>
            <span className="text-[11px] text-slate-500">
              {formatUtcInstant(latest.created_at)} · reviewer{' '}
              <span className="font-mono">{shortId(latest.reviewer_id)}</span>
            </span>
          </div>

          <p className="mt-2 text-xs leading-relaxed text-slate-700">
            {latest.decision === 'PASSED'
              ? 'PASSED means the server considers the core gate satisfied for this review. The IN_PROGRESS → IN_TRANSPORT confirmation is still a separate manager transition, refuses the case owner, and requires the D-98 confirmation fields.'
              : latest.decision === 'PENDING'
                ? 'PENDING will not pass the core gate. The server refuses the transport confirmation until the latest checklist v1 review is PASSED.'
                : `The server returned ${latest.decision}. This review is not a pass.`}
          </p>

          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <div>
              <h4 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                Core items missing or not VALID
              </h4>
              {latest.core_missing.length > 0 ? (
                <ul className="mt-1 space-y-0.5 text-xs text-red-900">
                  {latest.core_missing.map((code) => (
                    <li key={code} className="font-mono">
                      {code}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1 text-xs text-slate-600">
                  The server reported no missing core item for this review. This
                  is not a pass.
                </p>
              )}
            </div>
            <div>
              <h4 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                Advisory warnings
              </h4>
              {latest.advisory_warnings.length > 0 ? (
                <ul className="mt-1 space-y-0.5 text-xs text-amber-900">
                  {latest.advisory_warnings.map((warning) => (
                    <li key={`${warning.code}:${warning.status}`} className="font-mono">
                      {warning.code} ({warning.status})
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1 text-xs text-slate-600">
                  No advisory warning was returned for this review.
                </p>
              )}
              <p className="mt-1 text-[11px] font-medium text-slate-600">
                Advisory items warn only and never block the core gate.
              </p>
            </div>
          </div>

          <div
            className="mt-3 overflow-x-auto"
            role="region"
            aria-label="Stored compliance review items"
            tabIndex={0}
          >
            <table className="w-full min-w-[560px] border-collapse text-left text-xs">
              <caption className="sr-only">
                Items stored on the latest compliance review
              </caption>
              <thead>
                <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                  <th scope="col" className="px-1.5 py-1.5 font-semibold">Item</th>
                  <th scope="col" className="px-1.5 py-1.5 font-semibold">Class</th>
                  <th scope="col" className="px-1.5 py-1.5 font-semibold">Status</th>
                  <th scope="col" className="px-1.5 py-1.5 font-semibold">Evidence</th>
                  <th scope="col" className="px-1.5 py-1.5 font-semibold">Note</th>
                </tr>
              </thead>
              <tbody>
                {latest.items.map((item) => {
                  const kind = kindFor(item.item);
                  return (
                    <tr
                      key={item.item}
                      className="border-b border-slate-100 last:border-0"
                    >
                      <td className="px-1.5 py-1.5">
                        <span className="font-mono text-[11px]">{item.item}</span>
                        <span className="block text-[11px] text-slate-500">
                          {labelFor(allEntries, item.item)}
                        </span>
                      </td>
                      <td className="px-1.5 py-1.5">
                        <Badge
                          tone={kind === 'CORE' ? 'info' : 'neutral'}
                          className={
                            kind === 'UNKNOWN' ? 'border-dashed' : undefined
                          }
                        >
                          {kind}
                        </Badge>
                      </td>
                      <td className="px-1.5 py-1.5">
                        <ComplianceItemStatusBadge
                          status={item.status}
                          kind={kind}
                        />
                      </td>
                      <td className="px-1.5 py-1.5 font-mono text-[11px] text-slate-600">
                        {item.evidence_document_id
                          ? shortId(item.evidence_document_id)
                          : '—'}
                      </td>
                      <td className="px-1.5 py-1.5 text-slate-700">
                        {item.note ?? '—'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <UnknownState
          title="No compliance review submitted"
          description="The API returned no compliance review for this case. Compliance state is UNKNOWN, not passed; the server blocks the transport confirmation until a PASSED review exists."
        />
      )}

      {!evidenceOpen ? (
        <div className="rounded-md border border-slate-300 bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-700">
          <p className="font-semibold text-slate-900">
            Compliance evidence submission is closed
          </p>
          <p className="mt-1">
            This case is {detail.status}. Evidence submission is open only in{' '}
            OPEN and IN_PROGRESS; once the acquisition is confirmed
            (IN_TRANSPORT) or the case is terminal (FAILED/CLOSED), the server
            refuses a new review with{' '}
            <span className="font-mono">409 COMPLIANCE_CLOSED</span>. The stored
            reviews above stay readable and are never rewritten.
          </p>
        </div>
      ) : allEntries.length === 0 ? (
        <UnknownState
          title="Checklist definition unavailable"
          description="The API returned no checklist items. No submission can be composed and compliance remains UNKNOWN."
        />
      ) : (
        <form className="space-y-4 border-t border-slate-200 pt-4" onSubmit={submit} aria-label="Submit compliance checklist">
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-700">
                Core items — block transport confirmation
              </h4>
              {latest && allowed ? (
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  disabled={pending || refreshing}
                  onClick={prefillFromLatest}
                >
                  Pre-fill from latest review
                </Button>
              ) : null}
            </div>
            <div className="mt-2 space-y-3">
              {core.map((entry) => (
                <ChecklistItemFields
                  key={entry.code}
                  entry={entry}
                  status={statuses[entry.code] ?? 'UNKNOWN'}
                  note={notes[entry.code] ?? ''}
                  evidenceId={evidence[entry.code] ?? ''}
                  documents={detail.documents}
                  kind="CORE"
                  disabled={pending || refreshing || !allowed}
                  onStatus={(status) =>
                    setStatuses((current) => ({ ...current, [entry.code]: status }))
                  }
                  onNote={(value) =>
                    setNotes((current) => ({ ...current, [entry.code]: value }))
                  }
                  onEvidence={(value) =>
                    setEvidence((current) => ({ ...current, [entry.code]: value }))
                  }
                />
              ))}
            </div>
          </div>

          <div>
            <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-700">
              Advisory items — warnings only, never blockers
            </h4>
            <div className="mt-2 space-y-3">
              {advisory.map((entry) => (
                <ChecklistItemFields
                  key={entry.code}
                  entry={entry}
                  status={statuses[entry.code] ?? 'UNKNOWN'}
                  note={notes[entry.code] ?? ''}
                  evidenceId={evidence[entry.code] ?? ''}
                  documents={detail.documents}
                  kind="ADVISORY"
                  disabled={pending || refreshing || !allowed}
                  onStatus={(status) =>
                    setStatuses((current) => ({ ...current, [entry.code]: status }))
                  }
                  onNote={(value) =>
                    setNotes((current) => ({ ...current, [entry.code]: value }))
                  }
                  onEvidence={(value) =>
                    setEvidence((current) => ({ ...current, [entry.code]: value }))
                  }
                />
              ))}
            </div>
          </div>

          <p className={CASE_HELPER_CLASS}>
            Submitting stores an append-only review and bumps the case version.
            The decision is computed by the server; marking advisory items
            non-VALID can warn but never blocks. Approval is a separate
            transition on the workflow panel.
          </p>

          {!allowed ? (
            <p className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-950">
              Only an ADMIN, SPECIALIST or MANAGER may submit a compliance
              review; the server also enforces region scope.
            </p>
          ) : null}

          {latest?.decision === 'PASSED' ? (
            <p
              role="status"
              className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs leading-relaxed text-amber-950"
            >
              <span className="font-semibold">A PASSED review is on file.</span>{' '}
              A new submission becomes the latest review, and the transport
              confirmation reads only the latest group; the server remains the
              authority and this control is never blocked by the browser.
            </p>
          ) : null}

          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" size="sm" disabled={disabled} isLoading={pending}>
              Submit checklist
            </Button>
            <span className="font-mono text-[11px] text-slate-500">
              version {detail.version}
            </span>
          </div>
        </form>
      )}

      {reviews.length > 1 ? (
        <div className="rounded-md border border-slate-200 bg-slate-50/70 px-3 py-2">
          <h4 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Review history
          </h4>
          <ol className="mt-1.5 space-y-1">
            {reviews.map((entry, index) => (
              <li
                key={entry.id}
                className="flex flex-wrap items-center gap-2 text-[11px] text-slate-700"
              >
                <ComplianceDecisionBadge decision={entry.decision} />
                <span className="font-mono">{entry.checklist_version}</span>
                <span>{formatUtcInstant(entry.created_at)}</span>
                <span className="font-mono">
                  reviewer {shortId(entry.reviewer_id)}
                </span>
                {index === 0 ? (
                  <Badge tone="neutral">latest</Badge>
                ) : null}
              </li>
            ))}
          </ol>
          <p className="mt-1.5 text-[11px] text-slate-500">
            Append-only reviews, newest first in the API's deterministic order.
            Decisions are server-computed; earlier rows are never rewritten.
          </p>
        </div>
      ) : null}
    </div>
  );
}

interface ChecklistItemFieldsProps {
  entry: ComplianceChecklistEntry;
  status: ComplianceItemStatusValue;
  note: string;
  evidenceId: string;
  documents: CaseDetailResponse['documents'];
  kind: ChecklistItemKind;
  disabled: boolean;
  onStatus: (status: ComplianceItemStatusValue) => void;
  onNote: (value: string) => void;
  onEvidence: (value: string) => void;
}

function ChecklistItemFields({
  entry,
  status,
  note,
  evidenceId,
  documents,
  kind,
  disabled,
  onStatus,
  onNote,
  onEvidence,
}: ChecklistItemFieldsProps) {
  const statusId = `checklist-${entry.code}-status`;
  const noteId = `checklist-${entry.code}-note`;
  const evidenceIdField = `checklist-${entry.code}-evidence`;
  return (
    <div className="rounded-md border border-slate-200 bg-white px-3 py-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-xs font-semibold text-slate-800">
          <span className="font-mono text-[11px] text-slate-500">{entry.code}</span>{' '}
          {entry.label}
        </p>
        <ComplianceItemStatusBadge status={status} kind={kind} />
      </div>
      <div className="mt-2 grid gap-2 sm:grid-cols-3">
        <label className={CASE_LABEL_CLASS} htmlFor={statusId}>
          Status
          <select
            id={statusId}
            aria-label={`${entry.code} status`}
            className={CASE_INPUT_CLASS}
            value={status}
            disabled={disabled}
            onChange={(event) =>
              onStatus(event.target.value as ComplianceItemStatusValue)
            }
          >
            {ITEM_STATUSES.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
        <label className={CASE_LABEL_CLASS} htmlFor={evidenceIdField}>
          Evidence document (optional)
          <select
            id={evidenceIdField}
            aria-label={`${entry.code} evidence document`}
            className={CASE_INPUT_CLASS}
            value={evidenceId}
            disabled={disabled || documents.length === 0}
            onChange={(event) => onEvidence(event.target.value)}
          >
            <option value="">
              {documents.length === 0
                ? 'No documents stored'
                : 'No evidence document linked'}
            </option>
            {documents.map((document) => (
              <option key={document.id} value={document.id}>
                {document.original_filename} ({document.document_type})
              </option>
            ))}
          </select>
        </label>
        <label className={CASE_LABEL_CLASS} htmlFor={noteId}>
          Note (optional)
          <input
            id={noteId}
            aria-label={`${entry.code} note`}
            className={CASE_INPUT_CLASS}
            value={note}
            maxLength={500}
            disabled={disabled}
            onChange={(event) => onNote(event.target.value)}
          />
        </label>
      </div>
    </div>
  );
}
