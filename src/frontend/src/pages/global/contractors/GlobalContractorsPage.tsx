import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { PageHeader } from '@/components/ui/PageHeader';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PartialState,
} from '@/components/states';
import {
  fetchGlobalContractorDetail,
  fetchGlobalContractors,
  type OverviewContractorDetailResponse,
  type OverviewContractorsResponse,
} from '@/lib/apiGlobal';
import { modeFromSearch } from '@/components/layout/globalNav';
import { ContractorDetail } from '@/pages/global/contractors/ContractorDetail';
import { ContractorTable } from '@/pages/global/contractors/ContractorTable';
import {
  APPROVAL_OPTIONS,
  approvalFromSearch,
} from '@/pages/global/contractors/model';
import { useRegionDirectory } from '@/pages/global/useRegionDirectory';
import { EmptyScopeReport, GlobalScopeSummary, ReadOnlyNote, ReportGeneratedLine } from '@/pages/global/reportingViews';
import {
  headerStatus,
  isAbort,
  pageFromSearch,
  patchSearchParams,
  scopeIsEmpty,
  scopeLabel,
  toFailure,
  type Loadable,
} from '@/pages/global/reporting';

const PAGE_SIZE = 25;

/**
 * Global Contractors (T1-38, specs/08 §4.6, D-60/D-64).
 *
 * List and detail are both read-only projections. Acquisition figures come only
 * from awarded, closed cases and always show their denominator; no history is
 * UNKNOWN, never zero. `?contractor=` selects the detail so a link is
 * deep-linkable without adding a new route.
 */
