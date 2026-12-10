import { useState, type FormEvent } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import {
  uploadCaseDocument,
  type CaseDetailResponse,
  type User,
} from '@/lib/api';
import { EmptyState } from '@/components/states';
import { FeedbackNotice, type Feedback } from './FeedbackNotice';
import {
  CASE_HELPER_CLASS,
  CASE_INPUT_CLASS,
  CASE_LABEL_CLASS,
  formatBytes,
  formatUtcInstant,
  shortId,
} from './format';
import { mutationFailure } from './mutations';
import { hasEvidenceRole } from './workflow';

const MAX_BYTES = 10 * 1024 * 1024;

interface DocumentsPanelProps {
  detail: CaseDetailResponse;
  user: User | null;
  refreshing: boolean;
  /** FAILED/CLOSED: evidence actions are hidden; stored metadata stays readable. */
  terminal?: boolean;
  onRefresh: () => void;
}

export function DocumentsPanel({
  detail,
  user,
  refreshing,
  terminal = false,
  onRefresh,
}: DocumentsPanelProps) {
  const [file, setFile] = useState<File | null>(null);
  const [documentType, setDocumentType] = useState('');
  const [note, setNote] = useState('');
  const [fileKey, setFileKey] = useState(0);
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);

  const allowed = hasEvidenceRole(user);
  const tooLarge = file !== null && file.size > MAX_BYTES;
  const disabled =
    pending ||
    refreshing ||
    !allowed ||
    file === null ||
    tooLarge ||
    documentType.trim().length === 0;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (disabled || file === null) return;
    setPending(true);
    setFeedback(null);
    try {
      const created = await uploadCaseDocument(detail.id, {
        file,
        documentType: documentType.trim(),
        note: note.trim() || undefined,
        version: detail.version,
      });
      setFeedback({
        tone: 'success',
        message: `Evidence metadata ${created.id} stored privately (${formatBytes(created.size_bytes)}). The server bumped the case version; the detail is being re-read. No download URL is issued.`,
      });
      setFile(null);
      setDocumentType('');
      setNote('');
      setFileKey((value) => value + 1);
      onRefresh();
    } catch (error) {
      const failure = mutationFailure(
        error,
        detail.version,
        'document upload',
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
        Phase 1 stores evidence privately and serves metadata only. There is no
        download route and no public URL; this screen deliberately offers no
        download control.
      </p>

      {detail.documents.length === 0 ? (
        <EmptyState
          title="No evidence documents recorded"
          description="The API returned an empty document list. Missing evidence is not a pass: the compliance checklist and the server's approval guard decide whether evidence is sufficient."
        />
      ) : (
        <ul className="space-y-2" aria-label="Evidence documents">
          {detail.documents.map((document) => (
            <li
              key={document.id}
              className="rounded-md border border-slate-200 bg-white px-3 py-2"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium text-slate-900">
                  {document.original_filename}
                </span>
                <Badge tone="neutral">{document.document_type}</Badge>
                <Badge tone="neutral" title="Sensitivity is INTERNAL in Phase 1">
                  {document.sensitivity}
                </Badge>
                <span className="text-[11px] text-slate-500">
                  doc v{document.version}
                </span>
              </div>
              <p className="mt-1 text-[11px] text-slate-600">
                {document.mime_type} · {formatBytes(document.size_bytes)} · sha256{' '}
                <span className="font-mono" title={document.sha256}>
                  {shortId(document.sha256)}
                </span>
              </p>
              <p className="mt-1 text-xs text-slate-700">
                {document.note ?? (
                  <span className="text-slate-500">No note recorded.</span>
                )}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                Uploaded by{' '}
                <span className="font-mono">{shortId(document.uploaded_by)}</span>{' '}
                at {formatUtcInstant(document.uploaded_at)}
              </p>
            </li>
          ))}
        </ul>
      )}

      {terminal ? (
        <p className="rounded-md border border-slate-300 bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-700">
          This case is {detail.status}. Evidence actions are closed on a terminal
          case; the stored document metadata above stays readable and immutable.
        </p>
      ) : (
      <form className="space-y-3 border-t border-slate-200 pt-4" onSubmit={submit} aria-label="Upload evidence document">
        <div>
          <label className={CASE_LABEL_CLASS} htmlFor="document-file">
            Evidence file (maximum 10 MiB)
          </label>
          <input
            key={fileKey}
            id="document-file"
            type="file"
            className="mt-1 block w-full text-xs text-slate-700 file:mr-3 file:rounded-md file:border-0 file:bg-slate-100 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-slate-800 hover:file:bg-slate-200"
            accept=".pdf,.png,.jpg,.jpeg,.txt,application/pdf,image/png,image/jpeg,text/plain"
            disabled={pending || refreshing || !allowed}
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          />
          <p className={CASE_HELPER_CLASS}>
            Accepted types: PDF, PNG, JPEG and plain text. The server verifies the
            file signature, not just the extension.
          </p>
          {tooLarge ? (
            <p className="mt-1 text-[11px] font-medium text-amber-800">
              This file is larger than 10 MiB and will be rejected by the server.
            </p>
          ) : null}
        </div>

        <label className={CASE_LABEL_CLASS}>
          Document type (required, max 64)
          <input
            className={CASE_INPUT_CLASS}
            value={documentType}
            maxLength={64}
            disabled={pending || refreshing || !allowed}
            placeholder="e.g. OWNERSHIP_PROOF"
            onChange={(event) => setDocumentType(event.target.value)}
          />
        </label>

        <label className={CASE_LABEL_CLASS}>
          Note (optional, max 500)
          <textarea
            className={CASE_INPUT_CLASS}
            rows={2}
            maxLength={500}
            value={note}
            disabled={pending || refreshing || !allowed}
            onChange={(event) => setNote(event.target.value)}
          />
        </label>

        {!allowed ? (
          <p className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-950">
            Only an ADMIN, SPECIALIST or MANAGER may upload evidence; the server
            also enforces region scope.
          </p>
        ) : null}

        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" size="sm" disabled={disabled} isLoading={pending}>
            Upload evidence
          </Button>
          <span className="font-mono text-[11px] text-slate-500">
            version {detail.version}
          </span>
        </div>
      </form>
      )}
    </div>
  );
}
