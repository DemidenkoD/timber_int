import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { PageHeader } from '@/components/ui/PageHeader';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PartialState,
} from '@/components/states';
import type { DataStatus } from '@/components/states/data-status';
import { formatDateTime } from '@/lib/format';
import { getRegions, type Mode, type RegionRecord } from '@/lib/api';
import type { RegionStockpileListResponse } from '@/lib/apiStockpile';
import { fetchRegionStockpiles } from '@/lib/apiStockpile';
import { modeFromSearch } from '@/components/layout/globalNav';
import { useActiveRegion } from '@/state/region';
import { SectionChangeLog } from '@/changes/SectionChangeLog';
import { ModeSelect } from '@/pages/stockpile/ModeSelect';
import {
  formatM3,
  isAbort,
  toStockFailure,
  type StockFailure,
} from '@/pages/stockpile/model';

type DirectoryState =
  | { kind: 'loading'; mode: Mode }
  | { kind: 'loaded'; mode: Mode; data: RegionRecord[] }
  | { kind: 'error'; mode: Mode; failure: StockFailure };

type StockState =
  | { kind: 'idle' }
  | { kind: 'loading'; key: string }
  | { kind: 'loaded'; key: string; data: RegionStockpileListResponse }
  | { kind: 'error'; key: string; failure: StockFailure };

function pageStatus(
  directory: DirectoryState,
  stock: StockState,
  mode: Mode,
  stockKey: string | null,
): DataStatus {
  if (directory.kind === 'loading' || directory.mode !== mode) return 'LOADING';
  if (directory.kind === 'error') return 'ERROR';
  if (stock.kind === 'idle') return 'LOADING';
  if (stock.kind === 'loading' || stock.key !== stockKey) return 'LOADING';
  if (stock.kind === 'error') return 'ERROR';
  if (stock.data.items.length === 0) return 'UNKNOWN';
  return 'FRESH';
}

function stockErrorTitle(failure: StockFailure): string {
  if (failure.status === 403) return 'Region stockpile is not available';
  if (failure.status === 404) return 'Region stockpile was not found';
  return 'Region stock targets could not be loaded';
}

/**
 * Region stockpile projection (specs/08 §4.8, P1-09, D-89).
 *
 * The full global species list projected to species identity and `desired_m3`
 * only. It is read-only for every role, including ADMIN and MANAGER; the region
 * segment is an access check, not a stock dimension. The backend region UUID is
 * resolved from the existing region directory by code, and both the directory
 * and the projection refetch when the active region or the mode changes.
 */
