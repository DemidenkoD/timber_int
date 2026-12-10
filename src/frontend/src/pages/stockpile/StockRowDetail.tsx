import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from 'react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { CloseIcon, RefreshIcon } from '@/components/ui/icons';
import { LoadingState, EmptyState, ErrorState } from '@/components/states';
import { formatDateTime } from '@/lib/format';
import type { Mode } from '@/lib/api';
import type { StockMovement, StockpileRow } from '@/lib/apiStockpile';
import {
  createStockMovement,
  fetchStockMovements,
  isInsufficientStockError,
} from '@/lib/apiStockpile';
import {
  MAX_REASON_LENGTH,
  formatM3,
  formatToAcquire,
  isAbort,
  noteProblem,
  parsePositiveM3,
  reasonProblem,
  roundM3,
  toAcquireTitle,
  toStockFailure,
  type StockFailure,
} from '@/pages/stockpile/model';

const HISTORY_PAGE_SIZE = 50;

type HistoryState =
  | { kind: 'loading' }
  | {
      kind: 'loaded';
      items: StockMovement[];
      nextOffset: number | null;
    }
  | { kind: 'error'; failure: StockFailure };

interface InsufficientStock {
  message: string;
  requestId?: string;
  requested: number;
  available: number | null;
}

interface StockRowDetailProps {
  row: StockpileRow;
  mode: Mode;
  /** ADMIN/MANAGER only: movement history and the use-stock form. */
  canWrite: boolean;
  onClose: () => void;
  /**
   * Re-read the global stock list and return this row. Returns null when the
   * re-read fails; the caller's notice explains that the write may still have
   * succeeded.
   */
  onChanged: () => Promise<StockpileRow | null>;
}

function Quantity({
  label,
  children,
  title,
}: {
  label: string;
  children: ReactNode;
  title?: string;
}) {
  return (
    <div className="rounded-md border border-slate-200 bg-slate-50/70 px-2.5 py-2">
      <dt className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
        {label}
      </dt>
      <dd className="mt-0.5 text-sm font-semibold text-slate-900" title={title}>
        {children}
      </dd>
    </div>
  );
}

/**
 * Stockpile row detail (specs/08 §4.8, D-89/D-90).
 *
 * Every role sees the server quantities. Only ADMIN/MANAGER see the use-stock
 * form and the append-only movement history; the server enforces both gates.
 * A movement is never edited or deleted. A mistake is corrected by one
 * opposite `CORRECTION` movement with a reason, and a `409 INSUFFICIENT_STOCK`
 * hides the submit control until the operator changes the quantity or re-reads
 * the row — no blind retry.
 */
