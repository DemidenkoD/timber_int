/**
 * Fetch and state for `/global/regions` (T1-48, specs/08 §4.2, D-60).
 *
 * Unlike `/global/overview`, Global Regions does not render portfolio KPIs or
 * cross-period coverage series, so it fetches `GET /overview/regions` directly
 * (in parallel with the `/regions` directory) without waiting on
 * `GET /overview/overview`. Server-authoritative scope, withheld-row filtering,
 * and missing-region tracking remain identical to `useRegionActivity`.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { modeFromSearch } from '@/components/layout/globalNav';
import {
  fetchGlobalRegionsOverview,
  type Mode,
  type OrderPeriod,
  type OverviewRegionRow,
  type OverviewRegionsResponse,
  type ReportingScope,
} from '@/lib/apiGlobal';
import {
  useRegionDirectory,
  type RegionDirectory,
} from '@/pages/global/useRegionDirectory';
import {
  isAbort,
  partialScopeLabel,
  patchSearchParams,
  toFailure,
  type Loadable,
} from '@/pages/global/reporting';
import {
  DEFAULT_PERIOD,
  DEFAULT_REGION_SORT,
  nextRegionSort,
  periodFromSearch,
  scopeRegionLabels,
  sortRegionRows,
  type RegionSort,
  type RegionSortKey,
  type ScopeRegionLabel,
} from '@/pages/global/overview/model';

export interface GlobalRegionsCoverage {
  partial: boolean;
  empty: boolean;
  /** Derived from the server `coverage_note` rather than a hard-coded count. */
  partialLabel: string;
}

export interface GlobalRegionsReport {
  mode: Mode;
  period: OrderPeriod;
  changePeriod: (period: OrderPeriod) => void;

  data: Loadable<OverviewRegionsResponse>;
  /** Alias for `RegionActivitySectionReport` compatibility. */
  rows: Loadable<OverviewRegionsResponse>;
  directory: RegionDirectory;

  scope: ReportingScope | null;
  periodStart: string | undefined;
  periodEnd: string | undefined;
  generatedAt: string | undefined;
  coverage: GlobalRegionsCoverage | null;
  labels: ScopeRegionLabel[];

  sort: RegionSort;
  onSort: (key: RegionSortKey) => void;

  visibleRows: OverviewRegionRow[];
  sortedRows: OverviewRegionRow[];
  missingRegionIds: string[];
  outOfScopeRowCount: number;

  reload: () => void;
  reloadRows: () => void;
}

/** Direct-read state hook for `/global/regions` without `/overview/overview`. */
export function useGlobalRegions(): GlobalRegionsReport {
  const [searchParams, setSearchParams] = useSearchParams();
  const mode: Mode = modeFromSearch(searchParams.toString());
  const period = periodFromSearch(searchParams.toString());

  const directory = useRegionDirectory(mode);

  const [reloadKey, setReloadKey] = useState(0);
  const [data, setData] = useState<Loadable<OverviewRegionsResponse>>({
    kind: 'loading',
  });
  const [sort, setSort] = useState<RegionSort>(DEFAULT_REGION_SORT);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    setData({ kind: 'loading' });

    fetchGlobalRegionsOverview({ mode, period }, controller.signal)
      .then((response) => {
        if (!cancelled) setData({ kind: 'loaded', data: response });
      })
      .catch((error: unknown) => {
        if (cancelled || isAbort(error)) return;
        setData({ kind: 'error', failure: toFailure(error) });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [mode, period, reloadKey]);

  const regionsData = data.kind === 'loaded' ? data.data : null;
  const scope = regionsData?.scope ?? null;
  const periodStart = regionsData?.period_start;
  const periodEnd = regionsData?.period_end;
  const generatedAt = regionsData?.generated_at;

  const coverage: GlobalRegionsCoverage | null = scope
    ? {
        partial: !scope.scope_complete,
        empty: scope.regions_included.length === 0,
        partialLabel: partialScopeLabel(scope),
      }
    : null;

  const labels = scope
    ? scopeRegionLabels(
        scope.regions_included,
        directory.records,
        directory.permittedCodes,
      )
    : [];

  const changePeriod = useCallback(
    (next: OrderPeriod) => {
      patchSearchParams(searchParams, setSearchParams, {
        period: next === DEFAULT_PERIOD ? undefined : next,
      });
    },
    [searchParams, setSearchParams],
  );

  const onSort = useCallback((key: RegionSortKey) => {
    setSort((current) => nextRegionSort(current, key));
  }, []);

  const reloadDirectory = directory.reload;
  const reload = useCallback(() => {
    setReloadKey((value) => value + 1);
    reloadDirectory();
  }, [reloadDirectory]);

  const includedIds = useMemo(
    () => new Set(scope?.regions_included ?? []),
    [scope],
  );
  const visibleRows = useMemo(
    () =>
      data.kind === 'loaded'
        ? data.data.items.filter((row) => includedIds.has(row.region_id))
        : [],
    [data, includedIds],
  );
  const sortedRows = useMemo(
    () => sortRegionRows(visibleRows, sort),
    [visibleRows, sort],
  );
  const missingRegionIds =
    scope && data.kind === 'loaded'
      ? scope.regions_included.filter(
          (id) => !data.data.items.some((row) => row.region_id === id),
        )
      : [];
  const outOfScopeRowCount =
    data.kind === 'loaded' ? data.data.items.length - visibleRows.length : 0;

  return {
    mode,
    period,
    changePeriod,
    data,
    rows: data,
    directory,
    scope,
    periodStart,
    periodEnd,
    generatedAt,
    coverage,
    labels,
    sort,
    onSort,
    visibleRows,
    sortedRows,
    missingRegionIds,
    outOfScopeRowCount,
    reload,
    reloadRows: reload,
  };
}
