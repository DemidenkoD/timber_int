/**
 * Fetch and state for the region activity report (T1-37/T1-48, specs/08 §4.2).
 *
 * Both the Global Overview and the Global Regions destination render the same
 * server rows: `GET /overview/overview` supplies the envelope `scope`, KPIs and
 * the global stock block, and `GET /overview/regions` supplies the
 * point-in-time per-region rows. Extracting the reads here keeps one definition
 * of the honesty rules — an empty scope fetches no rows, a row outside the
 * envelope scope is withheld and counted, and a missing included region is
 * named — instead of two screens drifting apart.
 *
 * Nothing in this module writes: every request is a `GET` and no figure is
 * re-derived from the browser clock. No stock quantity is attributed to a
 * region; the region row carries only a count of species with a global gap.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { modeFromSearch } from '@/components/layout/globalNav';
import { SEEDED_REGIONS } from '@/lib/regions';
import {
  fetchGlobalOverview,
  fetchGlobalRegionsOverview,
  type Mode,
  type OverviewRegionRow,
  type OverviewRegionsResponse,
  type OverviewResponse,
  type ReportingScope,
} from '@/lib/apiGlobal';
import {
  useRegionDirectory,
  type RegionDirectory,
} from '@/pages/global/useRegionDirectory';
import {
  isAbort,
  toFailure,
  type Loadable,
} from '@/pages/global/reporting';
import {
  DEFAULT_REGION_SORT,
  nextRegionSort,
  scopeCoverage,
  scopeRegionLabels,
  sortRegionRows,
  type RegionSort,
  type RegionSortKey,
  type ScopeCoverage,
  type ScopeRegionLabel,
} from '@/pages/global/overview/model';

export interface RegionActivityReport {
  /** Data mode from the URL; every read and drill-through link carries it. */
  mode: Mode;

  overview: Loadable<OverviewResponse>;
  overviewData: OverviewResponse | null;
  directory: RegionDirectory;
  rows: Loadable<OverviewRegionsResponse>;

  scope: ReportingScope | null;
  coverage: ScopeCoverage | null;
  labels: ScopeRegionLabel[];

  sort: RegionSort;
  onSort: (key: RegionSortKey) => void;

  /** Rows inside the envelope scope, in server order. */
  visibleRows: OverviewRegionRow[];
  sortedRows: OverviewRegionRow[];
  /** Included region ids the server returned no row for. */
  missingRegionIds: string[];
  /** Rows the server returned that the envelope scope excludes. */
  outOfScopeRowCount: number;

  reloadOverview: () => void;
  reloadRows: () => void;
}

export function useRegionActivity(): RegionActivityReport {
  const [searchParams] = useSearchParams();
  const mode: Mode = modeFromSearch(searchParams.toString());

  const directory = useRegionDirectory(mode);

  const [overviewReload, setOverviewReload] = useState(0);
  const [rowsReload, setRowsReload] = useState(0);
  const [overview, setOverview] = useState<Loadable<OverviewResponse>>({
    kind: 'loading',
  });
  const [rows, setRows] = useState<Loadable<OverviewRegionsResponse>>({
    kind: 'loading',
  });
  const [sort, setSort] = useState<RegionSort>(DEFAULT_REGION_SORT);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    setOverview({ kind: 'loading' });

    fetchGlobalOverview(mode, controller.signal)
      .then((data) => {
        if (!cancelled) setOverview({ kind: 'loaded', data });
      })
      .catch((error: unknown) => {
        if (cancelled || isAbort(error)) return;
        setOverview({ kind: 'error', failure: toFailure(error) });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [mode, overviewReload]);

  const overviewData = overview.kind === 'loaded' ? overview.data : null;

  useEffect(() => {
    if (!overviewData) return;
    if (overviewData.scope.regions_included.length === 0) {
      // An empty scope is an explicit empty state, never a fetch that could look
      // like an all-clear or a portfolio total.
      setRows({ kind: 'idle' });
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setRows({ kind: 'loading' });

    fetchGlobalRegionsOverview({ mode }, controller.signal)
      .then((data) => {
        if (!cancelled) setRows({ kind: 'loaded', data });
      })
      .catch((error: unknown) => {
        if (cancelled || isAbort(error)) return;
        setRows({ kind: 'error', failure: toFailure(error) });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [overviewData, mode, rowsReload]);

  const scope = overviewData?.scope ?? null;
  const coverage = scope ? scopeCoverage(scope, SEEDED_REGIONS.length) : null;
  const labels = scope
    ? scopeRegionLabels(scope.regions_included, directory.records, directory.permittedCodes)
    : [];

  const onSort = useCallback((key: RegionSortKey) => {
    setSort((current) => nextRegionSort(current, key));
  }, []);

  const reloadDirectory = directory.reload;
  const reloadOverview = useCallback(() => {
    setOverviewReload((value) => value + 1);
    // The region directory feeds every code and name on the report, so a retry
    // of the report also retries a directory read that failed silently.
    reloadDirectory();
  }, [reloadDirectory]);

  const reloadRows = useCallback(() => setRowsReload((value) => value + 1), []);

  const includedIds = useMemo(
    () => new Set(scope?.regions_included ?? []),
    [scope],
  );
  const visibleRows = useMemo(
    () =>
      rows.kind === 'loaded'
        ? rows.data.items.filter((row) => includedIds.has(row.region_id))
        : [],
    [rows, includedIds],
  );
  const sortedRows = useMemo(
    () => sortRegionRows(visibleRows, sort),
    [visibleRows, sort],
  );
  const missingRegionIds =
    scope && rows.kind === 'loaded'
      ? scope.regions_included.filter(
          (id) => !rows.data.items.some((row) => row.region_id === id),
        )
      : [];
  const outOfScopeRowCount =
    rows.kind === 'loaded' ? rows.data.items.length - visibleRows.length : 0;

  return {
    mode,
    overview,
    overviewData,
    directory,
    rows,
    scope,
    coverage,
    labels,
    sort,
    onSort,
    visibleRows,
    sortedRows,
    missingRegionIds,
    outOfScopeRowCount,
    reloadOverview,
    reloadRows,
  };
}
