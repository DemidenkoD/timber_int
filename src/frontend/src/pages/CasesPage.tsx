import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { ModeBadge } from '@/components/ui/ModeBadges';
import { PageHeader } from '@/components/ui/PageHeader';
import { Panel } from '@/components/ui/Panel';
import { HelpTip } from '@/components/ui/HelpTip';
import { RefreshIcon } from '@/components/ui/icons';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PartialState,
  UnknownState,
} from '@/components/states';
import type { DataStatus } from '@/components/states/data-status';
import type {
  CaseRecord,
  Mode,
  OutcomeGroup,
  RegionCaseListResponse,
} from '@/lib/api';
import { getRegionCaseQueue } from '@/lib/api';
import { useActiveRegion } from '@/state/region';
import { useAuth } from '@/state/auth';
import { QueueFilters } from '@/cases/QueueFilters';
import { SectionChangeLog } from '@/changes/SectionChangeLog';
import { CaseStatusBadge, PrioritySummary } from '@/cases/status';
import { outcomeTone } from '@/shell/statusLabel';
import { formatUtcInstant, shortId, toFailure, type LoadFailure } from '@/cases/format';
import {
  EMPTY_QUEUE_FILTERS,
  describeAppliedFilters,
  draftsEqual,
  hasFilterCriteria,
  queueQueryFromDraft,
  type QueueFilterDraft,
} from '@/cases/queue';
import { useModeRegion } from '@/cases/useModeRegion';

type QueueLoad =
  | { kind: 'loading' }
  | { kind: 'loaded'; data: RegionCaseListResponse; receivedAt: string }
  | { kind: 'error'; failure: LoadFailure };

interface StoredQueue {
  key: string;
  value: QueueLoad;
}

const OUTCOME_GROUP_OPTIONS: ReadonlyArray<{
  value: OutcomeGroup;
  label: string;
}> = [
  { value: 'ongoing', label: 'Ongoing' },
  { value: 'success', label: 'Success' },
  { value: 'failed', label: 'Failed' },
];

const DEFAULT_OUTCOME_GROUP: OutcomeGroup = 'ongoing';

function outcomeGroupFromParams(params: URLSearchParams): OutcomeGroup {
  const raw = params.get('outcome_group')?.toLowerCase();
  return (
    OUTCOME_GROUP_OPTIONS.find((option) => option.value === raw)?.value ??
    DEFAULT_OUTCOME_GROUP
  );
}

function modeFromParams(params: URLSearchParams): Mode {
  return params.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
}

function headerStatus(queue: QueueLoad): DataStatus {
  if (queue.kind === 'loading') return 'LOADING';
  if (queue.kind === 'error') return 'ERROR';
  if (queue.kind === 'loaded') {
    return queue.data.count !== queue.data.items.length ? 'PARTIAL' : 'FRESH';
  }
  return 'UNKNOWN';
}

function errorCopy(
  failure: LoadFailure,
  mode: Mode,
): { title: string; message: string } {
  if (failure.status === 403) {
    if (/region|scope/i.test(failure.message)) {
      return {
        title: 'Region outside your scope (403)',
        message: `${failure.message} The region record exists, but the API refused this queue because it is outside your assigned scope. No case rows are shown.`,
      };
    }
    return {
      title: 'Case queue access refused (403)',
      message: `${failure.message} The API refused this queue. The server message is shown verbatim; the cause may be a role or a region-scope denial, so no scope is inferred here. No case rows are shown.`,
    };
  }
  if (failure.status === 404) {
    return {
      title: `Region record not visible in the ${mode} namespace (404)`,
      message: `${failure.message} No region record is visible to your account in this namespace. It may not exist, or it may be outside your scope. The queue is unknown, not empty.`,
    };
  }
  if (failure.status === 422) {
    return {
      title: 'Filters rejected by the server (422)',
      message: `${failure.message} The table still shows no new results; adjust the applied filters and try again.`,
    };
  }
  return {
    title: 'Case queue could not be loaded',
    message: failure.message,
  };
}

