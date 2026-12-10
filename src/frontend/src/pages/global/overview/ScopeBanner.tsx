import { Badge } from '@/components/ui/Badge';
import type { ReportingScope } from '@/lib/apiGlobal';
import { cn } from '@/lib/cn';
import type { ScopeRegionLabel } from '@/pages/global/overview/model';

interface ScopeBannerProps {
  scope: ReportingScope;
  labels: ScopeRegionLabel[];
  partialLabel: string;
  /** The `/regions` directory is still loading; ids have no code yet. */
  pending?: boolean;
}

/**
 * D-60 scope on the report itself. `coverage_note` is fixed server text and is
 * rendered verbatim (C-01): this component never rewrites or trims it. A
 * partial union is labelled as a union, never as a global total.
 */
export function ScopeBanner({ scope, labels, partialLabel, pending = false }: ScopeBannerProps) {
  const partial = !scope.scope_complete;
  const unresolved = labels.filter((label) => !label.known).length;

  return (
    <section
      aria-label="Reporting scope"
      data-testid="scope-banner"
      className={cn(
        'mb-4 rounded-lg border px-4 py-3',
        partial
          ? 'border-amber-300 bg-amber-50/70'
          : 'border-slate-200/90 bg-white',
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={partial ? 'warning' : 'success'}>
          {partial ? 'Partial view' : 'Complete scope'}
        </Badge>
        {partial ? (
          <p role="status" className="text-sm font-semibold text-amber-950">
            {partialLabel}
          </p>
        ) : (
          <p className="text-sm font-semibold text-slate-900">
            {scope.regions_included.length} region
            {scope.regions_included.length === 1 ? '' : 's'} in scope
          </p>
        )}
      </div>

      <p
        data-testid="coverage-note"
        className="mt-1.5 text-sm leading-relaxed text-slate-700"
      >
        {scope.coverage_note}
      </p>

      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
          Included
        </span>
        {pending ? (
          <span role="status" className="text-[11px] text-slate-600">
            Resolving included region codes… no code is guessed.
          </span>
        ) : (
          <ul aria-label="Included regions" className="flex flex-wrap gap-1.5">
            {labels.map((label) => (
              <li key={label.id}>
                <span
                  data-testid={`scope-region-${label.id}`}
                  className={cn(
                    'inline-flex items-center rounded border px-1.5 py-0.5 font-mono text-[11px] font-semibold uppercase tracking-wide',
                    label.known
                      ? 'border-slate-300 bg-white text-slate-800'
                      : 'border-dashed border-slate-400 bg-slate-50 text-slate-600',
                  )}
                  title={
                    label.known
                      ? label.code
                      : 'This region id has no code in your permitted region directory.'
                  }
                >
                  {label.code}
                </span>
              </li>
            ))}
          </ul>
        )}
        {!pending && unresolved > 0 ? (
          <span className="text-[11px] text-slate-600">
            {unresolved} included region id(s) could not be resolved to a code —
            shown as UNKNOWN, never blank.
          </span>
        ) : null}
      </div>

      {partial ? (
        <p className="mt-2 text-[11px] leading-relaxed text-slate-700">
          These figures are the union of the regions listed above, not a global
          portfolio total. Absence of a row is not an all-clear.
        </p>
      ) : null}
    </section>
  );
}
