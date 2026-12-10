import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { ModeBadge } from '@/components/ui/ModeBadges';
import { PageHeader } from '@/components/ui/PageHeader';
import { Panel } from '@/components/ui/Panel';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PartialState,
  UnknownState,
} from '@/components/states';
import type { DataStatus } from '@/components/states/data-status';
import { ApiError, type Mode } from '@/lib/api';
import { requestJson } from '@/lib/jsonRequest';
import {
  type ContractorDetail,
  type ContractorListResponse,
  type ContractorFilters,
} from '@/pages/contractors/api';
import { ContractorDetailPanel } from '@/pages/contractors/ContractorDetailPanel';
import { ContractorFilters as ContractorFilterBar } from '@/pages/contractors/ContractorFilters';
import { EMPTY_FILTERS, type FilterDraft } from '@/pages/contractors/filters';
import { ContractorTable } from '@/pages/contractors/ContractorTable';
import { useActiveRegion } from '@/state/region';

interface LoadFailure {
  message: string;
  code?: string;
  status?: number;
  requestId?: string;
}

type Loadable<T> =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'loaded'; data: T }
  | { kind: 'error'; failure: LoadFailure };

/**
 * Contract `ContractorPerformance` (D-64). Derived from the contractor's
 * awarded, CLOSED cases only. `closed_case_count` is the denominator; a zero
 * count means no history and the volume/mean are null — never zero. It is
 * context only and never an eligibility or ranking input.
 */
export interface ContractorPerformance {
  closed_case_count: number;
  success_count: number;
  failed_count: number;
  acquired_volume_m3: number | null;
  lead_time_case_count: number;
  average_lead_time_hours: number | null;
}

type ContractorDetailWithPerformance = ContractorDetail & {
  /**
   * The contract carries performance on `ContractorDetail`. It is optional in
   * the client because the region list row deliberately omits it (D-72) and a
   * response that lacks it must render UNKNOWN, not "no history".
   */
  performance?: ContractorPerformance;
};

function toFailure(error: unknown): LoadFailure {
  if (error instanceof ApiError) {
    return {
      message: error.message,
      code: error.code,
      status: error.status,
      requestId: error.requestId,
    };
  }
  return { message: 'The contractor service could not be reached.', code: 'UNKNOWN' };
}

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

function modeFromParams(params: URLSearchParams): Mode {
  return params.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
}

function headerStatus(
  regionFailure: LoadFailure | null,
  directory: Loadable<ContractorListResponse>,
): DataStatus {
  if (regionFailure || directory.kind === 'error') return 'ERROR';
  if (directory.kind === 'idle' || directory.kind === 'loading') return 'LOADING';
  return 'FRESH';
}

function directoryPath(
  regionId: string,
  filters: ContractorFilters,
  mode: Mode,
): string {
  const params = new URLSearchParams();
  params.set('mode', mode);
  if (filters.status) params.set('status', filters.status);
  if (filters.capability?.trim()) params.set('capability', filters.capability.trim());
  if (filters.language?.trim()) params.set('language', filters.language.trim());
  if (filters.q?.trim()) params.set('q', filters.q.trim());
  return `/regions/${encodeURIComponent(regionId)}/contractors?${params.toString()}`;
}

function loadDirectory(
  regionId: string,
  filters: ContractorFilters,
  mode: Mode,
  signal?: AbortSignal,
): Promise<ContractorListResponse> {
  return requestJson<ContractorListResponse>(directoryPath(regionId, filters, mode), {
    ...(signal ? { signal } : {}),
    fallbackMessage: 'The contractor directory could not be loaded.',
  });
}

function loadContractor(
  contractorId: string,
  mode: Mode,
  signal?: AbortSignal,
): Promise<ContractorDetailWithPerformance> {
  return requestJson<ContractorDetailWithPerformance>(
    `/contractors/${encodeURIComponent(contractorId)}?mode=${encodeURIComponent(mode)}`,
    {
      ...(signal ? { signal } : {}),
      fallbackMessage: 'The contractor detail could not be loaded.',
    },
  );
}

const volumeFormatter = new Intl.NumberFormat('en-US', {
  maximumFractionDigits: 3,
});

function formatVolume(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return 'UNKNOWN';
  }
  return `${volumeFormatter.format(value)} m³`;
}

function formatHours(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return 'UNKNOWN';
  }
  return `${new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 }).format(value)} h`;
}

