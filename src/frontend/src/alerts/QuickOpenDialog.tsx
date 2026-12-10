import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { CloseIcon } from '@/components/ui/icons';
import {
  ApiError,
  createManualCase,
  type Mode,
} from '@/lib/api';
import {
  MIN_REASON_LENGTH,
  isReasonValid,
  modeAllowsQuickOpen,
  prefilledReason,
  type QuickOpenEvent,
} from '@/alerts/quickOpen';
import { usePermittedRegions } from '@/alerts/usePermittedRegions';

interface QuickOpenDialogProps {
  event: QuickOpenEvent;
  /** The data namespace the surface is showing. Manual cases are LIVE only. */
  mode: Mode;
  onClose: () => void;
}

interface SubmitFailure {
  message: string;
  code?: string;
  requestId?: string;
  status?: number;
}

/**
 * One reusable quick-open dialog (ADR-0018 §9.3). It reuses `POST /cases`
 * exactly: the event is linked as context, the server derives the relationship,
 * and no priority, eligibility, compliance or owner field is sent.
 */
export function QuickOpenDialog({
  event,
  mode,
  onClose,
}: QuickOpenDialogProps) {
  const navigate = useNavigate();
  const regions = usePermittedRegions(mode === 'LIVE');

  const [regionChoice, setRegionChoice] = useState('');
  const [reason, setReason] = useState(() => prefilledReason(event));
  const [submitted, setSubmitted] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [failure, setFailure] = useState<SubmitFailure | null>(null);
  const reasonRef = useRef<HTMLTextAreaElement | null>(null);

  const replay = !modeAllowsQuickOpen(mode);
  const lockedRegionId = event.regionId;
  const regionOptions = regions.kind === 'ready' ? regions.regions : [];
  const selectedRegionId = lockedRegionId ?? regionChoice;
  const reasonInvalid = !isReasonValid(reason);
  const regionInvalid = selectedRegionId.length === 0;
  const regionLookupUnavailable =
    regions.kind === 'error' && lockedRegionId === null;
  const lockedRegionLabel =
    regionOptions.find((region) => region.id === lockedRegionId)?.name ?? null;
  /**
   * A locked region must be one the caller can actually use. The server still
   * authorizes, but offering a submit that is guaranteed to 403 is misleading;
   * the action is disabled with an explicit explanation instead.
   */
  const lockedRegionOutsideScope =
    lockedRegionId !== null &&
    regions.kind === 'ready' &&
    !regionOptions.some((region) => region.id === lockedRegionId);

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    reasonRef.current?.focus();
    return () => {
      // Return focus to the row/marker action that opened the dialog.
      previous?.focus?.();
    };
  }, []);

  const submit = async () => {
    setSubmitted(true);
    setFailure(null);
    if (
      replay ||
      regionInvalid ||
      reasonInvalid ||
      submitting ||
      regionLookupUnavailable ||
      lockedRegionOutsideScope
    ) {
      return;
    }

    setSubmitting(true);
    try {
      const created = await createManualCase({
        region_id: selectedRegionId,
        alert_id: event.alertId,
        reason,
      });
      const regionCode = regionOptions.find(
        (region) => region.id === selectedRegionId,
      )?.code;
      onClose();
      navigate(
        regionCode
          ? `/r/${regionCode}/cases/${created.id}`
          : `/cases/${created.id}`,
      );
    } catch (error: unknown) {
      // No optimistic case and no retry loop: one explicit mutation, verbatim
      // server message.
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

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-900/45 p-4 backdrop-blur-[2px] sm:p-8"
      role="presentation"
      onMouseDown={(pointerEvent) => {
        if (pointerEvent.target === pointerEvent.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="quick-open-title"
        className="animate-panel-in w-full max-w-lg overscroll-contain rounded-lg border border-slate-200 bg-white shadow-xl"
        onKeyDown={(keyEvent) => {
          if (keyEvent.key === 'Escape') {
            keyEvent.stopPropagation();
            onClose();
            return;
          }
          if (keyEvent.key !== 'Tab') return;
          // Keep keyboard focus inside the dialog while it is open.
          const focusable = Array.from(
            keyEvent.currentTarget.querySelectorAll<HTMLElement>(
              'button, input, select, textarea, a[href], [tabindex]:not([tabindex="-1"])',
            ),
          ).filter((element) => !element.hasAttribute('disabled'));
          if (focusable.length === 0) return;
          const first = focusable[0]!;
          const last = focusable[focusable.length - 1]!;
          if (keyEvent.shiftKey && document.activeElement === first) {
            keyEvent.preventDefault();
            last.focus();
          } else if (!keyEvent.shiftKey && document.activeElement === last) {
            keyEvent.preventDefault();
            first.focus();
          }
        }}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <div>
            <div className="flex flex-wrap items-center gap-1.5">
              <h2
                id="quick-open-title"
                className="text-sm font-semibold tracking-tight text-slate-900"
              >
                Open a manual case from this event
              </h2>
              <HelpTip label="Open a manual case">
                The event is linked as official context only. This action does not
                set priority, eligibility or compliance, and it does not start a
                scoring or approval path.
              </HelpTip>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close dialog"
            className="rounded p-1 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          >
            <CloseIcon />
          </button>
        </div>

        <div className="px-4 py-4">
          <p className="mb-3 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-700">
            <span className="block font-medium text-slate-900">
              {event.headline}
            </span>
            <span className="mt-0.5 block text-[11px] text-slate-500">
              {event.alertType}
              {event.globalOverlay
                ? ' · global disaster overlay (unassigned)'
                : ''}
            </span>
          </p>

          {replay ? (
            <p
              role="status"
              className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs leading-relaxed text-amber-950"
            >
              Manual cases are LIVE only. This REPLAY view cannot create a case;
              switch to LIVE to open one.
            </p>
          ) : (
            <form
              noValidate
              className="space-y-3"
              onSubmit={(formEvent) => {
                formEvent.preventDefault();
                void submit();
              }}
            >
              <div>
                <label
                  htmlFor="quick-open-region"
                  className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
                >
                  Region <span aria-hidden="true">*</span>
                </label>
                {lockedRegionId ? (
                  <>
                    <input
                      id="quick-open-region"
                      readOnly
                      aria-readonly="true"
                      aria-required="true"
                      value={
                        lockedRegionLabel ??
                        (lockedRegionOutsideScope
                          ? 'Assigned region is outside your scope'
                          : 'Assigned region (name not in the permitted list)')
                      }
                      aria-invalid={lockedRegionOutsideScope}
                      className="mt-1 w-full rounded-md border border-slate-300 bg-slate-100 px-2 py-1.5 text-sm text-slate-800"
                    />
                    <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                      Assigned to this event; the region cannot be changed here.
                    </p>
                    {lockedRegionOutsideScope ? (
                      <p
                        role="alert"
                        className="mt-1 text-[11px] leading-relaxed text-red-800"
                      >
                        This event belongs to a region outside your scope; open
                        a case from a region you can access.
                      </p>
                    ) : null}
                  </>
                ) : (
                  <>
                    <select
                      id="quick-open-region"
                      required
                      aria-required="true"
                      value={regionChoice}
                      onChange={(changeEvent) =>
                        setRegionChoice(changeEvent.target.value)
                      }
                      className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-800 shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                    >
                      <option value="">Select a region…</option>
                      {regions.kind === 'loading' || regions.kind === 'idle' ? (
                        <option value="" disabled>
                          Permitted regions are loading…
                        </option>
                      ) : null}
                      {regionOptions.map((region) => (
                        <option key={region.id} value={region.id}>
                          {region.code} — {region.name}
                        </option>
                      ))}
                    </select>
                    <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                      This event is not assigned to a region. Choose one of your
                      permitted regions; no default is assumed.
                    </p>
                    {regions.kind === 'ready' && regionOptions.length === 0 ? (
                      <p
                        role="status"
                        className="mt-1 text-[11px] leading-relaxed text-amber-900"
                      >
                        No permitted regions were returned, so no case can be
                        opened from this screen.
                      </p>
                    ) : null}
                    {regions.kind === 'error' ? (
                      <p
                        role="alert"
                        className="mt-1 text-[11px] leading-relaxed text-red-800"
                      >
                        Region list UNKNOWN: {regions.message} A case cannot be
                        opened without an explicit, permitted region.
                      </p>
                    ) : null}
                    {submitted && regionInvalid && !regionLookupUnavailable ? (
                      <p className="mt-1 text-[11px] font-medium text-red-800">
                        Select a region for this case.
                      </p>
                    ) : null}
                  </>
                )}
              </div>

              <div>
                <label
                  htmlFor="quick-open-reason"
                  className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
                >
                  Reason <span aria-hidden="true">*</span>
                </label>
                <textarea
                  id="quick-open-reason"
                  ref={reasonRef}
                  rows={3}
                  value={reason}
                  aria-required="true"
                  aria-invalid={submitted && reasonInvalid}
                  aria-describedby="quick-open-reason-hint"
                  onChange={(changeEvent) => setReason(changeEvent.target.value)}
                  className="mt-1 w-full resize-y rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-800 shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                />
                <p
                  id="quick-open-reason-hint"
                  className="mt-1 text-[11px] leading-relaxed text-slate-500"
                >
                  At least {MIN_REASON_LENGTH} non-blank characters. Prefilled
                  from the event and editable; the server stores the submitted
                  text verbatim.
                </p>
                {submitted && reasonInvalid ? (
                  <p className="mt-1 text-[11px] font-medium text-red-800">
                    Enter a reason of at least {MIN_REASON_LENGTH} non-blank
                    characters.
                  </p>
                ) : null}
              </div>

              {failure ? (
                <div
                  role="alert"
                  className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-xs leading-relaxed text-red-900"
                >
                  <span className="block">{failure.message}</span>
                  <span className="mt-0.5 block text-[10px] text-red-800">
                    {failure.status ? `HTTP ${failure.status} · ` : ''}
                    {failure.code ?? 'request refused'}
                    {failure.requestId
                      ? ` · request ${failure.requestId}`
                      : ''}
                  </span>
                </div>
              ) : null}

              <div className="flex flex-wrap justify-end gap-2">
                <Button
                  type="button"
                  variant="secondary"
                  onClick={onClose}
                  disabled={submitting}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  isLoading={submitting}
                  disabled={lockedRegionOutsideScope}
                >
                  Open case
                </Button>
              </div>
            </form>
          )}

          {replay ? (
            <div className="mt-3 flex justify-end">
              <Button type="button" variant="secondary" onClick={onClose}>
                Close
              </Button>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
