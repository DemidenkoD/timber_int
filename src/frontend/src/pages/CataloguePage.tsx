import { useEffect, useState } from 'react';
import { PageHeader } from '@/components/ui/PageHeader';
import { Panel } from '@/components/ui/Panel';
import { Button } from '@/components/ui/Button';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  UnknownState,
} from '@/components/states';
import type { DataStatus } from '@/components/states/data-status';
import { ApiError, getRegions } from '@/lib/api';
import {
  fetchRegionSpecies,
  fetchSpeciesDetail,
  type CatalogueDetailResponse,
  type CatalogueListResponse,
} from '@/pages/catalogue/api';
import { CatalogueFilters } from '@/pages/catalogue/CatalogueFilters';
import { CatalogueTable } from '@/pages/catalogue/CatalogueTable';
import { ImportPanel } from '@/pages/catalogue/ImportPanel';
import { SpeciesDetailPanel } from '@/pages/catalogue/SpeciesDetailPanel';
import {
  EMPTY_FILTERS,
  PAGE_SIZE,
  toApiFilters,
  type FilterDraft,
} from '@/pages/catalogue/filters';
import { useAuth } from '@/state/auth';
import { useActiveRegion } from '@/state/region';

interface LoadFailure {
  message: string;
  requestId?: string;
}

type Loadable<T> =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'loaded'; data: T }
  | { kind: 'error'; failure: LoadFailure };

function toFailure(error: unknown): LoadFailure {
  if (error instanceof ApiError) {
    return { message: error.message, requestId: error.requestId };
  }
  return { message: 'The catalogue service could not be reached.' };
}

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

function headerStatus(
  regionFailure: LoadFailure | null,
  catalogue: Loadable<CatalogueListResponse>,
): DataStatus {
  if (regionFailure || catalogue.kind === 'error') return 'ERROR';
  if (catalogue.kind === 'loaded') return 'FRESH';
  return 'UNKNOWN';
}

function canImportCatalogue(roles: string[] | undefined): boolean {
  const normalized = (roles ?? []).map((role) => role.toLowerCase());
  return normalized.includes('admin') || normalized.includes('manager');
}

