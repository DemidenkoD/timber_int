import { useEffect, useState, type FormEvent } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from '@/components/states';
import type { Mode, User } from '@/lib/api';
import {
  addCaseNote,
  fetchCaseNotes,
  type CaseNote,
} from '@/lib/apiCases';
import { FeedbackNotice, type Feedback } from './FeedbackNotice';
import {
  CASE_HELPER_CLASS,
  CASE_INPUT_CLASS,
  CASE_LABEL_CLASS,
  formatUtcInstant,
  shortId,
  toFailure,
  type LoadFailure,
} from './format';
import { mutationFailure } from './mutations';
import { hasEvidenceRole } from './workflow';

const MAX_NOTE_LENGTH = 4000;

interface CaseNotesPanelProps {
  /** Active region code; the note routes are region-scoped through the case. */
  regionCode: string;
  caseId: string;
  /** The current case concurrency token (D-48), sent with every append. */
  caseVersion: number;
  mode: Mode;
  /** Terminal cases keep the list and the add form; notes are not workflow. */
  terminal: boolean;
  user: User | null;
  refreshing: boolean;
  onRefresh: () => void;
}

interface NotesLoad {
  status: 'loading' | 'loaded' | 'error';
  notes: CaseNote[];
  failure: LoadFailure | null;
  revalidating: boolean;
}

/**
 * Append-only case notes (P1-13, D-76, AC-29).
 *
 * The panel deliberately offers no edit or delete control: the API has no
 * update/delete route. A note is internal commentary, never a communication and
 * never workflow evidence, so it is rendered in its own panel rather than the
 * contact timeline. The list is oldest first exactly as the API returns it.
 */
