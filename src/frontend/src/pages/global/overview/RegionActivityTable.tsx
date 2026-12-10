import { useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { formatDateTime } from '@/lib/format';
import type { Mode, OrderPeriod, OverviewRegionRow } from '@/lib/apiGlobal';
import { cn } from '@/lib/cn';
import { withQuery } from '@/components/layout/globalNav';
import {
  formatVolume,
  periodLabel,
  successRateDisplay,
  UNKNOWN_DASH,
  type RegionSort,
  type RegionSortKey,
} from '@/pages/global/overview/model';

interface RegionActivityTableProps {
  rows: OverviewRegionRow[];
  sort: RegionSort;
  onSort: (key: RegionSortKey) => void;
  mode: Mode;
  /**
   * @deprecated v0.2 period selector. Kept optional only for the separate
   * Global → Regions screen; the v0.3 overview is point-in-time and omits them.
   */
  period?: OrderPeriod;
  /** @deprecated See `period`. */
  periodStart?: string;
}

function regionHref(
  code: string,
  suffix: string,
  mode: Mode,
  params: Record<string, string | undefined> = {},
): string {
  return withQuery(`/r/${code}${suffix}`, {
    ...(mode === 'REPLAY' ? { mode: 'REPLAY' } : {}),
    ...params,
  });
}

function CountLink({
  to,
  label,
  className,
  children,
}: {
  to: string;
  label: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <Link
      to={to}
      aria-label={label}
      className={cn(
        'font-mono text-sm font-medium text-brand-800 underline decoration-brand-300 underline-offset-2 hover:text-brand-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1',
        className,
      )}
    >
      {children}
    </Link>
  );
}

const MUTED_ZERO_CLASS =
  'text-slate-400 no-underline hover:text-slate-700 hover:underline';

const SORT_LABEL: Record<RegionSortKey, string> = {
  region: 'Region',
  open_cases: 'Open cases',
  closed_cases: 'Closed cases',
  successful_cases: 'Successful cases',
  failed_cases: 'Failed cases',
  success_rate: 'Success rate',
  stockpile_species_with_gap: 'Species with stock gap (global)',
  target: 'Target m³',
  received: 'Received m³',
  potential: 'Potential m³',
  open_orders: 'Active orders',
  impactful_alerts: 'Impactful alerts',
  advisory_alerts: 'Advisory alerts',
  last_activity_at: 'Last activity',
};

function ariaSortValue(
  sort: RegionSort,
  sortKey: RegionSortKey,
): 'ascending' | 'descending' | undefined {
  if (sort.key !== sortKey) return undefined;
  return sort.direction === 'asc' ? 'ascending' : 'descending';
}

function SortButton({
  sortKey,
  sort,
  onSort,
}: {
  sortKey: RegionSortKey;
  sort: RegionSort;
  onSort: (key: RegionSortKey) => void;
}) {
  const active = sort.key === sortKey;
  return (
    <button
      type="button"
      onClick={() => onSort(sortKey)}
      aria-label={`Sort by ${SORT_LABEL[sortKey].toLowerCase()}`}
      aria-description="Sortable"
      className="inline-flex min-h-6 items-center gap-1 rounded text-xs text-slate-700 hover:text-slate-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1"
    >
      {SORT_LABEL[sortKey]}
      <span
        aria-hidden="true"
        className={cn('text-[10px]', active ? 'text-brand-700' : 'text-slate-400')}
      >
        {active ? (sort.direction === 'asc' ? '▲' : '▼') : '↕'}
      </span>
    </button>
  );
}

function SortHeader({
  sortKey,
  sort,
  onSort,
  className,
}: {
  sortKey: RegionSortKey;
  sort: RegionSort;
  onSort: (key: RegionSortKey) => void;
  className?: string;
}) {
  return (
    <th
      scope="col"
      aria-sort={ariaSortValue(sort, sortKey)}
      className={cn(
        'whitespace-nowrap border-b border-slate-200 px-2.5 py-2 text-left font-semibold',
        className,
      )}
    >
      <SortButton sortKey={sortKey} sort={sort} onSort={onSort} />
    </th>
  );
}

function volumeText(
  row: OverviewRegionRow,
  field: 'target_volume_m3' | 'received_volume_m3' | 'potential_volume_m3',
): string {
  if (!row.orders || row.orders.progress_state === 'UNKNOWN') return UNKNOWN_DASH;
  return formatVolume(row.orders[field]);
}

/**
 * Sortable region activity table (specs/08 §4.2, v0.3).
 *
 * A region row and each count deep-link into the region surface that owns the
 * record — the global tab never mutates anything. The v0.3 columns carry no
 * regional stock quantity: `stockpile_species_with_gap` is a count of species
 * with a GLOBAL gap, and the drill link opens the region stockpile page.
 *
 * A legacy row that still carries the retired `orders` block (only the
 * separate Global → Regions screen's compatibility fixtures do) renders its old
 * ledger columns; that branch never appears for a v0.3 API response.
 */
export function RegionActivityTable({
  rows,
  sort,
  onSort,
  mode,
  period,
}: RegionActivityTableProps) {
  const [hasSorted, setHasSorted] = useState(false);
  const legacyOrders = rows.some((row) => row.orders !== undefined);

  const handleSort = (key: RegionSortKey) => {
    setHasSorted(true);
    onSort(key);
  };

  return (
    <>
      <div
        className="table-scroll focus-visible:outline-none"
        tabIndex={0}
        role="region"
        aria-label="Region activity table, scrollable"
      >
        <table aria-label="Region activity" className="w-full border-collapse text-sm">
          <caption className="sr-only">
            Region activity {period ? `for ${periodLabel(period)}` : 'at the current reference instant'}.
            Case counts are current; no stock quantity is attributed to a region.
            The stock-gap column is a count of species whose global to-acquire is
            positive, never a regional figure.
          </caption>
          <thead>
            <tr className="bg-slate-50 text-xs text-slate-700">
              <th
                scope="col"
                rowSpan={2}
                aria-sort={ariaSortValue(sort, 'region')}
                className="sticky left-0 z-30 whitespace-nowrap border-b border-r border-slate-200 bg-slate-50 px-2.5 py-2 text-left align-bottom font-semibold"
              >
                <SortButton sortKey="region" sort={sort} onSort={handleSort} />
              </th>
              <th
                scope="colgroup"
                colSpan={5}
                className="border-b border-l border-slate-200 bg-slate-50 px-2.5 py-1.5 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-600"
              >
                Cases
              </th>
              {legacyOrders ? (
                <th
                  scope="colgroup"
                  colSpan={4}
                  className="border-b border-l border-slate-200 bg-slate-50 px-2.5 py-1.5 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-600"
                >
                  Regional orders
                </th>
              ) : (
                <th
                  scope="colgroup"
                  colSpan={1}
                  className="border-b border-l border-slate-200 bg-slate-50 px-2.5 py-1.5 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-600"
                >
                  Stockpile
                </th>
              )}
              <th
                scope="colgroup"
                colSpan={3}
                className="border-b border-l border-slate-200 bg-slate-50 px-2.5 py-1.5 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-600"
              >
                Alerts &amp; activity
              </th>
            </tr>
            <tr className="bg-slate-50 text-xs text-slate-700">
              <SortHeader
                sortKey="open_cases"
                sort={sort}
                onSort={handleSort}
                className="border-l border-slate-200"
              />
              <SortHeader sortKey="closed_cases" sort={sort} onSort={handleSort} />
              <SortHeader sortKey="successful_cases" sort={sort} onSort={handleSort} />
              <SortHeader sortKey="failed_cases" sort={sort} onSort={handleSort} />
              <SortHeader sortKey="success_rate" sort={sort} onSort={handleSort} />
              {legacyOrders ? (
                <>
                  <SortHeader
                    sortKey="target"
                    sort={sort}
                    onSort={handleSort}
                    className="border-l border-slate-200"
                  />
                  <SortHeader sortKey="received" sort={sort} onSort={handleSort} />
                  <SortHeader sortKey="potential" sort={sort} onSort={handleSort} />
                  <SortHeader sortKey="open_orders" sort={sort} onSort={handleSort} />
                </>
              ) : (
                <SortHeader
                  sortKey="stockpile_species_with_gap"
                  sort={sort}
                  onSort={handleSort}
                  className="border-l border-slate-200"
                />
              )}
              <SortHeader
                sortKey="impactful_alerts"
                sort={sort}
                onSort={handleSort}
                className="border-l border-slate-200"
              />
              <SortHeader sortKey="advisory_alerts" sort={sort} onSort={handleSort} />
              <SortHeader sortKey="last_activity_at" sort={sort} onSort={handleSort} />
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const rate = successRateDisplay(row);
              const isOverTarget =
                row.orders !== undefined &&
                row.orders.progress_state !== 'UNKNOWN' &&
                row.orders.remaining_volume_m3 !== null &&
                row.orders.remaining_volume_m3 < 0;

              return (
                <tr
                  key={row.region_id}
                  data-testid={`region-row-${row.region_code}`}
                  className="group border-b border-slate-100 align-middle hover:bg-slate-50/70"
                >
                  <th
                    scope="row"
                    className="sticky-col sticky left-0 z-10 whitespace-nowrap border-r border-slate-200 bg-white px-2.5 py-2 text-left font-medium group-hover:bg-slate-50/90"
                  >
                    <Link
                      to={regionHref(row.region_code, '/workspace', mode)}
                      aria-label={`Open ${row.region_name} workspace`}
                      className="font-semibold text-slate-900 underline decoration-slate-300 underline-offset-2 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1"
                    >
                      {row.region_name}
                    </Link>
                    <span className="ml-1.5 font-mono text-[10px] uppercase tracking-wider text-slate-500">
                      {row.region_code}
                    </span>
                  </th>
                  <td className="border-l border-slate-100 px-2.5 py-2 text-right">
                    <CountLink
                      to={regionHref(row.region_code, '/cases', mode, {
                        outcome_group: 'ongoing',
                      })}
                      label={`Open ongoing cases in ${row.region_name}`}
                      className={
                        row.open_cases === 0
                          ? MUTED_ZERO_CLASS
                          : 'font-semibold text-ink decoration-slate-300 hover:text-brand-700 hover:underline'
                      }
                    >
                      {row.open_cases}
                    </CountLink>
                  </td>
                  <td className="px-2.5 py-2 text-right">
                    <CountLink
                      to={regionHref(row.region_code, '/cases', mode, {
                        status: 'CLOSED',
                      })}
                      label={`Open closed cases in ${row.region_name}`}
                      className={row.closed_cases === 0 ? MUTED_ZERO_CLASS : undefined}
                    >
                      {row.closed_cases}
                    </CountLink>
                  </td>
                  <td className="px-2.5 py-2 text-right">
                    <CountLink
                      to={regionHref(row.region_code, '/cases', mode, {
                        outcome_group: 'success',
                      })}
                      label={`Open successful cases in ${row.region_name}`}
                      className={
                        row.successful_cases === 0 ? MUTED_ZERO_CLASS : undefined
                      }
                    >
                      {row.successful_cases}
                    </CountLink>
                  </td>
                  <td className="px-2.5 py-2 text-right">
                    <CountLink
                      to={regionHref(row.region_code, '/cases', mode, {
                        outcome_group: 'failed',
                      })}
                      label={`Open failed cases in ${row.region_name}`}
                      className={
                        row.failed_cases === 0
                          ? MUTED_ZERO_CLASS
                          : 'font-medium text-rose-700 decoration-rose-300 hover:text-rose-900'
                      }
                    >
                      {row.failed_cases}
                    </CountLink>
                  </td>
                  <td
                    className="px-2.5 py-2 text-right"
                    data-testid={`success-rate-${row.region_code}`}
                    title={
                      rate.known
                        ? 'Success rate = successful / (successful + failed)'
                        : 'No decided case in this region. Unknown is not 0% or 100%.'
                    }
                  >
                    {rate.known ? (
                      <span className="font-mono text-sm">
                        {rate.text}
                        <span className="ml-1 text-[10px] text-slate-500">
                          ({row.successful_cases}/{rate.denominator})
                        </span>
                      </span>
                    ) : (
                      <span className="rounded border border-dashed border-slate-400 px-1.5 py-0.5 text-[11px] font-semibold text-slate-600">
                        UNKNOWN
                      </span>
                    )}
                  </td>
                  {legacyOrders ? (
                    <>
                      <td className="border-l border-slate-100 px-2.5 py-2 text-right font-mono text-sm">
                        {volumeText(row, 'target_volume_m3')}
                      </td>
                      <td className="px-2.5 py-2 text-right font-mono text-sm">
                        {volumeText(row, 'received_volume_m3')}
                      </td>
                      <td className="whitespace-nowrap px-2.5 py-2 text-right font-mono text-sm">
                        <span>{volumeText(row, 'potential_volume_m3')}</span>
                        {isOverTarget && row.orders ? (
                          <span
                            className="ml-1.5 inline-flex items-center rounded border border-amber-300 bg-amber-50 px-1 py-0.5 font-sans text-[10px] font-semibold uppercase tracking-wide text-amber-800"
                            title={`Remaining: ${formatVolume(row.orders.remaining_volume_m3)} (over target)`}
                          >
                            OVER
                          </span>
                        ) : null}
                      </td>
                      <td className="px-2.5 py-2 text-right">
                        <CountLink
                          to={regionHref(row.region_code, '/stockpile', mode)}
                          label={`Open the stockpile for ${row.region_name}`}
                          className={
                            (row.open_orders ?? 0) === 0
                              ? MUTED_ZERO_CLASS
                              : undefined
                          }
                        >
                          {row.open_orders ?? 0}
                        </CountLink>
                      </td>
                    </>
                  ) : (
                    <td className="border-l border-slate-100 px-2.5 py-2 text-right">
                      <CountLink
                        to={regionHref(row.region_code, '/stockpile', mode)}
                        label={`Open the stockpile for ${row.region_name}`}
                        className={
                          row.stockpile_species_with_gap === 0
                            ? MUTED_ZERO_CLASS
                            : 'font-semibold'
                        }
                      >
                        {row.stockpile_species_with_gap}
                      </CountLink>
                      <span className="mt-0.5 block font-sans text-[10px] font-normal text-slate-500">
                        global gap · not a regional quantity
                      </span>
                    </td>
                  )}
                  <td className="border-l border-slate-100 px-2.5 py-2 text-right">
                    <CountLink
                      to={regionHref(row.region_code, '/alerts', mode, {
                        tier: 'IMPACTFUL',
                      })}
                      label={`Open impactful alerts in ${row.region_name}`}
                      className={
                        row.impactful_alerts === 0
                          ? MUTED_ZERO_CLASS
                          : 'inline-flex items-center rounded-full bg-rose-50 px-2 py-0.5 font-semibold text-rose-700 no-underline ring-1 ring-inset ring-rose-200 hover:bg-rose-100'
                      }
                    >
                      {row.impactful_alerts}
                    </CountLink>
                  </td>
                  <td className="px-2.5 py-2 text-right">
                    <CountLink
                      to={regionHref(row.region_code, '/alerts', mode, {
                        tier: 'ADVISORY',
                      })}
                      label={`Open advisory alerts in ${row.region_name}`}
                      className={
                        row.advisory_alerts === 0 ? MUTED_ZERO_CLASS : undefined
                      }
                    >
                      {row.advisory_alerts}
                    </CountLink>
                  </td>
                  <td
                    className="whitespace-nowrap px-2.5 py-2 text-right text-xs text-slate-600"
                    data-testid={`last-activity-${row.region_code}`}
                  >
                    {formatDateTime(row.last_activity_at)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div role="status" aria-live="polite" className="sr-only">
        {hasSorted
          ? `Sorted by ${SORT_LABEL[sort.key]}, ${sort.direction}, ${rows.length} rows`
          : ''}
      </div>
    </>
  );
}