export function CasesPage() {
  const { region } = useActiveRegion();
  const auth = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const mode = modeFromParams(searchParams);
  const outcomeGroup = outcomeGroupFromParams(searchParams);

  const { state: regionState, reload: reloadRegion } = useModeRegion(
    region.code,
    mode,
  );

  const [draft, setDraft] = useState<QueueFilterDraft>({ ...EMPTY_QUEUE_FILTERS });
  const [applied, setApplied] = useState<QueueFilterDraft>({
    ...EMPTY_QUEUE_FILTERS,
  });
  const [reloadKey, setReloadKey] = useState(0);
  const [stored, setStored] = useState<StoredQueue>({
    key: 'pending',
    value: { kind: 'loading' },
  });

  const query = useMemo(
    () => ({
      ...queueQueryFromDraft(applied, mode),
      outcome_group: outcomeGroup,
    }),
    [applied, mode, outcomeGroup],
  );
  const queryKey = useMemo(() => JSON.stringify(query), [query]);
  const regionId = regionState.kind === 'ready' ? regionState.record.id : null;
  const requestKey = regionId ? `${regionId}|${queryKey}|${reloadKey}` : 'pending';

  useEffect(() => {
    if (!regionId) return;
    let cancelled = false;
    setStored({ key: requestKey, value: { kind: 'loading' } });

    getRegionCaseQueue(regionId, query)
      .then((data) => {
        if (cancelled) return;
        setStored({
          key: requestKey,
          value: {
            kind: 'loaded',
            data,
            receivedAt: new Date().toISOString(),
          },
        });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setStored({
          key: requestKey,
          value: { kind: 'error', failure: toFailure(error) },
        });
      });

    return () => {
      cancelled = true;
    };
  }, [regionId, requestKey, query]);

  let queue: QueueLoad;
  if (regionState.kind === 'loading') {
    queue = { kind: 'loading' };
  } else if (regionState.kind === 'error') {
    queue = { kind: 'error', failure: regionState.failure };
  } else if (regionState.kind === 'not-found') {
    queue = {
      kind: 'error',
      failure: {
        message: `Region ${regionState.code} was not returned by the region list for the ${mode} namespace.`,
        code: 'NOT_FOUND',
        status: 404,
      },
    };
  } else {
    queue = stored.key === requestKey ? stored.value : { kind: 'loading' };
  }

  const draftDiffers = !draftsEqual(draft, applied);

  function changeMode(next: Mode) {
    const nextParams = new URLSearchParams(searchParams);
    if (next === 'LIVE') nextParams.delete('mode');
    else nextParams.set('mode', next);
    setSearchParams(nextParams, { replace: true });
  }

  function changeOutcome(next: OutcomeGroup) {
    const nextParams = new URLSearchParams(searchParams);
    if (next === DEFAULT_OUTCOME_GROUP) nextParams.delete('outcome_group');
    else nextParams.set('outcome_group', next);
    setSearchParams(nextParams, { replace: true });
  }

  function applyFilters() {
    if (draftsEqual(draft, applied)) {
      setReloadKey((value) => value + 1);
    } else {
      setApplied({ ...draft });
    }
  }

  function resetFilters() {
    setDraft({ ...EMPTY_QUEUE_FILTERS });
    setApplied({ ...EMPTY_QUEUE_FILTERS });
    setReloadKey((value) => value + 1);
  }

  function useMine() {
    if (!auth.user) return;
    const next = { ...draft, ownerId: auth.user.id };
    if (draftsEqual(next, applied)) {
      // Already applied. Drop a same-valued draft (e.g. owner edited back)
      // without re-requesting and flashing the table into a loading state.
      if (!draftsEqual(draft, applied)) setDraft(next);
      return;
    }
    setDraft(next);
    setApplied(next);
  }

  function retry() {
    if (regionState.kind === 'error' || regionState.kind === 'not-found') {
      reloadRegion();
    }
    setReloadKey((value) => value + 1);
  }

  const appliedLabels = describeAppliedFilters(applied);
  const outcomeLabel =
    OUTCOME_GROUP_OPTIONS.find((option) => option.value === outcomeGroup)?.label ??
    outcomeGroup;
  const failed = queue.kind === 'error' ? errorCopy(queue.failure, mode) : null;
  const partial =
    queue.kind === 'loaded' && queue.data.count !== queue.data.items.length;
  const filtered = hasFilterCriteria(applied) || outcomeGroup !== DEFAULT_OUTCOME_GROUP;
  const showEmpty =
    queue.kind === 'loaded' && queue.data.items.length === 0 && !partial;

  return (
    <>
      <PageHeader
        eyebrow="Opportunities"
        title="Case work queue"
        help="Region-scoped cases in the five-state lifecycle (OPEN, IN_PROGRESS, IN_TRANSPORT, FAILED, CLOSED), grouped by the server-derived outcome. Priority and confidence are deterministic; the UI renders outcome verbatim and never re-derives it from status."
        region={region}
        status={headerStatus(queue)}
        mode={mode}
        actions={
          <Button
            size="sm"
            variant="secondary"
            onClick={retry}
            isLoading={queue.kind === 'loading'}
            disabled={queue.kind === 'loading'}
            leadingIcon={<RefreshIcon />}
          >
            Refresh
          </Button>
        }
      />

      <Panel
        id="case-queue-scope"
        title="Applied region, outcome and filters"
        help="These values describe the request behind the rows below, not the filter draft. The outcome switch filters on the server-derived outcome_group; each row's outcome is the API value, never inferred from status in the browser. The status filter offers exactly the five lifecycle states. The stockpile is global: the gap column names it as global context and never attributes a quantity to this region. Switching namespace discards the previous rows immediately and resolves the region UUID again for that namespace, so LIVE and REPLAY ids are never mixed."
        actions={<ModeBadge mode={mode} />}
      >
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="info">
              Region {region.code} · {region.name}
            </Badge>
            <Badge tone={mode === 'LIVE' ? 'success' : 'warning'}>
              Namespace {mode}
            </Badge>
            <Badge tone="neutral">Outcome group {outcomeLabel}</Badge>
            {regionId ? (
              <span
                className="font-mono text-[11px] text-slate-500"
                title="Region UUID used in the request path"
              >
                id {regionId}
              </span>
            ) : (
              <Badge tone="neutral" className="border-dashed">
                Region id UNKNOWN
              </Badge>
            )}
          </div>

          <div
            role="group"
            aria-label="Outcome group"
            className="flex flex-wrap items-center gap-2"
          >
            <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Outcome
            </span>
            {OUTCOME_GROUP_OPTIONS.map((option) => (
              <Button
                key={option.value}
                size="sm"
                variant={outcomeGroup === option.value ? 'primary' : 'secondary'}
                aria-pressed={outcomeGroup === option.value}
                onClick={() => changeOutcome(option.value)}
              >
                {option.label}
              </Button>
            ))}
          </div>

          <dl className="grid gap-x-6 gap-y-1 text-xs text-slate-700 sm:grid-cols-2 lg:grid-cols-3">
            <div className="flex gap-1">
              <dt className="sr-only">Applied outcome</dt>
              <dd className="font-mono text-[11px]">Outcome: {outcomeGroup}</dd>
            </div>
            {appliedLabels.map((label) => (
              <div key={label} className="flex gap-1">
                <dt className="sr-only">Applied filter</dt>
                <dd className="font-mono text-[11px]">{label}</dd>
              </div>
            ))}
          </dl>

          <div className="flex flex-wrap items-center gap-3">
            <label className="text-xs font-medium text-slate-700">
              Data namespace
              <select
                className="mt-1 block h-9 rounded-md border border-slate-300 bg-white px-2.5 text-sm text-slate-900 shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                value={mode}
                onChange={(event) =>
                  changeMode(event.target.value === 'REPLAY' ? 'REPLAY' : 'LIVE')
                }
              >
                <option value="LIVE">LIVE</option>
                <option value="REPLAY">REPLAY</option>
              </select>
            </label>
          </div>

          {queue.kind === 'loaded' ? (
            <p
              className="text-xs text-slate-700"
              role="status"
              data-testid="case-queue-count"
            >
              <span className="font-semibold">
                {queue.data.count} case{queue.data.count === 1 ? '' : 's'}
              </span>{' '}
              returned for the {outcomeLabel.toLowerCase()} group. Response
              received {formatUtcInstant(queue.receivedAt)}. The count is the
              number of rows in this response.
            </p>
          ) : null}

          {draftDiffers ? (
            <p
              role="status"
              className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-950"
            >
              Unapplied filter changes. The table still reflects the applied
              filters above; press “Apply filters” to use the draft.
            </p>
          ) : null}

          {mode === 'REPLAY' ? (
            <p className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-950">
              Replay namespace — synthetic scenario data, not production history.
              Writes use the scenario clock.
            </p>
          ) : null}
        </div>
      </Panel>

      <div className="mt-5">
        <Panel
          id="case-queue"
          title="Cases"
          help="Status, owner, priority and creation filters are applied by the API. Sorting does not filter rows."
        >
          <QueueFilters
            draft={draft}
            onChange={setDraft}
            onApply={applyFilters}
            onReset={resetFilters}
            disabled={queue.kind === 'loading'}
            currentUserId={auth.user?.id ?? null}
            onUseMine={useMine}
          />

          {queue.kind === 'loading' ? (
            <LoadingState label="case queue" />
          ) : queue.kind === 'error' && failed ? (
            <ErrorState
              title={failed.title}
              message={failed.message}
              requestId={queue.failure.requestId}
              onRetry={retry}
            />
          ) : queue.kind === 'loaded' ? (
            <div className="space-y-3">
              {partial ? (
                <PartialState
                  title="Response count does not match the returned rows"
                  description={`The API reported ${queue.data.count} matching case(s) but returned ${queue.data.items.length} row(s). Only the returned rows are shown; treat the queue as PARTIAL, not complete.`}
                  missing={[
                    `${Math.abs(queue.data.count - queue.data.items.length)} row(s) difference between the reported count and the returned rows`,
                  ]}
                />
              ) : null}
              {showEmpty ? (
                filtered ? (
                  <EmptyState
                    title="No cases match the applied filters"
                    description="The API returned zero rows for this filter set. This does not mean no cases exist in the region; widen or reset the filters. It is not a compliance all-clear."
                    action={
                      <Button size="sm" variant="secondary" onClick={resetFilters}>
                        Reset filters
                      </Button>
                    }
                  />
                ) : (
                  <EmptyState
                    title="No case records returned"
                    description={`The API returned zero ${outcomeLabel.toLowerCase()} cases for ${region.name} in the ${mode} namespace. An empty queue is not a compliance all-clear and does not mean no hazard exists.`}
                  />
                )
              ) : (
                <CaseLedgerTable
                  items={queue.data.items}
                  regionCode={region.code}
                  mode={mode}
                />
              )}
            </div>
          ) : (
            <UnknownState
              title="Queue not loaded"
              description="No queue response has been received. No case rows are shown and no status is inferred."
            />
          )}
        </Panel>
      </div>

      <SectionChangeLog section="case" mode={mode} />
    </>
  );
}