function PerformanceBlock({
  performance,
  mode,
  contractorId,
}: {
  performance: ContractorPerformance | undefined;
  mode: Mode;
  contractorId: string;
}) {
  if (!performance) {
    return (
      <section
        aria-label="Derived contractor performance"
        className="rounded-md border border-dashed border-slate-300 bg-slate-50/70 px-3 py-2 text-sm text-slate-700"
      >
        <h4 className="text-sm font-semibold text-slate-900">
          Derived acquisition history
        </h4>
        <p className="mt-1">
          Performance is UNKNOWN: this response does not carry the derived
          block. Absence is not zero history. The region directory row omits
          performance by contract (D-72); open the detail to request it.
        </p>
      </section>
    );
  }

  const noHistory = performance.closed_case_count <= 0;
  const rateKnown = !noHistory;
  const rate = rateKnown
    ? Math.round((performance.success_count / performance.closed_case_count) * 100)
    : null;
  const leadKnown =
    performance.lead_time_case_count > 0 &&
    performance.average_lead_time_hours !== null;

  return (
    <section
      aria-label="Derived contractor performance"
      className="rounded-md border border-slate-200 bg-white px-3 py-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-semibold text-slate-900">
          Derived acquisition history
        </h4>
        <Badge tone="neutral" className="border-dashed">
          Context only — not eligibility or rank
        </Badge>
      </div>
      <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
        Derived from this contractor&apos;s awarded, CLOSED cases in the {mode}{' '}
        namespace. Every figure carries its case count as the denominator. It
        never changes approval, eligibility, shortlist rank or a compliance
        decision.
      </p>

      {noHistory ? (
        <div className="mt-3 rounded-md border border-dashed border-slate-300 bg-slate-50/70 px-3 py-2">
          <p className="text-sm font-semibold text-slate-800">
            UNKNOWN — no closed awarded case
          </p>
          <p className="mt-0.5 text-xs text-slate-600">
            Closed-case denominator: <span className="font-mono">0</span>. The
            acquired volume, success rate and average lead time are UNKNOWN, not
            zero and not “n/a”.
          </p>
        </div>
      ) : (
        <dl className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Acquired volume
            </dt>
            <dd className="mt-0.5 text-sm text-slate-900">
              {formatVolume(performance.acquired_volume_m3)}
            </dd>
          </div>
          <div>
            <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Closed cases
            </dt>
            <dd className="mt-0.5 text-sm text-slate-900">
              {`${performance.closed_case_count} closed awarded case${
                performance.closed_case_count === 1 ? '' : 's'
              }`}
            </dd>
          </div>
          <div>
            <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Success rate
            </dt>
            <dd className="mt-0.5 text-sm text-slate-900">
              <span className="font-semibold">
                {rateKnown ? `${rate}%` : 'UNKNOWN'}
              </span>{' '}
              <span className="text-xs text-slate-600">
                ({performance.success_count}/{performance.closed_case_count} closed
                cases)
              </span>
            </dd>
          </div>
          <div>
            <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Average lead time
            </dt>
            <dd className="mt-0.5 text-sm text-slate-900">
              <span className="font-semibold">
                {leadKnown ? formatHours(performance.average_lead_time_hours) : 'UNKNOWN'}
              </span>
              <span className="mt-0.5 block text-xs text-slate-600">
                {leadKnown
                  ? `${performance.lead_time_case_count} of ${performance.closed_case_count} closed cases have a lead time`
                  : `0 of ${performance.closed_case_count} closed cases have a lead time`}
              </span>
            </dd>
          </div>
        </dl>
      )}

      <p className="mt-3 text-[11px] leading-relaxed text-slate-500">
        <Link
          to={`/global/contractors?contractor=${encodeURIComponent(contractorId)}${
            mode === 'REPLAY' ? '&mode=REPLAY' : ''
          }`}
          className="font-medium text-brand-800 underline underline-offset-4 hover:text-brand-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
        >
          Compare this contractor across regions in the global Contractors tab
        </Link>
        . The global figure is a permitted-region union, never presented as a
        global total.
      </p>
    </section>
  );
}

