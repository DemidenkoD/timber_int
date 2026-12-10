import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { CloseIcon } from '@/components/ui/icons';
import { ApiError, type Mode } from '@/lib/api';
import {
  createCase,
  type CaseRecordDetail,
  type SpeciesLineCreate,
} from '@/lib/apiCases';
import { fetchRegionSpecies } from '@/pages/catalogue/api';

export interface SpeciesOption {
  id: string;
  scientific_name: string;
  common_names?: string[];
  presence_status?: string;
}

/**
 * @deprecated v0.2 order reference. Manual case creation has no per-line order
 * target in v0.3 (D-89); the prop is accepted only so the alerts/map callers
 * keep compiling until they remove it. The value is ignored and never sent.
 */
export interface OrderOption {
  demand_id: string;
  species_id: string;
  scope?: string;
  remaining: number | null;
  unit: string;
  progress_state?: 'KNOWN' | 'UNKNOWN';
}

interface CreateCaseDialogProps {
  regionId: string;
  regionCode?: string;
  regionName?: string;
  mode: Mode;
  alertId?: string;
  /** True only when the UI believes the user holds CASE_OPEN + an operational role. */
  canCreate: boolean;
  initialSpeciesIds?: string[];
  speciesOptions?: SpeciesOption[];
  /** @deprecated Ignored; see `OrderOption`. */
  orders?: OrderOption[];
  onClose: () => void;
  onCreated?: (created: CaseRecordDetail) => void;
}

interface LineDraft {
  key: number;
  speciesId: string;
  expectedVolume: string;
}

interface SubmitFailure {
  message: string;
  code?: string;
  requestId?: string;
  status?: number;
}

type SpeciesState =
  | { kind: 'loading' }
  | { kind: 'ready'; options: SpeciesOption[] }
  | { kind: 'error'; message: string };

const MIN_REASON_LENGTH = 10;
const MAX_REASON_LENGTH = 200;

let nextLineKey = 0;

function nextKey(): number {
  nextLineKey += 1;
  return nextLineKey;
}

function newLine(speciesId = ''): LineDraft {
  return { key: nextKey(), speciesId, expectedVolume: '' };
}

function seededLines(initialSpeciesIds: string[] | undefined): LineDraft[] {
  const unique = Array.from(new Set((initialSpeciesIds ?? []).filter(Boolean)));
  if (unique.length === 0) return [newLine()];
  return unique.map((id) => newLine(id));
}

function speciesLabel(option: SpeciesOption): string {
  const common = option.common_names?.[0];
  return common
    ? `${option.scientific_name} — ${common}`
    : option.scientific_name;
}

/**
 * Multi-species manual case dialog (D-63). It sends exactly one `POST /cases`
 * with `species_lines[]`, each with an optional expected volume. There is no
 * per-line order reference and no over-order warning (D-89). The server remains
 * the authority for `CASE_OPEN` and region scope, so the client uses the grant
 * only to pre-disable the control with an explicit reason.
 */