interface CaseLedgerTableProps {
  items: CaseRecord[];
  regionCode: string;
  mode: Mode;
}

/**
 * The region list reads the full `Case` (specs/08 §4.5): unlike the global
 * `OverviewCaseRow`, it carries `confidence` and species names. The contract
 * publishes no `updated_at`, so no recency column is shown (OD-15/OD-20).
 * Every row links to the region case detail that owns the actions.
 */
function CaseLedgerTable({ items, regionCode, mode }: CaseLedgerTableProps) {
  const href = (id: string) =>
    `/r/${regionCode}/cases/${id}${mode === 'REPLAY' ? '?mode=REPLAY' : ''}`;

  return (
    <div
      className="table-scroll"
      role="region"
      aria-label="Case queue table"
      tabIndex={0}
    >
      <table
        className="w-full min-w-[1240px] border-collapse text-left text-sm"
        aria-label={`Cases for ${regionCode} in the ${mode} namespace`}
      >
        <caption className="sr-only">
          {items.length} case row(s) for {regionCode} in the {mode} namespace.
          Outcome is the server-derived value and is never re-derived here. Every
          row links to the case detail.
        </caption>
        <thead>
          <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
            <th scope="col" className="px-2 py-2 font-semibold">Case</th>
            <th scope="col" className="px-2 py-2 font-semibold">Outcome</th>
            <th scope="col" className="px-2 py-2 font-semibold">Status</th>
            <th scope="col" className="px-2 py-2 font-semibold">
              <span className="inline-flex items-center gap-1">
                Priority
                <HelpTip label="Priority">
                  Deterministic priority-v2 score, 0–100. Each present factor —
                  severity, urgency, stock gap, freshness — is normalised to 0–1
                  and weighted; score = 100 × Σ(weight × normalised) ÷ Σ(all
                  weights). A missing factor adds nothing and lowers confidence =
                  Σ(present weights) ÷ Σ(all weights), so the state can be
                  COMPUTED, PARTIAL or UNKNOWN. Stock gap = to_acquire ÷ desired,
                  clamped 0–1, from the global stockpile. The server computes it;
                  the browser never re-derives.
                </HelpTip>
              </span>
            </th>
            <th scope="col" className="px-2 py-2 font-semibold">Assigned contractor</th>
            <th scope="col" className="px-2 py-2 font-semibold">Species lines</th>
            <th scope="col" className="px-2 py-2 font-semibold">Stockpile gap</th>
            <th scope="col" className="px-2 py-2 font-semibold">Owner</th>
            <th scope="col" className="px-2 py-2 text-right font-semibold">
              <span className="sr-only">Open</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => {
            const label = item.reference;
            const speciesCount = item.species_lines.length;
            const speciesNames = item.species_lines.map(
              (line) => line.species.scientific_name,
            );
            const visibleSpecies = speciesNames.slice(0, 2).join(', ');
            const hiddenSpecies = speciesNames.slice(2);
            return (
              <tr
                key={item.id}
                className="border-b border-slate-100 align-top transition-colors last:border-0 hover:bg-slate-50/80"
              >
                <td className="px-2 py-2 align-top">
                  <Link
                    to={href(item.id)}
                    className="font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-2"
                    title={item.id}
                  >
                    {label}
                  </Link>
                  <p
                    className="mt-0.5 font-mono text-[11px] text-slate-500"
                    title={item.case_key}
                  >
                    {shortId(item.id)}
                  </p>
                </td>
                <td className="px-2 py-2 align-top">
                  <span data-testid={`case-outcome-${item.id}`}>
                    <Badge
                      tone={outcomeTone(item.outcome)}
                      title="Derived outcome returned by the API; never re-derived from status"
                    >
                      {item.outcome}
                    </Badge>
                  </span>
                </td>
                <td className="px-2 py-2 align-top">
                  <CaseStatusBadge status={item.status} />
                </td>
                <td className="px-2 py-2 align-top">
                  <PrioritySummary item={item} />
                </td>
                <td className="px-2 py-2 align-top text-xs text-slate-700">
                  {item.awarded_contractor ? (
                    <span title={item.awarded_contractor.id} className="font-medium">
                      {item.awarded_contractor.name}
                    </span>
                  ) : (
                    <span
                      className="text-slate-500"
                      title="awarded_contractor is null"
                      data-testid={`case-award-${item.id}`}
                    >
                      UNKNOWN
                    </span>
                  )}
                </td>
                <td className="px-2 py-2 align-top text-xs text-slate-700">
                  <span className="font-mono">{speciesCount}</span>{' '}
                  {speciesCount === 1 ? 'line' : 'lines'}
                  {speciesCount === 0 ? (
                    <span className="mt-0.5 block text-[11px] text-slate-500">
                      No species line
                    </span>
                  ) : (
                    <span className="mt-0.5 block text-[11px] text-slate-600">
                      {visibleSpecies}
                      {hiddenSpecies.length > 0
                        ? ` +${hiddenSpecies.length} more`
                        : ''}
                    </span>
                  )}
                  {hiddenSpecies.length > 0 ? (
                    <details className="mt-0.5">
                      <summary className="cursor-pointer text-[11px] font-medium text-brand-800">
                        All species
                      </summary>
                      <ul className="mt-1 space-y-0.5 text-[11px] text-slate-700">
                        {speciesNames.map((name, index) => (
                          <li key={`${item.id}-species-${index}`}>{name}</li>
                        ))}
                      </ul>
                    </details>
                  ) : null}
                </td>
                <td className="px-2 py-2 align-top text-xs text-slate-700">
                  <span
                    className="font-semibold uppercase tracking-wide text-slate-600"
                    title="The stockpile is global; no stock quantity is attributed to this region."
                  >
                    GLOBAL
                  </span>
                  <Link
                    to={`/global/stockpile${mode === 'REPLAY' ? '?mode=REPLAY' : ''}`}
                    className="mt-0.5 block text-[11px] font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                    aria-label={`Open the global stockpile for ${label}`}
                  >
                    Gap context
                  </Link>
                  <span className="mt-0.5 block text-[11px] text-slate-500">
                    no regional quantity
                  </span>
                </td>
                <td className="px-2 py-2 align-top text-xs text-slate-700">
                  {item.owner_id ? (
                    <span className="font-mono" title={item.owner_id}>
                      {shortId(item.owner_id)}
                    </span>
                  ) : (
                    <span className="text-slate-500">Unassigned</span>
                  )}
                </td>
                <td className="px-2 py-2 align-top text-right">
                  <Link
                    to={href(item.id)}
                    aria-label={`Open case ${label}`}
                    className="text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-2"
                  >
                    Open
                  </Link>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
