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
import { fetchGlobalCases, type OverviewCasesResponse } from '@/lib/apiGlobal';
import { modeFromSearch } from '@/components/layout/globalNav';
import { SectionChangeLog } from '@/changes/SectionChangeLog';
import { CaseTable } from '@/pages/global/cases/CaseTable';
import {
  DEFAULT_OUTCOME_GROUP,
  OUTCOME_OPTIONS,
  outcomeFromSearch,
  outcomeOption,
  pageWindow,
} from '@/pages/global/cases/model';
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
 * Global Cases (T1-38, specs/08 §4.5, D-60/D-64).
 *
 * Read-only cross-region list driven by the server-derived outcome group. The
 * switch sends `outcome_group` and renders the row's `outcome` verbatim; the
 * browser never re-derives an outcome from `status`. Every row deep-links to
 * the region case page that owns its actions.
 */
export function GlobalCasesPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const mode = modeFromSearch(searchParams.toString());
  const outcomeGroup = outcomeFromSearch(searchParams.toString());
  const regionId = searchParams.get('region_id') ?? '';
  const speciesId = searchParams.get('species_id') ?? '';
  const page = pageFromSearch(searchParams.toString());

  const directory = useRegionDirectory(mode);
  const [reload, setReload] = useState(0);
  const [result, setResult] = useState<Loadable<OverviewCasesResponse>>({
    kind: 'loading',
  });
  const [speciesDraft, setSpeciesDraft] = useState(speciesId);

  useEffect(() => {
    setSpeciesDraft(speciesId);
  }, [speciesId]);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    setResult({ kind: 'loading' });

    fetchGlobalCases(
      {
        mode,
        outcomeGroup,
        regionId: regionId || undefined,
        speciesId: speciesId || undefined,
        page,
        pageSize: PAGE_SIZE,
      },
      controller.signal,
    )
      .then((data) => {
        if (!cancelled) setResult({ kind: 'loaded', data });
      })
      .catch((error: unknown) => {
        if (cancelled || isAbort(error)) return;
        setResult({ kind: 'error', failure: toFailure(error) });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [mode, outcomeGroup, regionId, speciesId, page, reload]);

  const data = result.kind === 'loaded' ? result.data : null;
  const scope = data?.scope ?? null;
  const coverageLabel = scopeLabel(scope);
  const emptyScope = scopeIsEmpty(scope);

  const changeOutcome = (next: (typeof OUTCOME_OPTIONS)[number]['value']) => {
    patchSearchParams(searchParams, setSearchParams, {
      outcome_group: next === DEFAULT_OUTCOME_GROUP ? undefined : next,
      page: undefined,
    });
  };

  const changeRegion = (next: string) => {
    patchSearchParams(searchParams, setSearchParams, {
      region_id: next || undefined,
      page: undefined,
    });
  };

  const applySpecies = () => {
    patchSearchParams(searchParams, setSearchParams, {
      species_id: speciesDraft.trim() || undefined,
      page: undefined,
    });
  };

  const clearFilters = () => {
    setSpeciesDraft('');
    patchSearchParams(searchParams, setSearchParams, {
      region_id: undefined,
      species_id: undefined,
      page: undefined,
    });
  };

  const goToPage = (next: number) => {
    patchSearchParams(searchParams, setSearchParams, {
      page: next <= 1 ? undefined : next,
    });
  };

  const filterActive = regionId !== '' || speciesId !== '';
  const pager = data ? pageWindow(data.page, data.page_size, data.total) : null;
  const option = outcomeOption(outcomeGroup);

  return (
    <div data-testid="global-cases-page">
      <PageHeader
        eyebrow="Global reporting · read-only"
        title="Global cases"
        help="Cases across your permitted regions, grouped by the server-derived outcome. Every row opens the region case page that owns transitions, approvals and awards; nothing here mutates a case."
        status={headerStatus(result)}
        mode={data?.mode ?? mode}
        actions={
          coverageLabel ? (
            <Badge tone={scope && !scope.scope_complete ? 'warning' : 'neutral'}>
              {coverageLabel}
            </Badge>
          ) : undefined
        }
      />

      {result.kind === 'loading' ? (
        <LoadingState label="global cases" />
      ) : result.kind === 'error' ? (
        <ErrorState
          title="Global cases could not be loaded"
          message={result.failure.message}
          requestId={result.failure.requestId}
          onRetry={() => setReload((value) => value + 1)}
        />
      ) : data && scope ? (
        emptyScope ? (
          <EmptyScopeReport scope={scope} reportName="cases" />
        ) : (
          <div className="space-y-4">
            <section
              aria-label="Case filters"
              className="flex flex-wrap items-end gap-3 rounded-lg border border-slate-200/90 bg-white px-3 py-2.5"
            >
              <div>
                <span className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  Outcome
                </span>
                <div
                  role="group"
                  aria-label="Outcome group"
                  className="inline-flex rounded-md border border-slate-300 bg-slate-50 p-0.5"
                >
                  {OUTCOME_OPTIONS.map((choice) => (
                    <button
                      key={choice.value}
                      type="button"
                      aria-pressed={choice.value === outcomeGroup}
                      onClick={() => changeOutcome(choice.value)}
                      className={
                        choice.value === outcomeGroup
                          ? 'rounded bg-white px-2.5 py-1 text-xs font-semibold text-brand-950 shadow-sm ring-1 ring-brand-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600'
                          : 'rounded px-2.5 py-1 text-xs font-medium text-slate-600 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600'
                      }
                    >
                      {choice.label}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label
                  htmlFor="cases-region-filter"
                  className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                >
                  Region
                </label>
                <select
                  id="cases-region-filter"
                  value={regionId}
                  onChange={(event) => changeRegion(event.target.value)}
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

              <form
                className="flex items-end gap-2"
                onSubmit={(event) => {
                  event.preventDefault();
                  applySpecies();
                }}
              >
                <div>
                  <label
                    htmlFor="cases-species-filter"
                    className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                  >
                    Species ID (UUID)
                  </label>
                  <input
                    id="cases-species-filter"
                    value={speciesDraft}
                    onChange={(event) => setSpeciesDraft(event.target.value)}
                    placeholder="Only cases with this species line"
                    className="min-h-8 w-64 rounded-md border border-slate-300 bg-white px-2 py-1 font-mono text-xs text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                  />
                </div>
                <Button type="submit" size="sm" variant="secondary">
                  Apply
                </Button>
              </form>

              {filterActive ? (
                <Button size="sm" variant="ghost" onClick={clearFilters}>
                  Clear filters
                </Button>
              ) : null}
            </section>

            <GlobalScopeSummary
              scope={scope}
              records={directory.records}
              permittedCodes={directory.permittedCodes}
              pending={directory.pending}
            />

            <ReportGeneratedLine
              generatedAt={data.generated_at}
              mode={data.mode}
              label={`Global ${option.label.toLowerCase()} cases`}
            />

            {data.outcome_group !== outcomeGroup ? (
              <PartialState
                title="The server returned a different outcome group"
                description={`Requested "${outcomeGroup}", the envelope reports "${data.outcome_group}". The server value is authoritative and the rows are shown as returned.`}
              />
            ) : null}

            {directory.failure ? (
              <PartialState
                title="Region codes could not be resolved"
                description={`${directory.failure.message} Region ids still come from the report envelope; no code or name is guessed.`}
              />
            ) : null}

            {data.items.length > 0 ? (
              <CaseTable rows={data.items} mode={mode} />
            ) : data.total > 0 ? (
              <EmptyState
                title="No row on this page"
                description={`The report total is ${data.total}, but page ${data.page} has no row. Return to page 1; this is not an all-clear.`}
                action={
                  <Button size="sm" variant="secondary" onClick={() => goToPage(1)}>
                    Back to page 1
                  </Button>
                }
              />
            ) : (
              <EmptyState
                title={`No ${option.label.toLowerCase()} case in this reporting scope`}
                description={`The server returned no ${option.outcome} case for these filters. This is an empty result, not an all-clear, and it does not mean no case exists outside your permitted regions.`}
              />
            )}

            {pager ? (
              <div
                data-testid="cases-pager"
                className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200/90 bg-white px-3 py-2 text-xs text-slate-700"
              >
                <p>
                  {pager.total === 0
                    ? 'No rows'
                    : `Rows ${pager.first}–${pager.last} of ${pager.total}`}{' '}
                  · page {pager.page} · page size {pager.pageSize}
                </p>
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={!pager.hasPrevious}
                    onClick={() => goToPage(pager.page - 1)}
                  >
                    Previous page
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={!pager.hasNext}
                    onClick={() => goToPage(pager.page + 1)}
                  >
                    Next page
                  </Button>
                </div>
              </div>
            ) : null}

            <ReadOnlyNote />
          </div>
        )
      ) : null}

      <SectionChangeLog section="case" mode={mode} />
    </div>
  );
}