export function CreateCaseDialog({
  regionId,
  regionCode,
  regionName,
  mode,
  alertId,
  canCreate,
  initialSpeciesIds,
  speciesOptions,
  orders = [],
  onClose,
  onCreated,
}: CreateCaseDialogProps) {
  const [lines, setLines] = useState<LineDraft[]>(() =>
    seededLines(initialSpeciesIds),
  );
  const [reason, setReason] = useState('');
  const [speciesState, setSpeciesState] = useState<SpeciesState>(() =>
    speciesOptions
      ? { kind: 'ready', options: speciesOptions }
      : { kind: 'loading' },
  );
  const [submitting, setSubmitting] = useState(false);
  const [failure, setFailure] = useState<SubmitFailure | null>(null);
  const [created, setCreated] = useState<CaseRecordDetail | null>(null);
  const [clientError, setClientError] = useState<string | null>(null);
  const firstSelectRef = useRef<HTMLSelectElement | null>(null);

  // The retired order select is not rendered or sent; the prop is kept only for
  // the two unowned callers that still construct it (reported for T1-77).
  void orders;

  const replay = mode !== 'LIVE';

  useEffect(() => {
    if (speciesOptions) {
      setSpeciesState({ kind: 'ready', options: speciesOptions });
      return undefined;
    }
    let cancelled = false;
    setSpeciesState({ kind: 'loading' });
    fetchRegionSpecies(regionId, { page_size: 100 })
      .then((response) => {
        if (cancelled) return;
        setSpeciesState({
          kind: 'ready',
          options: response.items.map((item) => ({
            id: item.id,
            scientific_name: item.scientific_name,
            common_names: item.common_names,
            presence_status: item.presence.status,
          })),
        });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setSpeciesState({
          kind: 'error',
          message:
            error instanceof Error
              ? error.message
              : 'The regional species list could not be loaded.',
        });
      });
    return () => {
      cancelled = true;
    };
  }, [regionId, speciesOptions]);

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    firstSelectRef.current?.focus();
    return () => {
      previous?.focus?.();
    };
  }, []);

  const filledLines = useMemo(
    () => lines.filter((line) => line.speciesId.length > 0),
    [lines],
  );
  const trimmedReason = reason.trim();
  const reasonValid = trimmedReason.length >= MIN_REASON_LENGTH;
  const reasonDescriptionIds = reasonValid
    ? 'create-case-reason-help'
    : 'create-case-reason-help create-case-reason-error';
  const canSubmit =
    created === null &&
    !submitting &&
    canCreate &&
    !replay &&
    filledLines.length > 0 &&
    reasonValid;

  const updateLine = (key: number, patch: Partial<LineDraft>) => {
    setLines((current) =>
      current.map((line) => (line.key === key ? { ...line, ...patch } : line)),
    );
  };

  const addLine = () => {
    setLines((current) =>
      current.length >= 20 ? current : [...current, newLine()],
    );
  };

  const removeLine = (key: number) => {
    setLines((current) =>
      current.length === 1 ? current : current.filter((line) => line.key !== key),
    );
  };

  const submit = async () => {
    setFailure(null);
    setClientError(null);
    if (!canSubmit) {
      if (filledLines.length === 0) {
        setClientError('Select at least one species before creating the case.');
      } else if (!reasonValid) {
        setClientError(
          `Enter a reason of at least ${MIN_REASON_LENGTH} characters.`,
        );
      }
      return;
    }

    const payloadLines: SpeciesLineCreate[] = [];
    for (const line of filledLines) {
      let expected: number | null = null;
      if (line.expectedVolume.trim().length > 0) {
        const parsed = Number(line.expectedVolume);
        if (!Number.isFinite(parsed) || parsed < 0) {
          setClientError(
            'Expected volume must be a non-negative number of m³.',
          );
          return;
        }
        expected = parsed;
      }
      payloadLines.push({
        species_id: line.speciesId,
        expected_volume_m3: expected,
      });
    }

    setSubmitting(true);
    try {
      const result = await createCase({
        region_id: regionId,
        ...(alertId ? { alert_id: alertId } : {}),
        reason: trimmedReason,
        species_lines: payloadLines,
      });
      setCreated(result);
      onCreated?.(result);
    } catch (error: unknown) {
      if (error instanceof ApiError) {
        setFailure({
          message: error.message,
          code: error.code,
          requestId: error.requestId,
          status: error.status,
        });
      } else {
        setFailure({
          message:
            error instanceof Error
              ? error.message
              : 'The case could not be created.',
        });
      }
    } finally {
      setSubmitting(false);
    }
  };

  const createdLineCount =
    created && Array.isArray(created.species_lines)
      ? created.species_lines.length
      : null;
  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-900/45 p-4 backdrop-blur-[2px] sm:p-8"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="create-case-title"
        aria-describedby="create-case-description"
        className="w-full max-w-2xl rounded-lg border border-slate-200 bg-white shadow-xl"
        onKeyDown={(event) => {
          if (event.key === 'Escape') {
            event.stopPropagation();
            onClose();
            return;
          }
          if (event.key !== 'Tab') return;
          // Keep keyboard focus inside the dialog while it is open.
          const focusable = Array.from(
            event.currentTarget.querySelectorAll<HTMLElement>(
              'button, input, select, textarea, a[href], [tabindex]:not([tabindex="-1"])',
            ),
          ).filter((element) => !element.hasAttribute('disabled'));
          if (focusable.length === 0) return;
          const first = focusable[0]!;
          const last = focusable[focusable.length - 1]!;
          if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last.focus();
          } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
          }
        }}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-5 py-4">
          <div>
            <h2
              id="create-case-title"
              className="text-base font-semibold text-slate-900"
            >
              Create a multi-species case
            </h2>
            <p
              id="create-case-description"
              className="mt-1 text-xs leading-relaxed text-slate-600"
            >
              {regionName ? `${regionName} · ` : ''}
              One or more species lines, each with an optional expected volume.
              There is no per-line order target and no over-order warning. The
              server enforces CASE_OPEN and region scope.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close create case dialog"
            className="rounded p-1 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          >
            <CloseIcon />
          </button>
        </div>

        <div className="space-y-4 px-5 py-4">
          {replay ? (
            <p
              role="status"
              className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-950"
            >
              REPLAY is read-only. Case creation is disabled in this mode.
            </p>
          ) : null}

          {!canCreate ? (
            <p
              role="status"
              className="rounded-md border border-slate-300 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-800"
            >
              No CASE_OPEN permission. This control is disabled, but the server
              is the authority and will refuse the request regardless.
            </p>
          ) : null}

          {created ? (
            <div className="space-y-3">
              <div
                role="status"
                className="rounded-md border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs text-emerald-950"
              >
                <p className="font-semibold">
                  Case {created.reference} created
                  {created.status ? ` · ${created.status}` : ''}.
                </p>
                <p className="mt-1">
                  {createdLineCount === null
                    ? 'Species lines: UNKNOWN — the server did not return the line list.'
                    : `${createdLineCount} species line(s) recorded.`}
                </p>
                {regionCode ? (
                  <Link
                    to={`/r/${regionCode}/cases/${encodeURIComponent(created.id)}`}
                    className="mt-2 inline-flex font-medium text-emerald-900 underline underline-offset-4"
                  >
                    Open case
                  </Link>
                ) : null}
              </div>
              <div className="flex justify-end">
                <Button type="button" size="sm" onClick={onClose}>
                  Close
                </Button>
              </div>
            </div>
          ) : (
            <>
              {speciesState.kind === 'loading' ? (
                <p role="status" className="text-xs text-slate-600">
                  Loading regional species…
                </p>
              ) : speciesState.kind === 'error' ? (
                <p
                  role="alert"
                  className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-900"
                >
                  Species list UNKNOWN: {speciesState.message}
                </p>
              ) : speciesState.options.length === 0 ? (
                <p
                  role="status"
                  className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950"
                >
                  No regional species are available in this response. That is
                  UNKNOWN, not an empty catalogue.
                </p>
              ) : null}

              <fieldset className="space-y-3">
                <legend className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                  Species lines
                </legend>
                {lines.map((line, index) => {
                  return (
                    <div
                      key={line.key}
                      data-testid="species-line"
                      className="rounded-md border border-slate-200 bg-slate-50/60 p-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                          Line {index + 1}
                        </p>
                        {lines.length > 1 ? (
                          <button
                            type="button"
                            onClick={() => removeLine(line.key)}
                            className="rounded text-[11px] font-medium text-red-700 underline underline-offset-4 hover:text-red-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                          >
                            Remove line
                          </button>
                        ) : null}
                      </div>
                      <div className="mt-2 grid gap-3 sm:grid-cols-2">
                        <label className="text-xs font-medium text-slate-700">
                          Species
                          <select
                            ref={index === 0 ? firstSelectRef : undefined}
                            aria-label={`Species for line ${index + 1}`}
                            value={line.speciesId}
                            onChange={(event) =>
                              updateLine(line.key, {
                                speciesId: event.target.value,
                              })
                            }
                            className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                          >
                            <option value="">Select a species…</option>
                            {speciesState.kind === 'ready'
                              ? speciesState.options.map((option) => (
                                  <option key={option.id} value={option.id}>
                                    {speciesLabel(option)}
                                  </option>
                                ))
                              : null}
                          </select>
                        </label>
                        <label className="text-xs font-medium text-slate-700">
                          Expected volume (m³, optional)
                          <input
                            type="number"
                            min={0}
                            step={0.001}
                            aria-label={`Expected volume for line ${index + 1}`}
                            value={line.expectedVolume}
                            onChange={(event) =>
                              updateLine(line.key, {
                                expectedVolume: event.target.value,
                              })
                            }
                            className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                          />
                        </label>
                      </div>
                    </div>
                  );
                })}
                <div className="flex items-center justify-between gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    onClick={addLine}
                    disabled={lines.length >= 20}
                  >
                    Add species line
                  </Button>
                  <Badge tone="neutral">{lines.length} / 20 line(s)</Badge>
                </div>
              </fieldset>

              <div>
                <label
                  htmlFor="create-case-reason"
                  className="block text-xs font-medium text-slate-700"
                >
                  Reason (required — recorded on the case)
                </label>
                <textarea
                  id="create-case-reason"
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  rows={2}
                  maxLength={MAX_REASON_LENGTH}
                  required
                  aria-required="true"
                  aria-invalid={!reasonValid}
                  aria-describedby={reasonDescriptionIds}
                  className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                />
                <p
                  id="create-case-reason-help"
                  className="mt-1 text-[11px] leading-relaxed text-slate-600"
                >
                  At least {MIN_REASON_LENGTH} and up to {MAX_REASON_LENGTH}{' '}
                  characters. This text is recorded on the case and in its
                  audit trail; enter what you mean, never a placeholder.
                </p>
                {!reasonValid ? (
                  <p
                    id="create-case-reason-error"
                    className="mt-1 text-[11px] font-semibold leading-relaxed text-slate-900"
                  >
                    Reason required: enter at least {MIN_REASON_LENGTH}{' '}
                    characters ({trimmedReason.length} so far).
                  </p>
                ) : null}
              </div>

              {clientError ? (
                <p
                  role="alert"
                  className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-900"
                >
                  {clientError}
                </p>
              ) : null}

              {failure ? (
                <div
                  role="alert"
                  className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-900"
                >
                  <p className="font-semibold">
                    {failure.status ? `${failure.status} · ` : ''}
                    {failure.code ?? 'Request failed'}
                  </p>
                  <p className="mt-1">{failure.message}</p>
                  {failure.requestId ? (
                    <p className="mt-1 font-mono text-[10px] text-red-800">
                      Request ID: {failure.requestId}
                    </p>
                  ) : null}
                </div>
              ) : null}

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-3">
                <p className="text-[11px] text-slate-500">
                  {filledLines.length} species line(s) ready. The server checks
                  presence and duplicate species.
                </p>
                <div className="flex items-center gap-2">
                  <Button type="button" size="sm" variant="ghost" onClick={onClose}>
                    Cancel
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    onClick={submit}
                    disabled={!canSubmit}
                    isLoading={submitting}
                  >
                    Create case
                  </Button>
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
