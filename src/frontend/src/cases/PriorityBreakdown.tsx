import { Badge } from '@/components/ui/Badge';
import type { PriorityComponents } from '@/lib/api';
import { formatScore, formatUtcInstant } from './format';

const COMPONENT_LABELS: Record<string, string> = {
  SEVERITY: 'Severity',
  URGENCY: 'Urgency',
  STOCK_GAP: 'Stock gap',
  FRESHNESS: 'Freshness',
};

function formatRawInput(
  raw: unknown,
  numeric: number | null,
  unit: string | null,
): string {
  if (raw !== null && raw !== undefined && String(raw).trim() !== '') {
    return unit ? `${String(raw)} (${unit})` : String(raw);
  }
  if (numeric !== null && Number.isFinite(numeric)) {
    return unit ? `${numeric} ${unit}` : String(numeric);
  }
  return 'UNKNOWN';
}

export function PriorityBreakdown({
  components,
}: {
  components: PriorityComponents | null;
}) {
  if (!components) {
    return (
      <div className="rounded-md border border-dashed border-slate-300 bg-slate-50/70 px-3 py-2 text-xs text-slate-600">
        Priority components were not returned by the API. Score rationale is UNKNOWN.
      </div>
    );
  }

  return (
    <div
      className="rounded-md border border-slate-200 bg-white px-3.5 py-3 text-xs"
      data-testid="priority-breakdown"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-700">
            Deterministic priority breakdown
          </h3>
          <p className="mt-0.5 text-slate-600">{components.rationale}</p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge
            tone={
              components.score_state === 'COMPUTED'
                ? 'success'
                : components.score_state === 'PARTIAL'
                  ? 'warning'
                  : 'neutral'
            }
          >
            {components.score_state}
          </Badge>
          <Badge tone="neutral">
            {components.formula_version} · weights v{components.weights_version}
          </Badge>
        </div>
      </div>

      {components.components.length > 0 ? (
        <div className="table-scroll mt-3" role="region" aria-label="Priority components table" tabIndex={0}>
          <table className="w-full min-w-[540px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-[10px] uppercase tracking-wide text-slate-500">
                <th scope="col" className="px-2 py-1.5 font-semibold">Factor</th>
                <th scope="col" className="px-2 py-1.5 font-semibold">Weight</th>
                <th scope="col" className="px-2 py-1.5 font-semibold">Input</th>
                <th scope="col" className="px-2 py-1.5 font-semibold">Normalised</th>
                <th scope="col" className="px-2 py-1.5 font-semibold">Basis / note</th>
              </tr>
            </thead>
            <tbody>
              {components.components.map((entry) => (
                <tr key={entry.key} className="border-b border-slate-100 align-top">
                  <td className="px-2 py-1.5 font-medium text-slate-800">
                    {COMPONENT_LABELS[entry.key] ?? entry.key}
                  </td>
                  <td className="px-2 py-1.5 font-mono text-slate-700">
                    {Math.round(entry.weight * 100)}%
                  </td>
                  <td className="px-2 py-1.5 text-slate-700">
                    {entry.input_present ? (
                      <span className="font-mono">
                        {formatRawInput(
                          entry.input.raw,
                          entry.input.numeric,
                          entry.input.unit,
                        )}
                      </span>
                    ) : (
                      <Badge tone="neutral" className="border-dashed">
                        UNKNOWN
                      </Badge>
                    )}
                  </td>
                  <td className="px-2 py-1.5 font-mono text-slate-700">
                    {entry.normalised !== null && Number.isFinite(entry.normalised)
                      ? formatScore(entry.normalised * 100)
                      : 'UNKNOWN'}
                  </td>
                  <td className="px-2 py-1.5 text-slate-600">
                    <span className="font-mono text-[10px] text-slate-500">
                      {entry.reason_code ?? '—'}
                    </span>
                    {entry.note ? ` · ${entry.note}` : ''}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {components.missing_inputs.length > 0 ? (
        <div className="mt-2.5 rounded border border-amber-200 bg-amber-50/70 px-2.5 py-2 text-[11px] text-amber-950">
          <span className="font-semibold">Missing inputs ({components.missing_inputs.length}):</span>{' '}
          {components.missing_inputs
            .map((item) => `${item.component} (${item.reason_code})`)
            .join(' · ')}
        </div>
      ) : null}

      <p className="mt-2 text-[10px] text-slate-500">
        Computed {formatUtcInstant(components.computed_at)} from{' '}
        {components.weights_source}.
      </p>
    </div>
  );
}