export function RegionStockpilePage() {
  const { region } = useActiveRegion();
  const [searchParams, setSearchParams] = useSearchParams();
  const mode = modeFromSearch(searchParams.toString());

  const [directory, setDirectory] = useState<DirectoryState>({ kind: 'loading', mode });
  const [directoryReloadKey, setDirectoryReloadKey] = useState(0);
  const [stock, setStock] = useState<StockState>({ kind: 'idle' });
  const [stockReloadKey, setStockReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    setDirectory({ kind: 'loading', mode });

    getRegions(mode)
      .then((data) => {
        if (!cancelled) setDirectory({ kind: 'loaded', mode, data });
      })
      .catch((error: unknown) => {
        if (cancelled || isAbort(error)) return;
        setDirectory({ kind: 'error', mode, failure: toStockFailure(error) });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [mode, directoryReloadKey]);

  const record =
    directory.kind === 'loaded' && directory.mode === mode
      ? directory.data.find((item) => item.code === region.code)
      : undefined;
  const recordId = record?.id;
  const stockKey = recordId ? `${mode}:${recordId}` : null;

  useEffect(() => {
    if (directory.kind !== 'loaded' || directory.mode !== mode || !recordId) {
      setStock({ kind: 'idle' });
      return;
    }

    let cancelled = false;
    const controller = new AbortController();
    const key = `${mode}:${recordId}`;
    setStock({ kind: 'loading', key });

    fetchRegionStockpiles(recordId, mode, controller.signal)
      .then((data) => {
        if (!cancelled) setStock({ kind: 'loaded', key, data });
      })
      .catch((error: unknown) => {
        if (cancelled || isAbort(error)) return;
        setStock({ kind: 'error', key, failure: toStockFailure(error) });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [directory.kind, directory.mode, mode, recordId, stockReloadKey]);

  const changeMode = (next: Mode) => {
    const nextParams = new URLSearchParams(searchParams);
    if (next === 'REPLAY') nextParams.set('mode', 'REPLAY');
    else nextParams.delete('mode');
    setSearchParams(nextParams);
  };

  const globalHref = `/global/stockpile${mode === 'REPLAY' ? '?mode=REPLAY' : ''}`;
  const data =
    stock.kind === 'loaded' && stock.key === stockKey ? stock.data : null;
  const stockPending =
    stock.kind === 'idle' ||
    stock.kind === 'loading' ||
    stock.key !== stockKey;
  const directoryPending =
    directory.kind === 'loading' || directory.mode !== mode;

  return (
    <div data-testid="region-stockpile-page">
      <PageHeader
        eyebrow="Region workspace · read-only"
        title="Stockpile"
        region={region}
        description={`The stockpile plan is global. This page shows the full global species list projected to species identity and desired target only; no stock quantity is attributed to ${region.name}.`}
        help={
          <>
            Desired is the only field on this page and it is not editable here,
            even for ADMIN or MANAGER. The global stockpile page owns desired
            edits and movements; the region segment is an access check only.
          </>
        }
        status={pageStatus(directory, stock, mode, stockKey)}
        mode={data?.mode ?? mode}
        actions={<ModeSelect mode={mode} onChange={changeMode} />}
      />

      <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <Badge tone="info">Global plan · regional projection</Badge>
        <Link
          to={globalHref}
          className="text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
        >
          Open the global stockpile (editable target)
        </Link>
      </div>

      <p className="mb-3 rounded-md border border-dashed border-slate-300 bg-slate-50/70 px-3 py-2.5 text-xs leading-relaxed text-slate-700">
        This page is read-only for every role, including ADMIN and MANAGER. No
        in-stock, on-the-road, potential or to-acquire figure is shown, because
        the stockpile has no region dimension and regional and global figures
        are never summed. To change a desired target, use the{' '}
        <Link
          to={globalHref}
          className="font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
        >
          global stockpile page
        </Link>
        .
      </p>

      {directoryPending ? (
        <LoadingState label="region directory" />
      ) : directory.kind === 'error' ? (
        <ErrorState
          title="Region directory could not be loaded"
          message={directory.failure.message}
          requestId={directory.failure.requestId}
          onRetry={() => setDirectoryReloadKey((value) => value + 1)}
        />
      ) : !record ? (
        <EmptyState
          title="Region is not available in this namespace"
          description={`The region directory did not return ${region.code} for the ${mode} namespace. No stock target is displayed; this is not an all-clear.`}
        />
      ) : stockPending ? (
        <LoadingState label="region stock targets" />
      ) : stock.kind === 'error' ? (
        <ErrorState
          title={stockErrorTitle(stock.failure)}
          message={stock.failure.message}
          requestId={stock.failure.requestId}
          onRetry={() => setStockReloadKey((value) => value + 1)}
        />
      ) : stock.kind === 'loaded' && data ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-slate-600">
            <span>
              Projection generated {formatDateTime(data.generated_at)} ·{' '}
              {data.mode} namespace
            </span>
            <Badge tone="neutral">
              {data.region.code} · {data.count} species
            </Badge>
            <span>Read-only projection; not a regional stock quantity.</span>
          </div>

          {data.count !== data.items.length ? (
            <PartialState
              title="Stock targets are partial"
              description={`The response envelope reports ${data.count} rows but carries ${data.items.length}. Missing rows are not zero.`}
            />
          ) : null}

          {data.items.length === 0 ? (
            <EmptyState
              title="No stock targets in this namespace"
              description={`The server returned zero species rows for ${region.code} in the ${mode} namespace. This is an empty projection, not an all-clear.`}
            />
          ) : (
            <div
              className="table-scroll rounded-lg border border-slate-200/90 bg-white shadow-panel focus-visible:outline-none"
              tabIndex={0}
              role="region"
              aria-label="Region stock targets table, scrollable"
            >
              <table
                aria-label={`${region.name} stock targets`}
                className="w-full border-collapse text-sm"
              >
                <caption className="sr-only">
                  The full global species list projected for a region reader:
                  species identity and desired volume only. No in-stock,
                  on-the-road, potential or to-acquire figure is published here,
                  because the stockpile is global. Read-only for every role.
                </caption>
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-xs text-slate-700">
                    <th scope="col" className="px-3 py-2 text-left font-semibold">
                      Species
                    </th>
                    <th scope="col" className="px-3 py-2 text-right font-semibold">
                      Desired
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((row) => (
                    <tr
                      key={row.species.id}
                      data-testid={`region-stockpile-row-${row.species.id}`}
                      className="border-b border-slate-100 last:border-b-0"
                    >
                      <th scope="row" className="max-w-[28rem] px-3 py-2.5 text-left">
                        <span className="block font-medium italic text-slate-900">
                          {row.species.scientific_name}
                        </span>
                        <span className="mt-0.5 block text-[11px] text-slate-500">
                          {row.species.common_name ?? 'No common name'} ·{' '}
                          {row.species.code}
                        </span>
                      </th>
                      <td className="px-3 py-2.5 text-right font-mono text-slate-900">
                        {formatM3(row.desired_m3)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <p className="text-[11px] leading-relaxed text-slate-500">
            The list is identical for every permitted region and is never
            filtered to the species present in {region.name}. It is the current
            global need, not a regional allocation.
          </p>
        </div>
      ) : null}

      <SectionChangeLog section="stockpile" mode={mode} />
    </div>
  );
}