export function CaseNotesPanel({
  regionCode,
  caseId,
  caseVersion,
  mode,
  terminal,
  user,
  refreshing,
  onRefresh,
}: CaseNotesPanelProps) {
  const [load, setLoad] = useState<NotesLoad>({
    status: 'loading',
    notes: [],
    failure: null,
    revalidating: false,
  });
  const [reloadKey, setReloadKey] = useState(0);
  const [body, setBody] = useState('');
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoad((previous) => {
      const hasNotes = previous.notes.length > 0;
      return {
        status: hasNotes ? 'loaded' : 'loading',
        notes: previous.notes,
        failure: null,
        revalidating: hasNotes,
      };
    });

    fetchCaseNotes(regionCode, caseId, mode)
      .then((notes) => {
        if (cancelled) return;
        setLoad({
          status: 'loaded',
          notes,
          failure: null,
          revalidating: false,
        });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setLoad((previous) => ({
          status: 'error',
          notes: previous.notes,
          failure: toFailure(error),
          revalidating: false,
        }));
      });

    return () => {
      cancelled = true;
    };
  }, [regionCode, caseId, mode, caseVersion, reloadKey]);

  function reloadNotes() {
    setReloadKey((value) => value + 1);
  }

  const allowed = hasEvidenceRole(user);
  const trimmedBody = body.trim();
  const tooLong = body.length > MAX_NOTE_LENGTH;
  const disabled =
    pending ||
    refreshing ||
    !allowed ||
    tooLong ||
    trimmedBody.length === 0;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (disabled) return;

    setPending(true);
    setFeedback(null);
    try {
      const created = await addCaseNote(
        regionCode,
        caseId,
        { body: trimmedBody, version: caseVersion },
        mode,
      );
      setFeedback({
        tone: 'success',
        message: `Case note ${created.id} recorded. It is commentary only: no communication was sent and no workflow guard was satisfied. The server bumped the case version; the case and this list are being re-read.`,
      });
      setBody('');
      // Keep the header version and every panel in step, and re-read the note
      // list even if the detail refresh itself fails.
      onRefresh();
      reloadNotes();
    } catch (error) {
      const failure = mutationFailure(error, caseVersion, 'case note');
      setFeedback(failure.feedback);
      if (failure.stale) {
        // 409 STALE_VERSION: nothing was written. Re-read both the case token
        // and the notes so the operator sees the current state before retrying.
        onRefresh();
        reloadNotes();
      }
    } finally {
      setPending(false);
    }
  }

  const errorMessage = load.failure
    ? load.notes.length > 0
      ? `${load.failure.message} The notes already shown are the last list this panel read and may be stale; they are not an all-clear.`
      : load.failure.message
    : 'The case notes could not be loaded.';

  return (
    <div className="space-y-4">
      <FeedbackNotice feedback={feedback} />

      <p className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-700">
        Case notes are append-only internal commentary. A note is{' '}
        <strong>not a communication</strong>: it has no channel, direction or
        counterparty, it is never sent to anyone, and it never satisfies a
        workflow guard or compliance evidence. There is no edit and no delete
        route; a correction is a new note.
      </p>

      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="neutral" className="border-dashed">
          Append-only · no edit or delete
        </Badge>
        <span className="text-[11px] text-slate-500">
          Oldest first, exactly as returned by the API.
        </span>
      </div>

      {mode === 'REPLAY' ? (
        <p className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium leading-relaxed text-amber-950">
          REPLAY namespace — every note below is a synthetic scenario record,
          not production history. The scenario clock stamps each note, and LIVE
          and REPLAY notes never mix.
        </p>
      ) : null}

      {terminal ? (
        <p className="rounded-md border border-slate-300 bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-700">
          This case is terminal. Its note history stays readable and a note can
          still be appended, but adding one changes no status, priority,
          eligibility or compliance and satisfies no workflow guard.
        </p>
      ) : null}

      {load.status === 'loading' ? (
        <LoadingState label="case notes" />
      ) : null}

      {load.status === 'error' && load.failure ? (
        <ErrorState
          title={
            load.notes.length > 0
              ? 'The note list may be stale'
              : 'Case notes could not be loaded'
          }
          message={errorMessage}
          requestId={load.failure.requestId}
          onRetry={reloadNotes}
        />
      ) : null}

      {load.status === 'loaded' && load.notes.length === 0 ? (
        <EmptyState
          title="No case notes recorded"
          description="The API returned an empty note list. This is not an all-clear: notes are internal commentary, not evidence, and no transition requires one. A contact must be logged in the communication timeline above, not here."
        />
      ) : null}

      {load.notes.length > 0 ? (
        <ol className="space-y-3" aria-label="Case notes, oldest first">
          {load.notes.map((note) => {
            const author =
              note.author_display_name?.trim() ||
              note.created_by ||
              'UNKNOWN — author not returned';
            const noteBody =
              note.body && note.body.trim().length > 0
                ? note.body
                : 'UNKNOWN — the API returned an empty note body.';
            return (
              <li
                key={note.id}
                data-testid={`case-note-${note.id}`}
                className="rounded-md border border-slate-200 bg-white px-3 py-2"
              >
                <div className="flex flex-wrap items-center gap-2">
                  {note.mode === 'REPLAY' ? (
                    <Badge
                      tone="warning"
                      title="Replay namespace — synthetic scenario record"
                    >
                      REPLAY · synthetic scenario record
                    </Badge>
                  ) : null}
                  <span className="text-[11px] text-slate-500">
                    {formatUtcInstant(note.created_at)}
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-slate-600">
                  Author:{' '}
                  <span
                    className="font-medium text-slate-800"
                    title={
                      note.author_display_name?.trim()
                        ? undefined
                        : note.created_by
                    }
                  >
                    {author}
                  </span>
                </p>
                <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed text-slate-900">
                  {noteBody}
                </p>
                <p className="mt-1.5 text-[11px] text-slate-500">
                  Note{' '}
                  <span className="font-mono" title={note.id}>
                    {shortId(note.id)}
                  </span>{' '}
                  · internal commentary, not a logged contact.
                </p>
              </li>
            );
          })}
        </ol>
      ) : null}

      {load.revalidating && load.notes.length > 0 ? (
        <p role="status" className="text-[11px] text-slate-500">
          Re-reading the case notes…
        </p>
      ) : null}

      <form
        className="space-y-3 border-t border-slate-200 pt-4"
        onSubmit={submit}
        aria-label="Add a case note"
      >
        <label className={CASE_LABEL_CLASS} htmlFor="case-notes-body">
          Note body (required, 1–4000 characters)
          <textarea
            id="case-notes-body"
            className={CASE_INPUT_CLASS}
            rows={4}
            maxLength={MAX_NOTE_LENGTH}
            value={body}
            disabled={pending || refreshing || !allowed}
            onChange={(event) => setBody(event.target.value)}
          />
        </label>
        <p className={CASE_HELPER_CLASS}>
          {trimmedBody.length}/{MAX_NOTE_LENGTH} characters after trimming. Line
          breaks are preserved and rendered as text. The server strips and
          bounds the body again.
        </p>

        {body.length > 0 && trimmedBody.length === 0 ? (
          <p className="text-[11px] font-medium text-amber-800">
            A note needs at least one non-whitespace character.
          </p>
        ) : null}

        {tooLong ? (
          <p className="text-[11px] font-medium text-amber-800">
            A note is limited to {MAX_NOTE_LENGTH} characters. Shorten the body
            before submitting.
          </p>
        ) : null}

        {!allowed ? (
          <p className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-950">
            Only an ADMIN, SPECIALIST or MANAGER may add a note; the server also
            enforces the case's region scope.
          </p>
        ) : null}

        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" size="sm" disabled={disabled} isLoading={pending}>
            Add case note
          </Button>
          <span className="font-mono text-[11px] text-slate-500">
            version {caseVersion}
          </span>
        </div>
      </form>
    </div>
  );
}
