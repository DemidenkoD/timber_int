import type { OrderPeriod } from '@/lib/apiGlobal';
import { cn } from '@/lib/cn';
import { PERIOD_OPTIONS } from '@/pages/global/overview/model';

interface PeriodSelectorProps {
  period: OrderPeriod;
  periodStart: string | undefined;
  periodEnd: string | undefined;
  onChange: (period: OrderPeriod) => void;
  scopeNote?: string;
}

/**
 * @deprecated v0.2 period selector. The frozen v0.3 `/overview/*` envelope is
 * point-in-time and has no period fields; the Global Overview no longer renders
 * this control. It remains only for the separate Global → Regions screen until
 * that screen is migrated off the retired selector.
 */
export function PeriodSelector({
  period,
  periodStart,
  periodEnd,
  onChange,
  scopeNote = 'applies to the coverage figures and the region activity table',
}: PeriodSelectorProps) {
  return (
    <section
      aria-label="Reporting period"
      className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-slate-200/90 bg-white px-3 py-2.5 shadow-panel"
    >
      <div role="group" aria-label="Period" className="flex items-center gap-1">
        <span className="mr-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
          Period
        </span>
        {PERIOD_OPTIONS.map((option) => {
          const selected = option.value === period;
          return (
            <button
              key={option.value}
              type="button"
              aria-pressed={selected}
              onClick={() => onChange(option.value)}
              className={cn(
                'rounded-md border px-2.5 py-1 text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1',
                selected
                  ? 'border-brand-600 bg-brand-50 font-semibold text-brand-950'
                  : 'border-slate-300 bg-white font-medium text-slate-600 hover:bg-slate-50',
              )}
            >
              {option.label}
            </button>
          );
        })}
      </div>
      <p className="text-xs text-slate-600">
        {periodStart && periodEnd
          ? `${periodStart} → ${periodEnd}`
          : 'Period range UNKNOWN'}{' '}
        · {scopeNote}.
      </p>
    </section>
  );
}
