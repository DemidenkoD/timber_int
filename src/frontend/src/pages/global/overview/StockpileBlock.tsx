import { HelpTip } from '@/components/ui/HelpTip';
import type { StockTotals } from '@/lib/apiGlobal';
import { formatToAcquire, formatM3 } from '@/pages/stockpile/model';

interface StockpileBlockProps {
  stock: StockTotals;
  generatedAt: string;
}

/**
 * The global stockpile block on the Overview (specs/08 §4.2, D-89).
 *
 * Point-in-time, global and never period-filtered. The four derived figures are
 * separate series: `potential` is not added to `in stock`, and a negative
 * `to_acquire` is a surplus shown with its signed/absolute figure, never
 * clamped. No figure is attributed to a region.
 */
export function StockpileBlock({ stock, generatedAt }: StockpileBlockProps) {
  const missing = (value: number | null | undefined) =>
    value === null || value === undefined || !Number.isFinite(value);

  const unattributed =
    (stock.unattributed_closed_cases ?? 0) > 0 ||
    (stock.unattributed_acquired_m3 ?? 0) > 0;

  return (
    <section aria-labelledby="stockpile-block-heading" data-testid="stockpile-block">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <h2 id="stockpile-block-heading" className="text-sm font-semibold text-slate-900">
            Global stockpile
          </h2>
          <HelpTip label="Global stockpile">
            One global plan per species, in m³. In stock = acquired volume on
            CLOSED cases minus movements; on the road = expected volume on
            IN_TRANSPORT cases; potential = expected volume on OPEN and
            IN_PROGRESS cases; to acquire = desired − in stock − on the road.
            Potential is deliberately not subtracted, and a negative to acquire
            is a surplus. The block is current state, never period-filtered or
            attributed to a region.
          </HelpTip>
        </div>
        <p className="text-[11px] text-slate-600">
          Point-in-time current state · generated {generatedAt} · global, never a
          regional allocation
        </p>
      </div>

      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-5">
        <StockTile
          label="Desired"
          value={missing(stock.desired_m3) ? 'UNKNOWN' : formatM3(stock.desired_m3)}
          title="Stored target. A missing value is UNKNOWN, never zero."
        />
        <StockTile
          label="In stock"
          value={missing(stock.in_stock_m3) ? 'UNKNOWN' : formatM3(stock.in_stock_m3)}
          title="CLOSED acquired volumes plus signed movements. Potential is not added here."
        />
        <StockTile
          label="On the road"
          value={
            missing(stock.on_the_road_m3)
              ? 'UNKNOWN'
              : formatM3(stock.on_the_road_m3)
          }
          title="Expected volume on IN_TRANSPORT cases."
        />
        <StockTile
          label="Potential"
          value={
            missing(stock.potential_m3) ? 'UNKNOWN' : formatM3(stock.potential_m3)
          }
          title="Expected volume on OPEN and IN_PROGRESS cases. A separate series, never added to in stock."
        />
        <StockTile
          label="To acquire"
          value={
            missing(stock.to_acquire_m3)
              ? 'UNKNOWN'
              : formatToAcquire(stock.to_acquire_m3)
          }
          title="desired − in stock − on the road. A negative value is a surplus, never clamped."
          emphasis
        />
      </dl>

      <p className="mt-2 text-[11px] leading-relaxed text-slate-600">
        {missing(stock.species_count)
          ? 'Species count UNKNOWN'
          : stock.species_count === 1
            ? '1 species'
            : `${stock.species_count} species`}
        {' '}·{' '}
        {missing(stock.species_with_gap)
          ? 'gap count UNKNOWN'
          : stock.species_with_gap === 1
            ? '1 row has a positive gap'
            : `${stock.species_with_gap} rows have a positive gap`}
        . A gap is a target-versus-cover view, not a reservation; two cases can
        each see the same gap.
      </p>

      {unattributed ? (
        <p
          role="note"
          className="mt-2 rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-[11px] leading-relaxed text-amber-950"
        >
          <span className="font-semibold">Unattributed acquired volume.</span>{' '}
          {stock.unattributed_closed_cases} CLOSED case(s) carry{' '}
          {formatM3(stock.unattributed_acquired_m3)} that no species line
          attributes. The volume is disclosed here rather than guessed into a
          species or silently dropped.
        </p>
      ) : null}
    </section>
  );
}

function StockTile({
  label,
  value,
  title,
  emphasis = false,
}: {
  label: string;
  value: string;
  title: string;
  emphasis?: boolean;
}) {
  return (
    <div
      className={
        emphasis
          ? 'rounded-md border border-brand-200 bg-brand-50/50 px-3 py-2'
          : 'rounded-md border border-slate-200/90 bg-white px-3 py-2'
      }
      title={title}
    >
      <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
        {label}
      </dt>
      <dd
        className={
          emphasis
            ? 'mt-0.5 font-mono text-base font-semibold text-brand-950'
            : 'mt-0.5 font-mono text-base font-semibold text-slate-950'
        }
      >
        {value}
      </dd>
    </div>
  );
}