export function ContractorsPage() {
  const { region } = useActiveRegion();
  const [searchParams, setSearchParams] = useSearchParams();
  const mode = modeFromParams(searchParams);

  const [regionId, setRegionId] = useState<string | null>(null);
  const [regionFailure, setRegionFailure] = useState<LoadFailure | null>(null);
  const [regionReloadKey, setRegionReloadKey] = useState(0);

  const [draft, setDraft] = useState<FilterDraft>({ ...EMPTY_FILTERS });
  const [applied, setApplied] = useState<FilterDraft>({ ...EMPTY_FILTERS });
  const [directory, setDirectory] = useState<Loadable<ContractorListResponse>>({
    kind: 'idle',
  });
  const [directoryReloadKey, setDirectoryReloadKey] = useState(0);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<Loadable<ContractorDetailWithPerformance>>({
    kind: 'idle',
  });
  const [detailReloadKey, setDetailReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setRegionId(null);
    setRegionFailure(null);
    setDirectory({ kind: 'idle' });
    setSelectedId(null);
    setDetail({ kind: 'idle' });

    // Region resolution pins the namespace; the record list and detail carry
    // the same explicit `mode` so LIVE and REPLAY are never mixed.
    requestJson<Array<{ id: string; code: string }>>(`/regions?mode=${mode}`, {
      fallbackMessage: 'The region service could not be reached.',
    })
      .then((regions) => {
        if (cancelled) return;
        const match = regions.find((item) => item.code === region.code);
        if (!match) {
          setRegionFailure({
            message: `The region service did not return ${region.code} in the ${mode} namespace. No contractor data is shown.`,
            code: 'REGION_NOT_RESOLVED',
          });
          return;
        }
        setRegionId(match.id);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setRegionFailure(toFailure(error));
      });

    return () => {
      cancelled = true;
    };
  }, [region.code, regionReloadKey, mode]);

  useEffect(() => {
    if (!regionId) return undefined;
    const controller = new AbortController();
    setDirectory({ kind: 'loading' });
    loadDirectory(regionId, applied, mode, controller.signal)
      .then((data) => setDirectory({ kind: 'loaded', data }))
      .catch((error: unknown) => {
        if (isAbort(error)) return;
        setDirectory({ kind: 'error', failure: toFailure(error) });
      });
    return () => controller.abort();
  }, [regionId, applied, directoryReloadKey, mode]);

  useEffect(() => {
    if (!selectedId) {
      setDetail({ kind: 'idle' });
      return undefined;
    }
    const controller = new AbortController();
    setDetail({ kind: 'loading' });
    loadContractor(selectedId, mode, controller.signal)
      .then((data) => setDetail({ kind: 'loaded', data }))
      .catch((error: unknown) => {
        if (isAbort(error)) return;
        setDetail({ kind: 'error', failure: toFailure(error) });
      });
    return () => controller.abort();
  }, [selectedId, detailReloadKey, mode]);

  const status = headerStatus(regionFailure, directory);
  const partial =
    directory.kind === 'loaded' &&
    directory.data.count !== directory.data.items.length;

  function changeMode(next: Mode) {
    const nextParams = new URLSearchParams(searchParams);
    if (next === 'LIVE') nextParams.delete('mode');
    else nextParams.set('mode', next);
    setSearchParams(nextParams, { replace: true });
    setSelectedId(null);
    setDetail({ kind: 'idle' });
  }

  function selectContractor(contractorId: string) {
    setSelectedId((current) => (current === contractorId ? null : contractorId));
  }

  function applyFilters() {
    setApplied({ ...draft });
  }

  function resetFilters() {
    setDraft({ ...EMPTY_FILTERS });
    setApplied({ ...EMPTY_FILTERS });
  }

  return (
    <>
      <PageHeader
        eyebrow="Contractor directory"
        title="Contractors"
        help="Fictional counterparties, coverage, capabilities and manual contact history for the selected region, plus derived acquisition context."
        region={region}
        status={status}
        mode={mode}
      />

      <div className="mb-4 rounded-lg border border-slate-200 border-l-4 border-l-sky-500 bg-white/95 px-4 py-3 text-xs leading-relaxed text-slate-700 shadow-panel">
        <p>
          <span className="font-semibold text-slate-900">
            Eligibility is data, not a recommendation.
          </span>{' '}
          Approval status and coverage are stored CRM facts, not a shortlist.
          Directory presence is not availability, and no record authorises
          outreach on its own. Derived acquisition history is context only; it
          never changes approval, eligibility or shortlist rank.
        </p>
        <p className="mt-1 text-slate-600">
          All contractors, contacts and cooperation histories are fictional
          demonstration data. Nested lists exclude contractors with no coverage
          in this region.
        </p>
      </div>

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-md border border-slate-200 bg-white px-4 py-3 shadow-panel">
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
        <div className="flex flex-wrap items-center gap-2">
          <ModeBadge mode={mode} />
          <Link
            to={`/global/contractors${mode === 'REPLAY' ? '?mode=REPLAY' : ''}`}
            className="text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          >
            Compare across regions in the global Contractors tab
          </Link>
        </div>
      </div>

      {mode === 'REPLAY' ? (
        <div className="mb-4 rounded-md border border-amber-300 bg-amber-50/70 px-4 py-3 text-xs leading-relaxed text-amber-950">
          <Badge tone="warning">REPLAY</Badge>{' '}
          <span className="font-semibold">
            Replay namespace — separate from LIVE.
          </span>{' '}
          Coverage and derived performance come only from REPLAY records in this
          view.
        </div>
      ) : null}

      <Panel
        id="contractor-directory"
        title="Directory"
        help="Filter by approval status, capability, language or free-text search. The region comes from the persistent region tab; the directory row omits performance by contract (D-72), so open the detail for the derived history."
        actions={
          directory.kind === 'loaded' ? (
            <span className="text-xs font-medium text-slate-600">
              {directory.data.count} record{directory.data.count === 1 ? '' : 's'}
            </span>
          ) : null
        }
      >
        {regionFailure ? (
          <ErrorState
            title="Region scope unavailable"
            message={regionFailure.message}
            requestId={regionFailure.requestId}
            onRetry={() => setRegionReloadKey((value) => value + 1)}
          />
        ) : !regionId ? (
          <UnknownState
            title="Region scope not resolved"
            description={`Contractor records for ${region.name} cannot be requested until the region service returns a region identifier. No empty directory is implied.`}
          />
        ) : (
          <>
            <ContractorFilterBar
              value={draft}
              onChange={setDraft}
              onSubmit={applyFilters}
              onReset={resetFilters}
              disabled={directory.kind === 'loading'}
            />

            {partial ? (
              <div className="mb-3">
                <PartialState
                  title="Response count does not match the returned rows"
                  description={`The API reported ${directory.kind === 'loaded' ? directory.data.count : 0} record(s) but returned ${directory.kind === 'loaded' ? directory.data.items.length : 0} row(s). Only the returned rows are shown; treat the directory as PARTIAL.`}
                  missing={['The directory count and row count disagree']}
                />
              </div>
            ) : null}

            {directory.kind === 'loading' || directory.kind === 'idle' ? (
              <LoadingState label="contractor directory" />
            ) : directory.kind === 'error' ? (
              <ErrorState
                title="Contractor directory unavailable"
                message={directory.failure.message}
                requestId={directory.failure.requestId}
                onRetry={() => setDirectoryReloadKey((value) => value + 1)}
              />
            ) : directory.data.items.length === 0 ? (
              <EmptyState
                title="No contractors match these filters"
                description={`No records match the selected filters in ${region.name}. An empty result does not prove that no eligible contractor exists; shortlist eligibility is evaluated per case with verified evidence.`}
              />
            ) : (
              <ContractorTable
                items={directory.data.items}
                regionName={directory.data.region.name}
                selectedId={selectedId}
                onSelect={selectContractor}
              />
            )}
          </>
        )}
      </Panel>

      {selectedId ? (
        <div className="mt-4">
          <Panel
            id="contractor-detail"
            title="Contractor detail"
            help="Read-only directory record. Qualification and capability verification requires an evidence reference; derived performance is context only."
            actions={
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setSelectedId(null)}
              >
                Close
              </Button>
            }
          >
            {detail.kind === 'loading' || detail.kind === 'idle' ? (
              <LoadingState label="contractor detail" />
            ) : detail.kind === 'error' ? (
              <ErrorState
                title="Contractor detail unavailable"
                message={detail.failure.message}
                requestId={detail.failure.requestId}
                onRetry={() => setDetailReloadKey((value) => value + 1)}
              />
            ) : (
              <div className="space-y-5">
                <ContractorDetailPanel detail={detail.data} />
                <PerformanceBlock
                  performance={detail.data.performance}
                  mode={mode}
                  contractorId={detail.data.id}
                />
              </div>
            )}
          </Panel>
        </div>
      ) : null}
    </>
  );
}
