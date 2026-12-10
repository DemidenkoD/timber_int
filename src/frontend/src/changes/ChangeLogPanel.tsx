import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from 'react';
import { serializeJson } from '@/admin/format';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { CloseIcon } from '@/components/ui/icons';
import { ModeBadge } from '@/components/ui/ModeBadges';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PartialState,
} from '@/components/states';
import type { Mode } from '@/lib/api';
import {
  dateTimeLocalToIso,
  isAbort,
  toFailure,
  type LoadFailure,
} from '@/cases/format';
import { fetchChanges } from '@/changes/client';
import {
  SECTION_ENTITY_TYPE,
  actorLabel,
  changeFailureCopy,
  entityLabel,
  formatUtcAndLocal,
  sectionLabel,
} from '@/changes/model';
import type {
  ChangeListResponse,
  ChangeRow,
  ChangeSection,
} from '@/changes/types';

const PAGE_LIMIT = 25;

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

interface AppliedFilters {
  action: string;
  since: string;
  until: string;
}

const EMPTY_FILTERS: AppliedFilters = { action: '', since: '', until: '' };

interface PageMeta {
  /** Mode this page was requested for; rows are never presented under another. */
  requestedMode: Mode;
  responseMode: Mode;
  generatedAt: string;
  count: number;
  parsedCount: number;
  nextOffset: number | null;
  pageCount: number;
}

function metaFrom(
  page: ChangeListResponse,
  requestedMode: Mode,
  pageCount: number,
): PageMeta {
  return {
    requestedMode,
    responseMode: page.mode,
    generatedAt: page.generated_at,
    count: page.count,
    parsedCount: page.items.length,
    nextOffset: page.next_offset,
    pageCount,
  };
}

export interface ChangeLogPanelProps {
  section: ChangeSection;
  mode: Mode;
  onClose: () => void;
}

/**
 * One scrollable side sheet per section (specs/08 §4.11, D-94, AC-32).
 *
 * The server is the authorization: this component never decides whether the
 * caller may read — it fetches and renders a 403 as a permission result. Rows
 * are the stored audit payload rendered read-only, newest first as returned;
 * the client never reconstructs history from current state or merges events.
 */