export function StockRowDetail({
  row,
  mode,
  canWrite,
  onClose,
  onChanged,
}: StockRowDetailProps) {
  const titleId = useId();
  const descriptionId = useId();
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const rowRefs = useRef(new Map<string, HTMLLIElement>());

  const [history, setHistory] = useState<HistoryState>({ kind: 'loading' });
  const [historyReloadKey, setHistoryReloadKey] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreFailure, setMoreFailure] = useState<string | null>(null);

  const [amount, setAmount] = useState('');
  const [reason, setReason] = useState('');
  const [note, setNote] = useState('');
  const [submitAttempted, setSubmitAttempted] = useState(false);
  const [movementPending, setMovementPending] = useState(false);
  const [movementFailure, setMovementFailure] = useState<StockFailure | null>(null);
  const [movementNotice, setMovementNotice] = useState('');
  const [conflict, setConflict] = useState<InsufficientStock | null>(null);

  const [correctingId, setCorrectingId] = useState<string | null>(null);
  const [correctionReason, setCorrectionReason] = useState('');
  const [correctionAttempted, setCorrectionAttempted] = useState(false);
  const [correctionPending, setCorrectionPending] = useState(false);
  const [correctionFailure, setCorrectionFailure] = useState<StockFailure | null>(null);
  const [correctionNotice, setCorrectionNotice] = useState('');

  const loadHistory = useCallback(
    async (offset: number, append: boolean) => {
      if (!canWrite) return;
      if (append) {
        setLoadingMore(true);
        setMoreFailure(null);
      } else {
        setHistory({ kind: 'loading' });
      }
      try {
        const page = await fetchStockMovements(row.id, {
          mode,
          limit: HISTORY_PAGE_SIZE,
          offset,
        });
        setHistory((previous) => {
          if (!append || previous.kind !== 'loaded') {
            return {
              kind: 'loaded',
              items: page.items,
              nextOffset: page.next_offset,
            };
          }
          return {
            kind: 'loaded',
            items: [...previous.items, ...page.items],
            nextOffset: page.next_offset,
          };
        });
      } catch (error: unknown) {
        if (isAbort(error)) return;
        const failure = toStockFailure(error);
        if (append) {
          setMoreFailure(failure.message);
        } else {
          setHistory({ kind: 'error', failure });
        }
      } finally {
        if (append) setLoadingMore(false);
      }
    },
    [canWrite, mode, row.id],
  );

  useEffect(() => {
    if (!canWrite) return;
    void loadHistory(0, false);
  }, [canWrite, loadHistory, historyReloadKey]);

  // Focus starts on Close and returns to the triggering control on unmount.
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    closeRef.current?.focus();
    return () => {
      previous?.focus?.();
    };
  }, []);

  const amountParsed = parsePositiveM3(amount);
  const amountValue = amountParsed.ok ? amountParsed.value : null;
  const resulting = amountValue === null ? null : roundM3(row.in_stock_m3 - amountValue);
  const belowFloor = amountValue !== null && amountValue > row.in_stock_m3;
  const reasonFailure = reasonProblem(reason);
  const noteFailure = noteProblem(note);

  const amountFailure = submitAttempted && !amountParsed.ok ? amountParsed.message : null;
  const showBelowFloor = !belowFloor
    ? null
    : `Available to use: ${formatM3(row.in_stock_m3)}. The stock floor is 0 m³, so this quantity is refused.`;
  const showReasonFailure = submitAttempted ? reasonFailure : null;
  const showNoteFailure = noteFailure;

  const onDialogKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape') {
      event.stopPropagation();
      onClose();
      return;
    }
    if (event.key !== 'Tab') return;
    const focusable = Array.from(
      event.currentTarget.querySelectorAll<HTMLElement>(
        'button, input, select, textarea, a[href], [tabindex]:not([tabindex="-1"])',
      ),
    ).filter(
      (element) => !element.hasAttribute('disabled') && !element.closest('[aria-hidden="true"]'),
    );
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
  };

  const submitUse = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSubmitAttempted(true);
    setMovementNotice('');
    setMovementFailure(null);
    if (!amountParsed.ok || belowFloor || reasonFailure || noteFailure) return;

    setMovementPending(true);
    try {
      await createStockMovement(
        row.id,
        {
          quantity_m3: -amountParsed.value,
          kind: 'PRODUCTION_USE',
          reason: reason.trim(),
          ...(note.trim().length > 0 ? { note: note.trim() } : {}),
        },
        mode,
      );
      setMovementNotice(
        `Recorded ${formatM3(amountParsed.value)} of production use. The server re-derived in stock.`,
      );
      setAmount('');
      setReason('');
      setNote('');
      setSubmitAttempted(false);
      setConflict(null);
      const fresh = await onChanged();
      setHistoryReloadKey((value) => value + 1);
      if (fresh === null) {
        setMovementFailure({
          message:
            'The movement was recorded, but the stock row could not be re-read. The table figures may be stale until the next read.',
        });
      }
    } catch (error: unknown) {
      if (isInsufficientStockError(error)) {
        const fresh = await onChanged();
        setConflict({
          message: error.message,
          requestId: error.requestId,
          requested: amountParsed.value,
          available: fresh?.in_stock_m3 ?? null,
        });
        setHistoryReloadKey((value) => value + 1);
      } else {
        setMovementFailure(toStockFailure(error));
      }
    } finally {
      setMovementPending(false);
    }
  };

  const reReadConflict = async () => {
    const fresh = await onChanged();
    setConflict((current) =>
      current === null
        ? current
        : { ...current, available: fresh?.in_stock_m3 ?? current.available },
    );
    setHistoryReloadKey((value) => value + 1);
  };

  const submitCorrection = async (
    event: FormEvent<HTMLFormElement>,
    movement: StockMovement,
  ) => {
    event.preventDefault();
    setCorrectionAttempted(true);
    setCorrectionNotice('');
    setCorrectionFailure(null);
    const failure = reasonProblem(correctionReason);
    if (failure) return;

    setCorrectionPending(true);
    try {
      await createStockMovement(
        row.id,
        {
          quantity_m3: Math.abs(movement.quantity_m3),
          kind: 'CORRECTION',
          reason: correctionReason.trim(),
          reversal_of_id: movement.id,
        },
        mode,
      );
      setCorrectionNotice(`Correction recorded for movement ${movement.id}.`);
      setCorrectingId(null);
      setCorrectionReason('');
      setCorrectionAttempted(false);
      const fresh = await onChanged();
      setHistoryReloadKey((value) => value + 1);
      if (fresh === null) {
        setCorrectionFailure({
          message:
            'The correction was recorded, but the stock row could not be re-read. The table figures may be stale until the next read.',
        });
      }
    } catch (error: unknown) {
      const failure = toStockFailure(error);
      setCorrectionFailure(failure);
      // A 409 MOVEMENT_ALREADY_REVERSED means another page holds the reversal;
      // re-read rather than retry.
      setHistoryReloadKey((value) => value + 1);
    } finally {
      setCorrectionPending(false);
    }
  };

  const focusMovement = (movementId: string) => {
    const element = rowRefs.current.get(movementId);
    if (!element) return;
    element.focus();
    element.scrollIntoView?.({ block: 'nearest' });
  };

  const historyItems = history.kind === 'loaded' ? history.items : [];
  const reversedIds = new Set(
    historyItems
      .map((movement) => movement.reversal_of_id)
      .filter((id): id is string => id !== null),
  );
  const reversedBy = new Map<string, string>();
  for (const movement of historyItems) {
    if (movement.reversal_of_id) reversedBy.set(movement.reversal_of_id, movement.id);
  }

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/45 backdrop-blur-[2px]"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
        className="h-full w-full max-w-2xl overflow-y-auto border-l border-slate-200 bg-white shadow-xl"
        onKeyDown={onDialogKeyDown}
      >
        <div className="sticky top-0 z-10 flex items-start justify-between gap-3 border-b border-slate-200 bg-white px-5 py-4">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
              Global stockpile · row detail
            </p>
            <h2 id={titleId} className="mt-0.5 text-lg font-semibold tracking-tight text-slate-950">
              {row.species.scientific_name}
            </h2>
            <p id={descriptionId} className="mt-0.5 text-xs leading-relaxed text-slate-600">
              {row.species.common_name ? `${row.species.common_name} · ` : ''}
              {row.species.code} · all quantities in m³, derived by the server at
              read time. This row is global: no region is attached.
            </p>
          </div>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label="Close stock detail"
            className="rounded p-1 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          >
            <CloseIcon />
          </button>
        </div>

        <div className="space-y-5 px-5 py-4">
          <section aria-label="Stock quantities">
            <dl className="grid grid-cols-2 gap-2 sm:grid-cols-5">
              <Quantity label="Desired">{formatM3(row.desired_m3)}</Quantity>
              <Quantity label="In stock">{formatM3(row.in_stock_m3)}</Quantity>
              <Quantity label="On the road">{formatM3(row.on_the_road_m3)}</Quantity>
              <Quantity label="Potential">{formatM3(row.potential_m3)}</Quantity>
              <Quantity
                label="To acquire"
                title={toAcquireTitle(row.to_acquire_m3)}
              >
                {formatToAcquire(row.to_acquire_m3)}
              </Quantity>
            </dl>
            <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
              In stock = CLOSED case acquired volume minus movements. On the road
              = IN_TRANSPORT expected volume. Potential = OPEN + IN_PROGRESS
              expected volume and is deliberately not subtracted. A negative to
              acquire is a surplus and is never clamped.
            </p>
          </section>

          {canWrite ? (
            <>
              <section
                aria-labelledby={`${titleId}-use-stock`}
                className="rounded-lg border border-slate-200 bg-slate-50/40 p-3.5"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h3
                    id={`${titleId}-use-stock`}
                    className="text-sm font-semibold text-slate-900"
                  >
                    Use stock
                  </h3>
                  <Badge tone="warning">ADMIN / MANAGER</Badge>
                </div>
                <p className="mt-1 text-xs leading-relaxed text-slate-600">
                  Records one production-use movement. The quantity is sent
                  negative, the movement is append-only, and a movement cannot
                  take in stock below zero.
                </p>

                <form
                  aria-label={`Use stock for ${row.species.scientific_name}`}
                  className="mt-3 space-y-3"
                  onSubmit={submitUse}
                  noValidate
                >
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div>
                      <label
                        htmlFor={`${titleId}-use-amount`}
                        className="block text-xs font-medium text-slate-700"
                      >
                        Quantity to use (m³)
                      </label>
                      <input
                        id={`${titleId}-use-amount`}
                        type="number"
                        inputMode="decimal"
                        min="0.001"
                        step="0.001"
                        value={amount}
                        onChange={(event) => {
                          setAmount(event.target.value);
                          setConflict(null);
                        }}
                        aria-invalid={Boolean(amountFailure || showBelowFloor)}
                        aria-describedby={`${titleId}-use-preview`}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                      />
                    </div>
                    <div className="sm:col-span-2">
                      <label
                        htmlFor={`${titleId}-use-reason`}
                        className="block text-xs font-medium text-slate-700"
                      >
                        Reason (3–500 characters)
                      </label>
                      <input
                        id={`${titleId}-use-reason`}
                        type="text"
                        maxLength={MAX_REASON_LENGTH}
                        value={reason}
                        onChange={(event) => setReason(event.target.value)}
                        aria-invalid={Boolean(showReasonFailure)}
                        aria-describedby={`${titleId}-use-reason-help`}
                        className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                      />
                      <p id={`${titleId}-use-reason-help`} className="mt-0.5 text-[11px] text-slate-500">
                        Required; stored on the immutable movement.
                      </p>
                    </div>
                  </div>

                  <div>
                    <label
                      htmlFor={`${titleId}-use-note`}
                      className="block text-xs font-medium text-slate-700"
                    >
                      Note (optional, up to 500 characters)
                    </label>
                    <input
                      id={`${titleId}-use-note`}
                      type="text"
                      maxLength={MAX_REASON_LENGTH}
                      value={note}
                      onChange={(event) => setNote(event.target.value)}
                      aria-invalid={Boolean(showNoteFailure)}
                      className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                    />
                    {showNoteFailure ? (
                      <p className="mt-0.5 text-[11px] text-red-700">{showNoteFailure}</p>
                    ) : null}
                  </div>

                  <p
                    id={`${titleId}-use-preview`}
                    className="rounded-md border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-700"
                    aria-live="polite"
                  >
                    {belowFloor && resulting !== null ? (
                      <span className="font-medium text-red-800">
                        This would take stock below zero by {formatM3(Math.abs(resulting))}.
                        {' '}
                        {showBelowFloor}
                      </span>
                    ) : resulting !== null ? (
                      <>
                        In stock after use: <strong>{formatM3(resulting)}</strong>
                        {' '}(from {formatM3(row.in_stock_m3)}; never clamped).
                      </>
                    ) : (
                      'Enter a positive quantity at 0.001 m³ precision to preview the resulting in-stock figure.'
                    )}
                  </p>

                  {amountFailure ? (
                    <p className="text-xs font-medium text-red-800" role="alert">
                      {amountFailure}
                    </p>
                  ) : null}
                  {showReasonFailure ? (
                    <p className="text-xs font-medium text-red-800" role="alert">
                      {showReasonFailure}
                    </p>
                  ) : null}

                  {movementFailure ? (
                    <div role="alert" className="rounded-md border border-red-200 bg-red-50/70 p-2.5 text-xs text-red-900">
                      <p className="font-medium">{movementFailure.message}</p>
                      {movementFailure.requestId ? (
                        <p className="mt-1 text-[11px] text-slate-600">
                          Request ID: <code>{movementFailure.requestId}</code>
                        </p>
                      ) : null}
                    </div>
                  ) : null}

                  {conflict ? (
                    <div
                      role="alert"
                      data-testid="insufficient-stock"
                      className="rounded-md border border-red-200 bg-red-50/70 p-2.5 text-xs text-red-900"
                    >
                      <p className="font-semibold">{conflict.message}</p>
                      <p className="mt-1">
                        Available in stock: <strong>{formatM3(conflict.available)}</strong>
                        {' '}· requested: {formatM3(conflict.requested)}
                        {conflict.available !== null ? (
                          <>
                            {' '}· shortfall: {formatM3(
                              roundM3(conflict.requested - conflict.available),
                            )}
                          </>
                        ) : null}
                      </p>
                      <p className="mt-1 leading-relaxed">
                        No movement was recorded. Adjust the quantity to continue;
                        a blind retry of the same request is not offered.
                      </p>
                      {conflict.requestId ? (
                        <p className="mt-1 text-[11px] text-slate-600">
                          Request ID: <code>{conflict.requestId}</code>
                        </p>
                      ) : null}
                      <Button
                        className="mt-2"
                        size="sm"
                        variant="secondary"
                        onClick={() => void reReadConflict()}
                        leadingIcon={<RefreshIcon />}
                      >
                        Re-read stock
                      </Button>
                    </div>
                  ) : (
                    <Button
                      type="submit"
                      size="sm"
                      isLoading={movementPending}
                      disabled={belowFloor || (submitAttempted && !amountParsed.ok)}
                    >
                      Confirm use
                    </Button>
                  )}

                  <p role="status" aria-live="polite" className="text-xs font-medium text-emerald-900">
                    {movementNotice}
                  </p>
                </form>
              </section>

              <section
                aria-labelledby={`${titleId}-history`}
                className="rounded-lg border border-slate-200 bg-white p-3.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 id={`${titleId}-history`} className="text-sm font-semibold text-slate-900">
                    Movement history
                  </h3>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setHistoryReloadKey((value) => value + 1)}
                    leadingIcon={<RefreshIcon />}
                  >
                    Refresh history
                  </Button>
                </div>
                <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                  Append-only, newest first. A correction is a separate opposite
                  movement; no movement can be edited or deleted.
                </p>

                {history.kind === 'loading' ? (
                  <LoadingState label="movement history" className="mt-3" />
                ) : history.kind === 'error' ? (
                  <ErrorState
                    className="mt-3"
                    title="Movement history could not be loaded"
                    message={history.failure.message}
                    requestId={history.failure.requestId}
                    onRetry={() => setHistoryReloadKey((value) => value + 1)}
                  />
                ) : history.items.length === 0 ? (
                  <EmptyState
                    className="mt-3"
                    title="No movements recorded"
                    description="No production use or correction has been recorded for this species in this namespace."
                  />
                ) : (
                  <>
                    <ol className="mt-3 space-y-2">
                      {history.items.map((movement) => {
                        const correctionId = reversedBy.get(movement.id);
                        return (
                          <li
                            key={movement.id}
                            ref={(element) => {
                              if (element) rowRefs.current.set(movement.id, element);
                              else rowRefs.current.delete(movement.id);
                            }}
                            id={`movement-${movement.id}`}
                            tabIndex={-1}
                            data-testid={`movement-${movement.id}`}
                            className="rounded-md border border-slate-200 bg-slate-50/50 px-3 py-2.5 text-xs text-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                          >
                            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                              <Badge tone={movement.kind === 'CORRECTION' ? 'warning' : 'neutral'}>
                                {movement.kind === 'PRODUCTION_USE' ? 'Production use' : 'Correction'}
                              </Badge>
                              <span className="font-mono text-sm font-semibold text-slate-950">
                                {formatM3(movement.quantity_m3)}
                              </span>
                              <span className="text-slate-500">
                                {formatDateTime(movement.created_at)}
                              </span>
                              <span className="text-slate-500">
                                · actor {movement.actor.username ?? 'SYSTEM'}{' '}
                                ({movement.actor.type})
                              </span>
                            </div>
                            <p className="mt-1 font-medium text-slate-800">{movement.reason}</p>
                            {movement.note ? (
                              <p className="mt-0.5 text-slate-600">Note: {movement.note}</p>
                            ) : null}
                            <p className="mt-0.5 font-mono text-[10px] text-slate-500">
                              {movement.id}
                            </p>
                            <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
                              {movement.reversal_of_id ? (
                                <button
                                  type="button"
                                  onClick={() => focusMovement(movement.reversal_of_id!)}
                                  className="font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                                >
                                  Reverses movement {movement.reversal_of_id}
                                </button>
                              ) : null}
                              {correctionId ? (
                                <button
                                  type="button"
                                  onClick={() => focusMovement(correctionId)}
                                  className="font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                                >
                                  Reversed by movement {correctionId}
                                </button>
                              ) : null}
                              {movement.kind === 'PRODUCTION_USE' && !reversedIds.has(movement.id) ? (
                                <Button
                                  size="sm"
                                  variant="secondary"
                                  aria-label={`Correct movement ${movement.id}`}
                                  onClick={() => {
                                    setCorrectingId(movement.id);
                                    setCorrectionReason('');
                                    setCorrectionAttempted(false);
                                    setCorrectionFailure(null);
                                  }}
                                >
                                  Correct movement {movement.id}
                                </Button>
                              ) : null}
                            </div>

                            {correctingId === movement.id ? (
                              <form
                                aria-label={`Correction for movement ${movement.id}`}
                                className="mt-2 space-y-2"
                                onSubmit={(event) => void submitCorrection(event, movement)}
                                noValidate
                              >
                                <p className="text-[11px] text-slate-600">
                                  A correction is exactly +{formatM3(Math.abs(movement.quantity_m3))}
                                  {' '}and links to this movement. It cannot be reversed.
                                </p>
                                <label
                                  htmlFor={`${titleId}-correction-${movement.id}`}
                                  className="block text-xs font-medium text-slate-700"
                                >
                                  Correction reason (3–500 characters)
                                </label>
                                <input
                                  id={`${titleId}-correction-${movement.id}`}
                                  type="text"
                                  maxLength={MAX_REASON_LENGTH}
                                  value={correctionReason}
                                  onChange={(event) => setCorrectionReason(event.target.value)}
                                  aria-invalid={correctionAttempted && Boolean(reasonProblem(correctionReason))}
                                  className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                                />
                                {correctionAttempted && reasonProblem(correctionReason) ? (
                                  <p className="text-[11px] font-medium text-red-800" role="alert">
                                    {reasonProblem(correctionReason)}
                                  </p>
                                ) : null}
                                {correctionFailure ? (
                                  <div role="alert" className="text-[11px] text-red-800">
                                    <p>{correctionFailure.message}</p>
                                    {correctionFailure.requestId ? (
                                      <p className="text-slate-600">
                                        Request ID: <code>{correctionFailure.requestId}</code>
                                      </p>
                                    ) : null}
                                  </div>
                                ) : null}
                                <div className="flex flex-wrap gap-2">
                                  <Button type="submit" size="sm" isLoading={correctionPending}>
                                    Confirm correction
                                  </Button>
                                  <Button
                                    type="button"
                                    size="sm"
                                    variant="ghost"
                                    onClick={() => setCorrectingId(null)}
                                  >
                                    Cancel correction
                                  </Button>
                                </div>
                              </form>
                            ) : null}
                          </li>
                        );
                      })}
                    </ol>

                    {moreFailure ? (
                      <p className="mt-2 text-xs font-medium text-red-800" role="alert">
                        {moreFailure}
                      </p>
                    ) : null}
                    {history.nextOffset !== null ? (
                      <Button
                        className="mt-3"
                        size="sm"
                        variant="secondary"
                        isLoading={loadingMore}
                        onClick={() => void loadHistory(history.nextOffset!, true)}
                      >
                        Load more movements
                      </Button>
                    ) : null}
                  </>
                )}

                <p role="status" aria-live="polite" className="mt-2 text-xs font-medium text-emerald-900">
                  {correctionNotice}
                </p>
              </section>
            </>
          ) : (
            <p className="rounded-md border border-dashed border-slate-300 bg-slate-50/60 px-3 py-2.5 text-xs leading-relaxed text-slate-600">
              A SPECIALIST sees the quantities only. Movement history and the
              use-stock action are available to ADMIN and MANAGER roles; the
              server enforces the same gate.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
