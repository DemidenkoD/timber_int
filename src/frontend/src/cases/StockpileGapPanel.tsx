import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import type { CaseDetailResponse, Mode } from '@/lib/api';
import { fetchStockpiles, type StockpileListResponse, type StockpileRow } from '@/lib/apiStockpile';
import { ErrorState } from '@/components/states';
import { formatM3, formatToAcquire } from '@/pages/stockpile/model';

type Load =
  | { kind: 'loading' }
  | { kind: 'loaded'; data: StockpileListResponse }
  | { kind: 'error'; message: string; requestId?: string };

interface StockpileGapPanelProps {
  detail: CaseDetailResponse;
  mode: Mode;
}

/**
 * The case's stockpile-gap context (specs/08 §4.5, D-89).
 *
 * The stockpile is global: there is no per-region or per-case quantity. This
 * panel therefore shows each species line's GLOBAL `to_acquire_m3` (a negative
 * value is a surplus), and it never invents a row: a species with no stockpile
 * row renders UNKNOWN / NO_STOCKPILE_ROW. The case is a view, not a
 * reservation; `potential_m3` is not subtracted from the gap.
 */
export function StockpileGapPanel({ detail, mode }: StockpileGapPanelProps) {
  const [load, setLoad] = useState<Load>({ kind: 'loading' });
  const [reloadKey, setReloadKey] = useState(0);

  const speciesIds = useMemo(
    () => detail.species_lines.map((line) => line.species.id),
    [detail.species_lines],
  );
  const speciesKey = speciesIds.join('|');

  useEffect(() => {
    if (speciesIds.length === 0) {
      setLoad({ kind: 'loaded', data: emptyStockpileResponse(mode) });
      return undefined;
    }
    let cancelled = false;
    const controller = new AbortController();
    setLoad({ kind: 'loading' });
    fetchStockpiles(mode, { signal: controller.signal })
      .then((data) => {
        if (!cancelled) setLoad({ kind: 'loaded', data });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        setLoad({
          kind: 'error',
          message:
            error instanceof Error
              ? error.message
              : 'The global stockpile could not be loaded.',
          requestId:
            error !== null &&
            typeof error === 'object' &&
            'requestId' in error &&
            typeof (error as { requestId?: unknown }).requestId === 'string'
              ? (error as { requestId: string }).requestId
              : undefined,
        });
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [mode, speciesKey, reloadKey, speciesIds]);

  if (detail.species_lines.length === 0) {
    return (
      <div className="space-y-2 text-xs leading-relaxed text-slate-700">
        <p>
          This case has no species line, so no stockpile gap can be attributed.
          The macro stockpile is global by design; no stock quantity is
          attributed to this region or this case (D-89).
        </p>
        <StockpileLink mode={mode} />
      </div>
    );
  }

  if (load.kind === 'loading') {
    return (
      <p role="status" className="text-xs text-slate-600">
        Loading the global stockpile context…
      </p>
    );
  }

  if (load.kind === 'error') {
    return (
      <div className="space-y-2">
        <ErrorState
          title="Stockpile gap UNKNOWN"
          message={`${load.message} No quantity is inferred for this case; the gap context is explicitly UNKNOWN.`}
          requestId={load.requestId}
          onRetry={() => setReloadKey((value) => value + 1)}
        />
        <StockpileLink mode={mode} />
      </div>
    );
  }

  const bySpecies = new Map(
    load.data.items.map((row) => [row.species.id, row]),
  );

  return (
    <div className="space-y-3 text-xs leading-relaxed text-slate-700">
      <p>
        Each figure below is the <span className="font-semibold">global</span>{' '}
        stockpile row for the species, not an allocation to this case or region.
        A negative to acquire is shown as <span className="font-semibold">Surplus</span>{' '}
        and is never clamped. Potential is deliberately not subtracted from the
        gap. A species with no row is UNKNOWN, never zero.
      </p>

      <div
        className="table-scroll"
        role="region"
        aria-label="Case stockpile gap table"
        tabIndex={0}
      >
        <table
          className="w-full min-w-[720px] border-collapse text-left text-xs"
          aria-label="Global stockpile gap for this case"
        >
          <caption className="sr-only">
            Global stockpile rows for this case's species lines. No figure is
            attributed to the case region.
          </caption>
          <thead>
            <tr className="border-b border-slate-200 text-[10px] uppercase tracking-wide text-slate-500">
              <th scope="col" className="px-2 py-1.5 font-semibold">Species</th>
              <th scope="col" className="px-2 py-1.5 text-right font-semibold">Desired</th>
              <th scope="col" className="px-2 py-1.5 text-right font-semibold">In stock</th>
              <th scope="col" className="px-2 py-1.5 text-right font-semibold">On the road</th>
              <th scope="col" className="px-2 py-1.5 text-right font-semibold">Potential</th>
              <th scope="col" className="px-2 py-1.5 text-right font-semibold">To acquire</th>
            </tr>
          </thead>
          <tbody>
            {detail.species_lines.map((line) => {
              const row: StockpileRow | undefined = bySpecies.get(line.species.id);
              return (
                <tr
                  key={line.id}
                  className="border-b border-slate-100 align-top last:border-0"
                  data-testid={`stockpile-gap-${line.species.id}`}
                >
                  <th scope="row" className="px-2 py-1.5 text-left font-medium italic text-slate-900">
                    {line.species.scientific_name}
                  </th>
                  {row ? (
                    <>
                      <td className="px-2 py-1.5 text-right font-mono">{formatM3(row.desired_m3)}</td>
                      <td className="px-2 py-1.5 text-right font-mono">{formatM3(row.in_stock_m3)}</td>
                      <td className="px-2 py-1.5 text-right font-mono">{formatM3(row.on_the_road_m3)}</td>
                      <td className="px-2 py-1.5 text-right font-mono">{formatM3(row.potential_m3)}</td>
                      <td className="px-2 py-1.5 text-right font-mono font-semibold">
                        {formatToAcquire(row.to_acquire_m3)}
                      </td>
                    </>
                  ) : (
                    <td colSpan={5} className="px-2 py-1.5 text-right">
                      <span
                        className="rounded border border-dashed border-slate-400 px-1.5 py-0.5 font-semibold text-slate-600"
                        title="No stockpile row exists for this species (NO_STOCKPILE_ROW); the gap is UNKNOWN, not zero."
                      >
                        UNKNOWN · NO_STOCKPILE_ROW
                      </span>
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <p className="text-[11px] text-slate-500">
        Generated {load.data.generated_at} · {load.data.mode} namespace ·{' '}
        {load.data.count} global row(s). The region stockpile surface shows
        desired targets only, never a regional gap.
      </p>
      <StockpileLink mode={mode} />
    </div>
  );
}

function StockpileLink({ mode }: { mode: Mode }) {
  return (
    <Link
      to={`/global/stockpile${mode === 'REPLAY' ? '?mode=REPLAY' : ''}`}
      className="inline-flex text-[11px] font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1"
    >
      Open the global stockpile
    </Link>
  );
}

function emptyStockpileResponse(mode: Mode): StockpileListResponse {
  return {
    generated_at: new Date().toISOString(),
    mode,
    count: 0,
    totals: {
      species_count: 0,
      species_with_gap: 0,
      desired_m3: 0,
      in_stock_m3: 0,
      on_the_road_m3: 0,
      potential_m3: 0,
      to_acquire_m3: 0,
      unattributed_closed_cases: 0,
      unattributed_acquired_m3: 0,
    },
    items: [],
  };
}