export function CataloguePage() {
  const { region } = useActiveRegion();
  const auth = useAuth();

  const [regionId, setRegionId] = useState<string | null>(null);
  const [regionFailure, setRegionFailure] = useState<LoadFailure | null>(null);
  const [regionReloadKey, setRegionReloadKey] = useState(0);

  const [draft, setDraft] = useState<FilterDraft>({ ...EMPTY_FILTERS });
  const [applied, setApplied] = useState<FilterDraft>({ ...EMPTY_FILTERS });
  const [page, setPage] = useState(1);
  const [catalogue, setCatalogue] = useState<Loadable<CatalogueListResponse>>({
    kind: 'idle',
  });
  const [catalogueReloadKey, setCatalogueReloadKey] = useState(0);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<Loadable<CatalogueDetailResponse>>({
    kind: 'idle',
  });
  const [detailReloadKey, setDetailReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setRegionId(null);
    setRegionFailure(null);
    setCatalogue({ kind: 'idle' });
    setSelectedId(null);
    setDetail({ kind: 'idle' });
    setPage(1);

    getRegions('LIVE')
      .then((regions) => {
        if (cancelled) return;
        const match = regions.find(
          (item: { code: string }) => item.code === region.code,
        );
        if (!match) {
          setRegionFailure({
            message: `The region service did not return ${region.code}. No catalogue data is shown.`,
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
  }, [region.code, regionReloadKey]);

  useEffect(() => {
    if (!regionId) return undefined;
    const controller = new AbortController();
    setCatalogue({ kind: 'loading' });
    fetchRegionSpecies(regionId, toApiFilters(applied, page), controller.signal)
      .then((data) => setCatalogue({ kind: 'loaded', data }))
      .catch((error: unknown) => {
        if (isAbort(error)) return;
        setCatalogue({ kind: 'error', failure: toFailure(error) });
      });
    return () => controller.abort();
  }, [regionId, applied, page, catalogueReloadKey]);

  useEffect(() => {
    if (!regionId || !selectedId) {
      setDetail({ kind: 'idle' });
      return undefined;
    }
    const controller = new AbortController();
    setDetail({ kind: 'loading' });
    fetchSpeciesDetail(regionId, selectedId, controller.signal)
      .then((data) => setDetail({ kind: 'loaded', data }))
      .catch((error: unknown) => {
        if (isAbort(error)) return;
        setDetail({ kind: 'error', failure: toFailure(error) });
      });
    return () => controller.abort();
  }, [regionId, selectedId, detailReloadKey]);

  const status = headerStatus(regionFailure, catalogue);
  const total = catalogue.kind === 'loaded' ? catalogue.data.total : 0;
  const lastPage = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const importAllowed = canImportCatalogue(auth.user?.roles);

  function applyFilters() {
    setApplied({ ...draft });
    setPage(1);
  }

  function resetFilters() {
    setDraft({ ...EMPTY_FILTERS });
    setApplied({ ...EMPTY_FILTERS });
    setPage(1);
  }

  function selectSpecies(speciesId: string) {
    setSelectedId((current) => (current === speciesId ? null : speciesId));
  }

  return (
    <>
      <PageHeader
        eyebrow="Timber catalogue"
        title="Timber catalogue"
        help="Species names, broad regional presence and dated regulatory references. Catalogue presence is not supply and not legal eligibility."
        region={region}
        status={status}
      />

      <div className="mb-4 rounded-lg border border-slate-200 border-l-4 border-l-sky-500 bg-white/95 px-4 py-3 text-xs leading-relaxed text-slate-700 shadow-panel">
        <p>
          <span className="font-semibold text-slate-900">
            Catalogue presence ≠ supply ≠ legal eligibility.
          </span>{' '}
          Regional presence is broad and informational; it is not commercial
          availability and it is not a legal determination. A species with no
          regional record is not shown here, but an absent record is not
          evidence that the species is absent from the region.
        </p>
        <p className="mt-1 text-slate-600">
          CITES and conservation values are displayed only with their source and
          review date. Missing values render as <strong>UNKNOWN</strong>. Exact
          occurrence coordinates are never collected.
        </p>
      </div>

      <Panel
        id="catalogue-records"
        title="Species in this region"
        help="Only species with a broad regional presence row for the active tab are listed. The region comes from the persistent region tab."
        actions={
          catalogue.kind === 'loaded' ? (
            <span className="text-xs font-medium text-slate-600">
              {catalogue.data.total} record{catalogue.data.total === 1 ? '' : 's'}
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
            description={`Catalogue records for ${region.name} cannot be requested until the region service returns a region identifier. No empty catalogue is implied.`}
          />
        ) : (
          <>
            <CatalogueFilters
              value={draft}
              onChange={setDraft}
              onSubmit={applyFilters}
              onReset={resetFilters}
              disabled={catalogue.kind === 'loading'}
            />

            {catalogue.kind === 'loading' || catalogue.kind === 'idle' ? (
              <LoadingState label="timber catalogue" />
            ) : catalogue.kind === 'error' ? (
              <ErrorState
                title="Catalogue unavailable"
                message={catalogue.failure.message}
                requestId={catalogue.failure.requestId}
                onRetry={() => setCatalogueReloadKey((value) => value + 1)}
              />
            ) : catalogue.data.items.length === 0 ? (
              <EmptyState
                title="No species match these filters"
                description={`No catalogue records match the selected filters in ${region.name}. An empty result does not prove that no species is present; it only means no broad regional record matches.`}
              />
            ) : (
              <>
                <CatalogueTable
                  items={catalogue.data.items}
                  regionName={catalogue.data.region.name}
                  selectedId={selectedId}
                  onSelect={selectSpecies}
                />
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
                  <span>
                    Page {catalogue.data.page} of {lastPage} · showing{' '}
                    {catalogue.data.count} of {catalogue.data.total}
                  </span>
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={page <= 1}
                      onClick={() => setPage((value) => Math.max(1, value - 1))}
                    >
                      Previous
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={page >= lastPage}
                      onClick={() => setPage((value) => value + 1)}
                    >
                      Next
                    </Button>
                  </div>
                </div>
              </>
            )}
          </>
        )}
      </Panel>

      {selectedId ? (
        <div className="mt-4">
          <Panel
            id="catalogue-detail"
            title="Species detail"
            help="Region-scoped broad presence, informational regulatory references and an explicit separation of presence, supply and legal eligibility."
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
              <LoadingState label="species detail" />
            ) : detail.kind === 'error' ? (
              <ErrorState
                title="Species detail unavailable"
                message={detail.failure.message}
                requestId={detail.failure.requestId}
                onRetry={() => setDetailReloadKey((value) => value + 1)}
              />
            ) : (
              <SpeciesDetailPanel detail={detail.data.species} />
            )}
          </Panel>
        </div>
      ) : null}

      <div className="mt-4">
        <Panel
          id="catalogue-import"
          title="Import curated catalogue"
          description="Administrators and managers only; the server enforces the role."
          help="CSV or JSON with a mandatory dry-run report."
        >
          <ImportPanel
            key={region.code}
            canImport={importAllowed}
            regionName={region.name}
          />
        </Panel>
      </div>
    </>
  );
}
