import {
  Fragment,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from 'react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Panel } from '@/components/ui/Panel';
import { EmptyState, ErrorState, LoadingState } from '@/components/states';
import {
  downloadCaseExportCsv,
  getAudit,
  getCaseExport,
  getRegions,
  type ActorType,
  type AuditPage,
  type AuditQuery,
  type AuditRow,
  type CaseMetricBuckets,
  type CaseMetricExport,
  type Mode,
  type RegionRecord,
} from '@/lib/api';
import {
  ForbiddenState,
  ModeSelect,
  NamespaceNote,
  UtcTime,
} from '@/admin/components';
import {
  ADMIN_INPUT_CLASS,
  ADMIN_LABEL_CLASS,
  csvExportFilename,
  dateInputToIso,
  dateTimeLocalToIso,
  describeError,
  formatCell,
  formatQuantity,
  serializeJson,
} from '@/admin/format';

/* ------------------------------------------------------------------------- *
 * Audit filters and paging (AUDIT-01, AC-09, AC-20)
 * ------------------------------------------------------------------------- */

interface AuditFilters {
  action: string;
  actorType: '' | ActorType;
  entityType: string;
  mode: Mode;
  since: string;
  until: string;
  limit: number;
}

const DEFAULT_FILTERS: AuditFilters = {
  action: '',
  actorType: '',
  entityType: '',
  mode: 'LIVE',
  since: '',
  until: '',
  limit: 50,
};

const PAGE_SIZES = [25, 50, 100, 200] as const;

function filtersToQuery(filters: AuditFilters, offset: number): AuditQuery {
  return {
    action: filters.action.trim() || undefined,
    actor_type: filters.actorType || undefined,
    entity_type: filters.entityType.trim() || undefined,
    mode: filters.mode,
    since: dateTimeLocalToIso(filters.since),
    until: dateTimeLocalToIso(filters.until),
    limit: filters.limit,
    offset,
  };
}

function ActorCell({ row }: { row: AuditRow }) {
  const label = row.actor_username ?? row.actor_type;
  return (
    <div>
      <span className="text-xs font-medium text-slate-900">{label}</span>
      {row.actor_id ? (
        <span className="mt-0.5 block break-all font-mono text-[10px] text-slate-500">
          {row.actor_id}
        </span>
      ) : null}
    </div>
  );
}

function JsonPayload({ title, value }: { title: string; value: unknown }) {
  return (
    <section aria-label={title}>
      <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
        {title}
      </h3>
      <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded border border-slate-200 bg-white p-2 font-mono text-[11px] leading-relaxed text-slate-800">
        {serializeJson(value)}
      </pre>
    </section>
  );
}

/**
 * `/admin/audit` (P1-15, P1-17).
 *
 * One namespace-scoped page at a time. `count` is the size of this page, not a
 * total, and `next_offset` is the only cursor: the UI never guesses an offset.
 * `before`/`after` are rendered as plain JSON text in a `<pre>` block.
 */
export function AdminAuditPage() {
  const [draft, setDraft] = useState<AuditFilters>(DEFAULT_FILTERS);
  const [applied, setApplied] = useState<AuditFilters>(DEFAULT_FILTERS);
  const [offset, setOffset] = useState(0);
  const [previousOffsets, setPreviousOffsets] = useState<number[]>([]);
  const [reloadKey, setReloadKey] = useState(0);
  const [data, setData] = useState<AuditPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    setData(null);

    getAudit(filtersToQuery(applied, offset))
      .then((payload) => {
        if (cancelled) return;
        setData(payload);
        setExpanded(new Set());
        setLoading(false);
      })
      .catch((failure: unknown) => {
        if (cancelled) return;
        setData(null);
        setError(failure);
        setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [applied, offset, reloadKey]);

  // Clear the previous page inside the same event as a filter, namespace or
  // page change so no frame renders old rows under the new badge (C-04, D-35).
  function beginLoad() {
    setData(null);
    setError(null);
    setExpanded(new Set());
    setLoading(true);
  }

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    beginLoad();
    // A fresh object forces the effect to refetch even when the values did not
    // change, so `beginLoad` can never leave the panel stuck on a skeleton.
    setApplied({ ...draft });
    setOffset(0);
    setPreviousOffsets([]);
  }

  function resetFilters() {
    beginLoad();
    setDraft({ ...DEFAULT_FILTERS });
    setApplied({ ...DEFAULT_FILTERS });
    setOffset(0);
    setPreviousOffsets([]);
  }

  function goNext() {
    const next = data?.next_offset;
    if (next === null || next === undefined) return;
    beginLoad();
    setPreviousOffsets((history) => [...history, offset]);
    setOffset(next);
  }

  function goPrevious() {
    const target = previousOffsets[previousOffsets.length - 1];
    if (target === undefined) return;
    beginLoad();
    setPreviousOffsets((history) => history.slice(0, -1));
    setOffset(target);
  }

  function toggleRow(id: string) {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const failure = error === null ? null : describeError(error);
  const forbidden = failure?.status === 403;

  return (
    <div className="space-y-4">
      <Panel
        id="audit-filters"
        title="Audit filters"
        help="Filters apply on submit. The audit read is namespaced: LIVE and REPLAY rows never appear together."
      >
        <form className="space-y-3" onSubmit={applyFilters}>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <label htmlFor="audit-action" className={ADMIN_LABEL_CLASS}>
              Action
              <input
                id="audit-action"
                className={ADMIN_INPUT_CLASS}
                value={draft.action}
                onChange={(event) =>
                  setDraft({ ...draft, action: event.target.value })
                }
                placeholder="e.g. case.created"
                autoComplete="off"
              />
            </label>

            <label htmlFor="audit-actor-type" className={ADMIN_LABEL_CLASS}>
              Actor type
              <select
                id="audit-actor-type"
                className={ADMIN_INPUT_CLASS}
                value={draft.actorType}
                onChange={(event) =>
                  setDraft({
                    ...draft,
                    actorType: event.target.value as '' | ActorType,
                  })
                }
              >
                <option value="">Any actor</option>
                <option value="USER">USER</option>
                <option value="SYSTEM">SYSTEM</option>
                <option value="AI">AI</option>
              </select>
            </label>

            <label htmlFor="audit-entity-type" className={ADMIN_LABEL_CLASS}>
              Entity type
              <input
                id="audit-entity-type"
                className={ADMIN_INPUT_CLASS}
                value={draft.entityType}
                onChange={(event) =>
                  setDraft({ ...draft, entityType: event.target.value })
                }
                placeholder="e.g. case"
                autoComplete="off"
              />
            </label>

            <ModeSelect
              id="audit-mode"
              value={draft.mode}
              onChange={(mode) => setDraft({ ...draft, mode })}
              label="Mode"
              badgeMode={applied.mode}
            />

            <label htmlFor="audit-since" className={ADMIN_LABEL_CLASS}>
              Since (inclusive, local time → UTC)
              <input
                id="audit-since"
                type="datetime-local"
                className={ADMIN_INPUT_CLASS}
                value={draft.since}
                onChange={(event) =>
                  setDraft({ ...draft, since: event.target.value })
                }
              />
            </label>

            <label htmlFor="audit-until" className={ADMIN_LABEL_CLASS}>
              Until (exclusive)
              <input
                id="audit-until"
                type="datetime-local"
                className={ADMIN_INPUT_CLASS}
                value={draft.until}
                onChange={(event) =>
                  setDraft({ ...draft, until: event.target.value })
                }
              />
            </label>

            <label htmlFor="audit-limit" className={ADMIN_LABEL_CLASS}>
              Page size
              <select
                id="audit-limit"
                className={ADMIN_INPUT_CLASS}
                value={draft.limit}
                onChange={(event) =>
                  setDraft({ ...draft, limit: Number(event.target.value) })
                }
              >
                {PAGE_SIZES.map((size) => (
                  <option key={size} value={size}>
                    {size}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" size="sm" disabled={loading}>
              Apply filters
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={resetFilters}
              disabled={loading}
            >
              Reset filters
            </Button>
          </div>
        </form>
      </Panel>

      <Panel
        id="audit-log"
        title="Audit log"
        description="Append-only trail of human actions, system rules and AI events. This table shows one page only."
        actions={
          <Badge tone="neutral" className="font-mono">
            {applied.mode} namespace
          </Badge>
        }
      >
        <div className="space-y-3">
          <NamespaceNote mode={applied.mode} />

          {loading ? <LoadingState label="audit entries" /> : null}

          {!loading && forbidden ? (
            <ForbiddenState
              title="Audit log is restricted"
              description="The audit trail is available to administrators only. The export panel below still follows your own role and scope."
            />
          ) : null}

          {!loading && !forbidden && failure ? (
            <ErrorState
              title="Audit log not loaded"
              message={failure.message}
              requestId={failure.requestId}
              onRetry={() => {
                beginLoad();
                setReloadKey((key) => key + 1);
              }}
            />
          ) : null}

          {!loading && !failure && data ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs text-slate-600">
                  Page of {data.count} entries
                  {data.next_offset === null
                    ? ' · last page reached'
                    : ' · more entries may exist'}
                  {' · '}generated <UtcTime value={data.generated_at} />
                </p>
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={goPrevious}
                    disabled={previousOffsets.length === 0}
                  >
                    Previous page
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={goNext}
                    disabled={data.next_offset === null}
                  >
                    Next page
                  </Button>
                </div>
              </div>

              {data.items.length === 0 ? (
                <EmptyState
                  title="No audit entries in this page"
                  description="An empty log is not evidence that no actions occurred."
                />
              ) : (
                <div
                  className="table-scroll"
                  role="region"
                  aria-label="Audit log table"
                  tabIndex={0}
                >
                  <table className="w-full min-w-[1080px] border-collapse text-left text-sm">
                    <caption className="sr-only">
                      Audit entries in the {applied.mode} namespace. Expand a row
                      to read the stored before/after payload as text.
                    </caption>
                    <thead>
                      <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                        <th scope="col" className="px-2 py-2 font-semibold">
                          <span className="sr-only">Details</span>
                        </th>
                        <th scope="col" className="px-2 py-2 font-semibold">Created</th>
                        <th scope="col" className="px-2 py-2 font-semibold">Actor</th>
                        <th scope="col" className="px-2 py-2 font-semibold">Action</th>
                        <th scope="col" className="px-2 py-2 font-semibold">
                          Entity type / id
                        </th>
                        <th scope="col" className="px-2 py-2 font-semibold">Region</th>
                        <th scope="col" className="px-2 py-2 font-semibold">Mode</th>
                        <th scope="col" className="px-2 py-2 font-semibold">Request ID</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {data.items.map((row) => {
                        const open = expanded.has(row.id);
                        const detailId = `audit-detail-${row.id}`;
                        return (
                          <Fragment key={row.id}>
                            <tr className="align-top transition-colors hover:bg-slate-50/80">
                              <td className="px-2 py-2">
                                <button
                                  type="button"
                                  aria-expanded={open}
                                  aria-controls={detailId}
                                  onClick={() => toggleRow(row.id)}
                                  className="rounded text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-2"
                                >
                                  {open ? 'Hide details' : 'Details'}
                                </button>
                              </td>
                              <td className="px-2 py-2 text-xs text-slate-700">
                                <UtcTime value={row.created_at} />
                              </td>
                              <td className="px-2 py-2">
                                <ActorCell row={row} />
                              </td>
                              <td className="px-2 py-2 font-mono text-[11px] text-slate-800">
                                {row.action}
                              </td>
                              <td className="px-2 py-2 text-xs text-slate-700">
                                <span className="block">{row.entity_type}</span>
                                {row.entity_id ? (
                                  <span className="mt-0.5 block break-all font-mono text-[10px] text-slate-500">
                                    {row.entity_id}
                                  </span>
                                ) : (
                                  <span className="block text-slate-600">—</span>
                                )}
                              </td>
                              <td className="px-2 py-2">
                                <span className="block break-all font-mono text-[10px] text-slate-600">
                                  {row.region_id ?? '—'}
                                </span>
                              </td>
                              <td className="px-2 py-2">
                                <Badge tone={row.mode === 'LIVE' ? 'success' : 'warning'}>
                                  {row.mode}
                                </Badge>
                              </td>
                              <td className="px-2 py-2 break-all font-mono text-[10px] text-slate-600">
                                {row.request_id}
                              </td>
                            </tr>
                            {open ? (
                              <tr id={detailId} className="bg-slate-50">
                                <td colSpan={8} className="px-3 py-3">
                                  <div className="grid gap-3 lg:grid-cols-2">
                                    <JsonPayload title="Before" value={row.before} />
                                    <JsonPayload title="After" value={row.after} />
                                  </div>
                                </td>
                              </tr>
                            ) : null}
                          </Fragment>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          ) : null}
        </div>
      </Panel>

      <AdminExportPanel />
    </div>
  );
}

/* ------------------------------------------------------------------------- *
 * Case export (P1-17, D-40)
 * ------------------------------------------------------------------------- */

const BUCKET_KEYS: ReadonlyArray<keyof CaseMetricBuckets> = [
  'ACQUIRED',
  'CLOSED_WITHOUT_ACQUISITION',
  'FAILED',
  'IN_PROGRESS',
];

function AggregateItem({
  label,
  value,
  hint,
}: {
  label: ReactNode;
  value: ReactNode;
  hint?: string;
}) {
  return (
    <div>
      <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
        {label}
      </dt>
      <dd className="mt-0.5 font-mono text-sm text-slate-900">{value}</dd>
      {hint ? <p className="mt-0.5 text-[11px] text-slate-500">{hint}</p> : null}
    </div>
  );
}

function CaseExportResult({ data }: { data: CaseMetricExport }) {
  const aggregate = data.aggregate;
  return (
    <div className="space-y-4">
      <section aria-label="Export aggregate">
        <h3 className="text-sm font-semibold text-slate-900">Aggregate</h3>
        <p className="mt-0.5 text-xs text-slate-500">
          Generated <UtcTime value={data.generated_at} /> ·{' '}
          <span className="font-mono">{data.mode}</span> namespace ·{' '}
          {data.items.length} exported row
          {data.items.length === 1 ? '' : 's'}. Null means the denominator is
          zero; it is not rendered as 0.
        </p>
        <dl className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <AggregateItem
            label="Cohort size"
            value={formatCell(aggregate.cohort_size)}
          />
          <AggregateItem
            label="Closed cohort size"
            value={formatCell(aggregate.closed_cohort_size)}
            hint="Three terminal outcome buckets; IN_PROGRESS excluded"
          />
          <AggregateItem
            label="Conversion rate"
            value={formatQuantity(aggregate.conversion_rate, 4)}
            hint="ACQUIRED / closed cohort (0–1)"
          />
          <AggregateItem
            label="Lead time count"
            value={formatCell(aggregate.lead_time_hours_count)}
          />
          <AggregateItem
            label="Lead time mean (h)"
            value={formatQuantity(aggregate.lead_time_hours_mean, 2)}
          />
          <AggregateItem
            label="Acquired volume (m³) total"
            value={formatQuantity(aggregate.acquired_volume_m3_total, 3)}
          />
          <AggregateItem
            label="Effort (h) total"
            value={formatQuantity(aggregate.effort_hours_total, 2)}
          />
        </dl>

        <h4 className="mt-4 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
          Conversion buckets (all four, zeros included)
        </h4>
        <dl className="mt-1 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
          {BUCKET_KEYS.map((bucket) => (
            <div
              key={bucket}
              className="flex items-baseline justify-between gap-2 rounded border border-slate-200 px-2 py-1"
            >
              <dt className="font-mono text-[11px] text-slate-700">{bucket}</dt>
              <dd className="font-mono text-sm font-semibold text-slate-900">
                {formatCell(aggregate.buckets[bucket])}
              </dd>
            </div>
          ))}
        </dl>
      </section>

      <section aria-label="Exported case rows">
        <h3 className="text-sm font-semibold text-slate-900">Case rows</h3>
        {data.items.length === 0 ? (
          <p className="mt-1 text-xs text-slate-600">
            No case rows matched the selected filters. The aggregate above is
            this export&apos;s own result.
          </p>
        ) : (
          <div
            className="table-scroll mt-2"
            role="region"
            aria-label="Exported case rows table"
            tabIndex={0}
          >
            <table className="w-full min-w-[1320px] border-collapse text-left text-sm">
              <caption className="sr-only">
                Exported case metrics. Null values are shown as an em dash.
              </caption>
              <thead>
                <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                  <th scope="col" className="px-2 py-2 font-semibold">Case</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Reference</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Internal key</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Region</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Status</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Bucket</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Created</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Closed</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Lead (h)</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Basis</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Volume (m³)</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Effort (h)</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Override</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Override history</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Mode</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.items.map((row) => {
                  // The contract says this is always present; tolerate a
                  // partial older payload rather than crashing the export view.
                  const overrideHistory = row.severity_override_history ?? [];
                  return (
                  <tr key={row.case_id} className="align-top transition-colors hover:bg-slate-50/80">
                    <td className="px-2 py-2 break-all font-mono text-[10px] text-slate-700">
                      {row.case_id}
                    </td>
                    <td className="px-2 py-2 font-mono text-[11px] font-semibold text-slate-800">
                      {formatCell(row.reference)}
                    </td>
                    <td className="px-2 py-2 font-mono text-[11px] text-slate-600">
                      {formatCell(row.case_key)}
                    </td>
                    <td className="px-2 py-2 break-all font-mono text-[10px] text-slate-600">
                      {row.region_id}
                    </td>
                    <td className="px-2 py-2 text-xs text-slate-700">{row.status}</td>
                    <td className="px-2 py-2 font-mono text-[10px] text-slate-700">
                      {row.conversion_bucket}
                    </td>
                    <td className="px-2 py-2 text-xs text-slate-700">
                      <UtcTime value={row.created_at} />
                    </td>
                    <td className="px-2 py-2 text-xs text-slate-700">
                      <UtcTime value={row.closed_at} />
                    </td>
                    <td className="px-2 py-2 font-mono text-xs text-slate-800">
                      {row.lead_time_hours === null
                        ? '—'
                        : formatQuantity(row.lead_time_hours, 2)}
                    </td>
                    <td className="px-2 py-2 font-mono text-[10px] text-slate-600">
                      {formatCell(row.lead_time_basis)}
                    </td>
                    <td className="px-2 py-2 font-mono text-xs text-slate-800">
                      {row.acquired_volume_m3 === null
                        ? '—'
                        : formatQuantity(row.acquired_volume_m3, 3)}
                    </td>
                    <td className="px-2 py-2 font-mono text-xs text-slate-800">
                      {row.effort_hours === null
                        ? '—'
                        : formatQuantity(row.effort_hours, 2)}
                    </td>
                    <td className="px-2 py-2 text-xs text-slate-700">
                      {formatCell(row.human_severity_override) === '—' &&
                      formatCell(row.human_severity_override_raw) === '—'
                        ? '—'
                        : `${formatCell(row.human_severity_override)} (${formatCell(
                            row.human_severity_override_raw,
                          )})`}
                    </td>
                    <td className="px-2 py-2 text-xs text-slate-700">
                      {overrideHistory.length === 0 ? (
                        <span className="text-slate-600">—</span>
                      ) : (
                        <ul className="space-y-0.5">
                          {overrideHistory.map((entry, index) => (
                            <li
                              key={`${entry.action}-${entry.at ?? 'unknown'}-${index}`}
                              className="whitespace-nowrap font-mono text-[10px] text-slate-700"
                            >
                              {formatCell(entry.level)} · {entry.action} ·{' '}
                              <UtcTime value={entry.at} />
                            </li>
                          ))}
                        </ul>
                      )}
                    </td>
                    <td className="px-2 py-2">
                      <Badge tone={row.mode === 'LIVE' ? 'success' : 'warning'}>
                        {row.mode}
                      </Badge>
                    </td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

/**
 * Export controls and JSON result. CSV is fetched with the bearer header and
 * converted to an object URL in the browser; the URL is revoked immediately
 * after the click and nothing is stored server-side.
 */
function AdminExportPanel() {
  const [regions, setRegions] = useState<RegionRecord[]>([]);
  const [regionsUnavailable, setRegionsUnavailable] = useState(false);
  const [regionId, setRegionId] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [format, setFormat] = useState<'json' | 'csv'>('json');
  const [result, setResult] = useState<CaseMetricExport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const exportSequence = useRef(0);

  useEffect(() => {
    let cancelled = false;
    getRegions('LIVE')
      .then((payload) => {
        if (cancelled) return;
        setRegions(payload);
        setRegionsUnavailable(false);
      })
      .catch(() => {
        if (cancelled) return;
        setRegions([]);
        setRegionsUnavailable(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function runExport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    // Ignore a stale completion when a newer export was started after this one.
    const sequence = exportSequence.current + 1;
    exportSequence.current = sequence;
    setBusy(true);
    setError(null);
    setNotice(null);
    setResult(null);

    const query = {
      region_id: regionId || undefined,
      from: dateInputToIso(from),
      to: dateInputToIso(to),
      mode: 'LIVE' as const,
    };

    try {
      if (format === 'csv') {
        const blob = await downloadCaseExportCsv(query);
        if (sequence !== exportSequence.current) return;
        const objectUrl = URL.createObjectURL(blob);
        try {
          const anchor = document.createElement('a');
          anchor.href = objectUrl;
          anchor.download = csvExportFilename(from, to);
          anchor.rel = 'noopener';
          document.body.appendChild(anchor);
          anchor.click();
          anchor.remove();
        } finally {
          URL.revokeObjectURL(objectUrl);
        }
        setNotice(
          'CSV generated in your browser. A case.exported audit entry was written by the server.',
        );
      } else {
        const payload = await getCaseExport(query);
        if (sequence !== exportSequence.current) return;
        setResult(payload);
        setNotice(
          'Export generated. A case.exported audit entry was written by the server.',
        );
      }
    } catch (failure) {
      if (sequence !== exportSequence.current) return;
      setError(failure);
    } finally {
      if (sequence === exportSequence.current) setBusy(false);
    }
  }

  const failure = error === null ? null : describeError(error);
  const forbidden = failure?.status === 403;

  return (
    <Panel
      id="case-export"
      title="Case export"
      description="LIVE namespace only; the server intersects the region with your scope."
      help="Case history plus the deterministic C3 evaluation metrics."
    >
      <form className="space-y-3" onSubmit={runExport}>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <label htmlFor="export-region" className={ADMIN_LABEL_CLASS}>
            Region
            <select
              id="export-region"
              className={ADMIN_INPUT_CLASS}
              value={regionId}
              onChange={(event) => setRegionId(event.target.value)}
            >
              <option value="">All regions in your scope</option>
              {regions.map((region) => (
                <option key={region.id} value={region.id}>
                  {region.code} — {region.name}
                </option>
              ))}
            </select>
          </label>

          <label htmlFor="export-from" className={ADMIN_LABEL_CLASS}>
            From (UTC date, inclusive)
            <input
              id="export-from"
              type="date"
              className={ADMIN_INPUT_CLASS}
              value={from}
              onChange={(event) => setFrom(event.target.value)}
            />
          </label>

          <label htmlFor="export-to" className={ADMIN_LABEL_CLASS}>
            To (UTC date, exclusive)
            <input
              id="export-to"
              type="date"
              className={ADMIN_INPUT_CLASS}
              value={to}
              onChange={(event) => setTo(event.target.value)}
            />
          </label>

          <label htmlFor="export-format" className={ADMIN_LABEL_CLASS}>
            Format
            <select
              id="export-format"
              className={ADMIN_INPUT_CLASS}
              value={format}
              onChange={(event) =>
                setFormat(event.target.value === 'csv' ? 'csv' : 'json')
              }
            >
              <option value="json">JSON</option>
              <option value="csv">CSV</option>
            </select>
          </label>
        </div>

        {regionsUnavailable ? (
          <p className="text-xs text-amber-900">
            The region list could not be read. The export still uses your
            server-side scope; only the region filter is unavailable.
          </p>
        ) : null}

        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" size="sm" isLoading={busy}>
            {format === 'csv' ? 'Download CSV' : 'Run export'}
          </Button>
          <p className="text-[11px] leading-relaxed text-slate-500">
            Every export request writes one <code>case.exported</code> audit
            entry. The file is produced for this request; nothing is stored
            server-side.
          </p>
        </div>
      </form>

      <div className="mt-4 space-y-3">
        {forbidden ? (
          <ForbiddenState
            title="Export is limited to administrators and managers."
            description="The export endpoint is not available to specialists, even when they can read an individual case."
          />
        ) : null}

        {!forbidden && failure ? (
          <ErrorState
            title="Export not generated"
            message={failure.message}
            requestId={failure.requestId}
          />
        ) : null}

        {notice ? (
          <p role="status" className="text-xs font-medium text-emerald-900">
            {notice}
          </p>
        ) : null}

        {result ? <CaseExportResult data={result} /> : null}
      </div>
    </Panel>
  );
}
