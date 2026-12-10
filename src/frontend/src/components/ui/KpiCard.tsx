import { Badge } from '@/components/ui/Badge';

interface KpiCardProps {
  label: string;
  hint: string;
}

/**
 * KPI values stay UNKNOWN until a sourced count arrives. Rendering a zero here
 * would falsely imply "no alerts" when the feed simply has not reported.
 */
export function KpiCard({ label, hint }: KpiCardProps) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-panel">
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          {label}
        </p>
        <Badge tone="neutral" className="border-dashed">
          UNKNOWN
        </Badge>
      </div>
      <p className="mt-3 font-mono text-2xl font-semibold tracking-tight text-slate-500">
        UNKNOWN
      </p>
      <p className="mt-1 text-xs leading-relaxed text-slate-500">{hint}</p>
    </div>
  );
}