export function GlobalContractorsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const mode = modeFromSearch(searchParams.toString());
  const approvalStatus = approvalFromSearch(searchParams.toString());
  const regionId = searchParams.get('region_id') ?? '';
  const q = searchParams.get('q') ?? '';
  const page = pageFromSearch(searchParams.toString());
  const selectedId = searchParams.get('contractor') ?? '';

  const directory = useRegionDirectory(mode);
  const [queryDraft, setQueryDraft] = useState(q);
  const [listReload, setListReload] = useState(0);
  const [detailReload, setDetailReload] = useState(0);
  const [list, setList] = useState<Loadable<OverviewContractorsResponse>>({
    kind: 'loading',
  });
  const [detail, setDetail] = useState<Loadable<OverviewContractorDetailResponse>>({
    kind: 'idle',
  });

  useEffect(() => {
    setQueryDraft(q);
  }, [q]);

  useEffect(() => {
    if (selectedId) return;
    let cancelled = false;
    const controller = new AbortController();
    setList({ kind: 'loading' });

    fetchGlobalContractors(
      {
        mode,
        q: q || undefined,
        approvalStatus: approvalStatus || undefined,
        regionId: regionId || undefined,
        page,
        pageSize: PAGE_SIZE,
      },
      controller.signal,
    )
      .then((data) => {
        if (!cancelled) setList({ kind: 'loaded', data });
      })
      .catch((error: unknown) => {
        if (cancelled || isAbort(error)) return;
        setList({ kind: 'error', failure: toFailure(error) });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [selectedId, mode, q, approvalStatus, regionId, page, listReload]);

  useEffect(() => {
    if (!selectedId) {
      setDetail({ kind: 'idle' });
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setDetail({ kind: 'loading' });

    fetchGlobalContractorDetail(
      {
        mode,
        contractorId: selectedId,
        regionId: regionId || undefined,
        page: 1,
        pageSize: 50,
      },
      controller.signal,
    )
      .then((data) => {
        if (!cancelled) setDetail({ kind: 'loaded', data });
      })
      .catch((error: unknown) => {
        if (cancelled || isAbort(error)) return;
        setDetail({ kind: 'error', failure: toFailure(error) });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [selectedId, mode, regionId, detailReload]);

  const listData = list.kind === 'loaded' ? list.data : null;
  const detailData = detail.kind === 'loaded' ? detail.data : null;
  const scope = detailData?.scope ?? listData?.scope ?? null;
  const coverageLabel = scopeLabel(scope);
  const emptyScope = scopeIsEmpty(scope);

  const changeParam = (patch: Record<string, string | number | undefined>) => {
    patchSearchParams(searchParams, setSearchParams, {
      ...patch,
      page: undefined,
      contractor: undefined,
    });
  };

  const goToPage = (next: number) => {
    patchSearchParams(searchParams, setSearchParams, {
      page: next <= 1 ? undefined : next,
    });
  };

  const filterActive = regionId !== '' || approvalStatus !== '' || q !== '';

  return (
    <div data-testid="global-contractors-page">
      <PageHeader
        eyebrow="Global reporting · read-only"
        title="Global contractors"
        help="Contractors with coverage in your permitted regions. Acquisition history is derived from awarded, closed cases and is context only — it never changes approval, eligibility or rank."
        status={headerStatus(selectedId ? detail : list)}
        mode={detailData?.mode ?? listData?.mode ?? mode}
        actions={
          coverageLabel ? (
            <Badge tone={scope && !scope.scope_complete ? 'warning' : 'neutral'}>
              {coverageLabel}
            </Badge>
          ) : undefined
        }
      />

      {selectedId ? (
        detail.kind === 'loading' ? (
          <LoadingState label="contractor history" />
        ) : detail.kind === 'error' ? (
          <div className="space-y-3">
            <ErrorState
              title="Contractor history could not be loaded"
              message={detail.failure.message}
              requestId={detail.failure.requestId}
              onRetry={() => setDetailReload((value) => value + 1)}
            />
            <Button size="sm" variant="secondary" onClick={() => changeParam({})}>
              Back to contractors
            </Button>
          </div>
        ) : detailData ? (
          emptyScope ? (
            <EmptyScopeReport scope={detailData.scope} reportName="contractor" />
          ) : (
            <div className="space-y-3">
              <GlobalScopeSummary
                scope={detailData.scope}
                records={directory.records}
                permittedCodes={directory.permittedCodes}
                pending={directory.pending}
              />
              <ContractorDetail
                detail={detailData}
                mode={mode}
                onClose={() => changeParam({})}
              />
            </div>
          )
        ) : null
      ) : list.kind === 'loading' ? (
        <LoadingState label="global contractors" />
      ) : list.kind === 'error' ? (
        <ErrorState
          title="Global contractors could not be loaded"
          message={list.failure.message}
          requestId={list.failure.requestId}
          onRetry={() => setListReload((value) => value + 1)}
        />
      ) : listData ? (
        emptyScope ? (
          <EmptyScopeReport scope={listData.scope} reportName="contractors" />
        ) : (
          <div className="space-y-4">
            <section
              aria-label="Contractor filters"
              className="flex flex-wrap items-end gap-3 rounded-lg border border-slate-200/90 bg-white px-3 py-2.5"
            >
              <form
                className="flex items-end gap-2"
                onSubmit={(event) => {
                  event.preventDefault();
                  changeParam({ q: queryDraft.trim() || undefined });
                }}
              >
                <div>
                  <label
                    htmlFor="contractors-q"
                    className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                  >
                    Search
                  </label>
                  <input
                    id="contractors-q"
                    value={queryDraft}
                    onChange={(event) => setQueryDraft(event.target.value)}
                    placeholder="Name or contractor reference"
                    className="min-h-8 w-56 rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                  />
                </div>
                <Button type="submit" size="sm" variant="secondary">
                  Search
                </Button>
              </form>

              <div>
                <label
                  htmlFor="contractors-approval"
                  className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                >
                  Approval status
                </label>
                <select
                  id="contractors-approval"
                  value={approvalStatus}
                  onChange={(event) =>
                    changeParam({ approval_status: event.target.value || undefined })
                  }
                  className="min-h-8 rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                >
                  <option value="">All statuses</option>
                  {APPROVAL_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label
                  htmlFor="contractors-region"
                  className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                >
                  Coverage region
                </label>
                <select
                  id="contractors-region"
                  value={regionId}
                  onChange={(event) =>
                    changeParam({ region_id: event.target.value || undefined })
                  }
                  className="min-h-8 rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                >
                  <option value="">All included regions</option>
                  {directory.records.map((record) => (
                    <option key={record.id} value={record.id}>
                      {record.code} — {record.name}
                    </option>
                  ))}
                </select>
              </div>

              {filterActive ? (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setQueryDraft('');
                    changeParam({
                      q: undefined,
                      approval_status: undefined,
                      region_id: undefined,
                    });
                  }}
                >
                  Clear filters
                </Button>
              ) : null}
            </section>

            <GlobalScopeSummary
              scope={listData.scope}
              records={directory.records}
              permittedCodes={directory.permittedCodes}
              pending={directory.pending}
            />

            <ReportGeneratedLine
              generatedAt={listData.generated_at}
              mode={listData.mode}
              label="Contractor report"
            />

            <p
              role="note"
              className="rounded-md border border-amber-200 bg-amber-50/60 px-3 py-2 text-xs leading-relaxed text-amber-950"
            >
              Acquisition history is derived from awarded, closed cases and is
              shown with its case-count denominator. It is context only: it never
              changes approval status, eligibility, shortlist rank, priority or a
              compliance decision. Contractor data is fictional.
            </p>

            {directory.failure ? (
              <PartialState
                title="Region names could not be resolved"
                description={`${directory.failure.message} Coverage codes still come from the report rows; no code is guessed.`}
              />
            ) : null}

            {listData.items.length > 0 ? (
              <ContractorTable rows={listData.items} mode={mode} />
            ) : (
              <EmptyState
                title="No contractor matches these filters"
                description="The server returned no contractor with coverage in the included regions. An empty list is not a claim that no contractor exists outside your scope."
              />
            )}

            <div
              data-testid="contractors-pager"
              className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200/90 bg-white px-3 py-2 text-xs text-slate-700"
            >
              <p>
                {listData.total === 0
                  ? 'No rows'
                  : `Rows ${listData.page === 1 ? 1 : (listData.page - 1) * listData.page_size + 1}–${Math.min(
                      listData.total,
                      listData.page * listData.page_size,
                    )} of ${listData.total}`}{' '}
                · page {listData.page}
              </p>
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={listData.page <= 1}
                  onClick={() => goToPage(listData.page - 1)}
                >
                  Previous page
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={listData.page * listData.page_size >= listData.total}
                  onClick={() => goToPage(listData.page + 1)}
                >
                  Next page
                </Button>
              </div>
            </div>

            <ReadOnlyNote />
          </div>
        )
      ) : null}
    </div>
  );
}