export function ChangeLogPanel({
  section,
  mode,
  onClose,
}: ChangeLogPanelProps) {
  const titleId = useId();
  const descriptionId = useId();
  const dialogRef = useRef<HTMLElement | null>(null);
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const requestSeq = useRef(0);

  const [widened, setWidened] = useState(false);
  const [draft, setDraft] = useState<AppliedFilters>({ ...EMPTY_FILTERS });
  const [applied, setApplied] = useState<AppliedFilters>({ ...EMPTY_FILTERS });
  const [rows, setRows] = useState<ChangeRow[]>([]);
  const [meta, setMeta] = useState<PageMeta | null>(null);
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const [failure, setFailure] = useState<LoadFailure | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreFailure, setMoreFailure] = useState<LoadFailure | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const sinceIso = useMemo(
    () => dateTimeLocalToIso(applied.since),
    [applied.since],
  );
  const untilIso = useMemo(
    () => dateTimeLocalToIso(applied.until),
    [applied.until],
  );

  // Focus starts on Close and returns to the control that opened the panel.
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    closeRef.current?.focus();
    return () => {
      previous?.focus?.();
    };
  }, []);

  // One scroll region: lock the page behind the sheet instead of trapping a
  // second scrollbar inside it.
  useEffect(() => {
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = previousOverflow;
    };
  }, []);

  useEffect(() => {
    const seq = ++requestSeq.current;
    const controller = new AbortController();
    let cancelled = false;

    setStatus('loading');
    setFailure(null);
    setRows([]);
    setMeta(null);
    setMoreFailure(null);
    setLoadingMore(false);

    fetchChanges(
      {
        mode,
        entityType: widened ? undefined : SECTION_ENTITY_TYPE[section],
        action: applied.action.trim() || undefined,
        since: sinceIso,
        until: untilIso,
        limit: PAGE_LIMIT,
        offset: 0,
      },
      { signal: controller.signal },
    )
      .then((page) => {
        if (cancelled || seq !== requestSeq.current) return;
        setRows(page.items);
        setMeta(metaFrom(page, mode, 1));
        setStatus('ready');
      })
      .catch((error: unknown) => {
        if (cancelled || seq !== requestSeq.current || isAbort(error)) return;
        setFailure(toFailure(error));
        setStatus('error');
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [applied, mode, reloadKey, section, sinceIso, untilIso, widened]);

  const loadMore = async () => {
    if (!meta || meta.nextOffset === null || loadingMore) return;
    const nextOffset = meta.nextOffset;
    const seq = requestSeq.current;
    const nextPageCount = meta.pageCount + 1;

    setLoadingMore(true);
    setMoreFailure(null);
    try {
      const page = await fetchChanges({
        mode,
        entityType: widened ? undefined : SECTION_ENTITY_TYPE[section],
        action: applied.action.trim() || undefined,
        since: sinceIso,
        until: untilIso,
        limit: PAGE_LIMIT,
        offset: nextOffset,
      });
      if (seq !== requestSeq.current) return;
      setRows((previous) => [...previous, ...page.items]);
      setMeta(metaFrom(page, mode, nextPageCount));
    } catch (error: unknown) {
      if (seq !== requestSeq.current || isAbort(error)) return;
      setMoreFailure(toFailure(error));
    } finally {
      if (seq === requestSeq.current) setLoadingMore(false);
    }
  };

  const applyFilters = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    beginLoad();
    setApplied({ ...draft });
  };

  const resetFilters = () => {
    beginLoad();
    setDraft({ ...EMPTY_FILTERS });
    setApplied({ ...EMPTY_FILTERS });
    setWidened(false);
  };

  const retry = () => {
    beginLoad();
    setReloadKey((value) => value + 1);
  };

  const changeWidened = (next: boolean) => {
    beginLoad();
    setWidened(next);
  };

  function beginLoad() {
    setStatus('loading');
    setRows([]);
    setMeta(null);
    setFailure(null);
    setMoreFailure(null);
    setLoadingMore(false);
  }

  const onDialogKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key === 'Escape') {
      event.stopPropagation();
      onClose();
      return;
    }
    if (event.key !== 'Tab') return;
    const focusable = Array.from(
      dialogRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR) ?? [],
    );
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (!first || !last) return;
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };

  const failureCopy = failure ? changeFailureCopy(failure, mode) : null;
  const permissionDenied = failure?.status === 403;
  const validationRejected = failure?.status === 422;
  const namespaceMismatch = meta !== null && meta.responseMode !== mode;
  const activePage =
    status === 'ready' && meta !== null && meta.requestedMode === mode
      ? meta
      : null;
  const extraFilters =
    applied.action.trim().length > 0 ||
    applied.since.length > 0 ||
    applied.until.length > 0;
  const entityType = SECTION_ENTITY_TYPE[section];
  const scopePhrase = widened
    ? 'the filter is widened to all audited domain changes (no entity_type filter)'
    : `the section filter is on (entity_type=${entityType})`;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/45 backdrop-blur-[2px]"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
        aria-busy={status === 'loading' || undefined}
        data-testid="change-log-panel"
        className="flex h-full w-full max-w-3xl flex-col border-l border-slate-200 bg-white shadow-xl"
        onKeyDown={onDialogKeyDown}
      >
        <div className="shrink-0 border-b border-slate-200 bg-white px-5 py-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                Read-only audit stream · ADMIN / MANAGER · global scope
              </p>
              <h2
                id={titleId}
                className="mt-0.5 text-lg font-semibold tracking-tight text-slate-950"
              >
                {sectionLabel(section)} change log
              </h2>
              <p
                id={descriptionId}
                className="mt-0.5 max-w-prose text-xs leading-relaxed text-slate-600"
              >
                {section === 'case'
                  ? 'One row per audited case change: creation, transitions, field changes, species lines, award, notes, communications, evidence and compliance actions.'
                  : 'One row per audited stockpile change: desired edits, movements and reversals.'}{' '}
                The list is global, newest first, and never reconstructed from
                current state. Authentication and session events are excluded by
                the server.
              </p>
            </div>
            <button
              ref={closeRef}
              type="button"
              onClick={onClose}
              aria-label="Close change log"
              className="rounded p-1 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            >
              <CloseIcon />
            </button>
          </div>

          <div className="mt-2 flex flex-wrap items-center gap-2">
            <ModeBadge mode={mode} />
            <span className="text-[11px] text-slate-500">
              {mode} namespace
            </span>
            <Badge
              tone={widened ? 'warning' : 'info'}
              title={
                widened
                  ? 'No entity_type filter: every audited domain change is listed.'
                  : `Only rows with entity_type=${entityType} are requested.`
              }
            >
              {widened
                ? 'Widened: all audited domain changes'
                : `Section filter: ${entityType} entities`}
            </Badge>
            {activePage?.generatedAt ? (
              <span className="text-[11px] text-slate-500">
                Generated{' '}
                <code className="font-mono">
                  {formatUtcAndLocal(activePage.generatedAt).utc}
                </code>
              </span>
            ) : null}
          </div>
        </div>

        <div className="shrink-0 border-b border-slate-200 bg-slate-50/70 px-5 py-3">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <label className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                checked={widened}
                onChange={(event) => changeWidened(event.target.checked)}
                className="h-3.5 w-3.5 rounded border-slate-300 text-brand-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
              />
              Widen to all audited domain changes
            </label>
            <p className="text-[11px] text-slate-500" role="status">
              {widened
                ? 'The entity_type filter is removed: this panel now lists every audited domain change.'
                : `Only ${entityType} entities are requested (entity_type=${entityType}).`}
            </p>
          </div>

          <form
            className="mt-2 grid gap-2 sm:grid-cols-[1.1fr_1fr_1fr_auto]"
            onSubmit={applyFilters}
            aria-label="Change log filters"
          >
            <label className="text-[11px] font-medium text-slate-700">
              Action
              <input
                value={draft.action}
                onChange={(event) =>
                  setDraft({ ...draft, action: event.target.value })
                }
                placeholder="e.g. stock.consumed"
                autoComplete="off"
                className="mt-0.5 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 font-mono text-xs text-slate-900 shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
              />
            </label>
            <label className="text-[11px] font-medium text-slate-700">
              Since (UTC local input)
              <input
                type="datetime-local"
                value={draft.since}
                onChange={(event) =>
                  setDraft({ ...draft, since: event.target.value })
                }
                className="mt-0.5 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-900 shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
              />
            </label>
            <label className="text-[11px] font-medium text-slate-700">
              Until (exclusive)
              <input
                type="datetime-local"
                value={draft.until}
                onChange={(event) =>
                  setDraft({ ...draft, until: event.target.value })
                }
                className="mt-0.5 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-900 shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
              />
            </label>
            <div className="flex items-end gap-2">
              <Button
                type="submit"
                size="sm"
                variant="secondary"
                isLoading={status === 'loading'}
              >
                Apply filters
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={resetFilters}
              >
                Reset
              </Button>
            </div>
          </form>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 py-4">
          {status === 'loading' || (meta !== null && meta.requestedMode !== mode) ? (
            <LoadingState label="change log" />
          ) : status === 'error' && failure && failureCopy ? (
            permissionDenied ? (
              <div
                role="alert"
                data-testid="change-log-forbidden"
                className="rounded-lg border border-red-200 bg-red-50/60 px-4 py-4"
              >
                <h3 className="text-sm font-semibold text-red-900">
                  {failureCopy.title}
                </h3>
                <p className="mt-1 text-sm leading-relaxed text-red-900">
                  {failureCopy.message}
                </p>
                <p className="mt-2 text-xs leading-relaxed text-red-800">
                  The server refused this read before resolving any row. This is
                  a permission result, not an empty log: no rows are shown and
                  the log is not claimed to have no changes. Hiding the Change
                  log button is convenience only — the server is the
                  authorization.
                </p>
                {failure.requestId ? (
                  <p className="mt-2 text-xs text-slate-600">
                    Request ID:{' '}
                    <code className="rounded bg-white px-1.5 py-0.5 font-mono text-[11px] text-slate-800">
                      {failure.requestId}
                    </code>
                  </p>
                ) : null}
              </div>
            ) : validationRejected ? (
              <div className="space-y-3">
                <ErrorState
                  title={failureCopy.title}
                  message={failureCopy.message}
                  requestId={failure.requestId}
                />
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={resetFilters}
                >
                  Clear action and time filters
                </Button>
              </div>
            ) : (
              <ErrorState
                title={failureCopy.title}
                message={failureCopy.message}
                requestId={failure.requestId}
                onRetry={retry}
              />
            )
          ) : namespaceMismatch && meta ? (
            <ErrorState
              title="Namespace mismatch"
              message={`The ${mode} request returned ${meta.responseMode} rows. LIVE and REPLAY are never mixed, so no rows are shown. Reopen the panel in the ${meta.responseMode} namespace.`}
            />
          ) : rows.length === 0 ? (
            <EmptyState
              title="No changes recorded"
              description={`The server returned zero changes in the ${mode} namespace with ${scopePhrase}.${
                extraFilters
                  ? ' Action/time filters are also applied.'
                  : ''
              } An empty page is not evidence that no action occurred and is not an all-clear.`}
            />
          ) : (
            <div className="space-y-3">
              {activePage && activePage.count !== activePage.parsedCount ? (
                <PartialState
                  title="Response count does not match the parsed rows"
                  description={`The API reported ${activePage.count} row(s) in this page but ${activePage.parsedCount} could be rendered. Only the parsed rows are shown; this page is PARTIAL, not complete.`}
                />
              ) : null}

              <p
                role="status"
                data-testid="change-log-count"
                className="text-xs text-slate-700"
              >
                <span className="font-semibold">
                  {activePage?.count ?? rows.length} row
                  {(activePage?.count ?? rows.length) === 1 ? '' : 's'} in this
                  page
                </span>{' '}
                · {activePage?.pageCount ?? 1} page
                {(activePage?.pageCount ?? 1) === 1 ? '' : 's'} loaded,{' '}
                {rows.length} row{rows.length === 1 ? '' : 's'} loaded. The count
                is this page's row count, not the total in the log.
              </p>

              <ol className="space-y-2" aria-label="Change log rows">
                {rows.map((row) => (
                  <ChangeRowItem key={row.id} row={row} />
                ))}
              </ol>

              {moreFailure ? (
                <div
                  role="alert"
                  className="rounded-md border border-red-200 bg-red-50/70 px-3 py-2.5 text-xs text-red-900"
                >
                  <p className="font-semibold">
                    The next page could not be loaded.
                  </p>
                  <p className="mt-0.5">{moreFailure.message}</p>
                  {moreFailure.requestId ? (
                    <p className="mt-0.5 text-slate-600">
                      Request ID:{' '}
                      <code className="font-mono">{moreFailure.requestId}</code>
                    </p>
                  ) : null}
                  <Button
                    className="mt-2"
                    size="sm"
                    variant="secondary"
                    onClick={() => void loadMore()}
                  >
                    Try again
                  </Button>
                </div>
              ) : null}

              {activePage?.nextOffset !== null && activePage?.nextOffset !== undefined ? (
                <div className="flex flex-wrap items-center gap-3 border-t border-slate-200 pt-3">
                  <Button
                    size="sm"
                    variant="secondary"
                    isLoading={loadingMore}
                    onClick={() => void loadMore()}
                  >
                    Load more
                  </Button>
                  <p role="status" className="text-[11px] text-slate-500">
                    More changes may exist — next offset{' '}
                    <code className="font-mono">{activePage.nextOffset}</code>.
                  </p>
                </div>
              ) : (
                <p
                  role="status"
                  data-testid="change-log-end"
                  className="border-t border-slate-200 pt-3 text-[11px] text-slate-500"
                >
                  End of the log — the server reported no further pages.
                </p>
              )}

              <p className="border-t border-slate-200 pt-2 text-[11px] leading-relaxed text-slate-500">
                Read-only: there is no edit, delete, row retry or export action.
                Every row is one recorded event; events are never merged.
              </p>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

function ChangeRowItem({ row }: { row: ChangeRow }) {
  const { utc, local } = formatUtcAndLocal(row.created_at);
  return (
    <li
      data-testid="change-row"
      className="rounded-lg border border-slate-200 bg-white p-3"
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span
          className="font-mono text-xs font-semibold text-slate-900"
          title="Audited action"
        >
          {row.action}
        </span>
        <Badge tone={row.mode === 'LIVE' ? 'success' : 'warning'}>
          {row.mode}
        </Badge>
        <span
          className="font-mono text-[11px] text-slate-600"
          data-testid="change-entity"
          title={
            row.entity.id ?? 'No entity id was recorded for this change.'
          }
        >
          {entityLabel(row.entity)}
        </span>
        <span
          className="ml-auto text-xs font-medium text-slate-900"
          data-testid="change-actor"
          title={`Actor type ${row.actor.type}${
            row.actor.id ? ` · id ${row.actor.id}` : ''
          }`}
        >
          {actorLabel(row.actor)}
        </span>
      </div>

      <p className="mt-1 text-[11px] text-slate-600">
        <time dateTime={row.created_at} title="UTC">
          {utc}
        </time>
        <span className="text-slate-400"> · </span>
        <span title="Rendered in your browser's local time zone">
          local{' '}
          <time dateTime={row.created_at}>{local}</time>
        </span>
      </p>

      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        <Snapshot title="Before" value={row.before} testId="change-before" />
        <Snapshot title="After" value={row.after} testId="change-after" />
      </div>
    </li>
  );
}

function Snapshot({
  title,
  value,
  testId,
}: {
  title: string;
  value: unknown;
  testId: string;
}) {
  const missing = value === null || value === undefined;
  return (
    <div data-testid={testId}>
      <h4 className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
        {title}
      </h4>
      {missing ? (
        <p
          className="mt-0.5 text-[11px] italic text-slate-500"
          title="The audit row recorded no snapshot on this side; this is not an empty object."
        >
          — no snapshot recorded
        </p>
      ) : (
        <pre className="mt-0.5 whitespace-pre-wrap break-words rounded border border-slate-200 bg-slate-50/70 p-2 font-mono text-[11px] leading-relaxed text-slate-800">
          {serializeJson(value)}
        </pre>
      )}
    </div>
  );
}
