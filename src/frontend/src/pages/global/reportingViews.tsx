/**
 * Shared presentation components for the global reporting screens (T1-38).
 *
 * Every screen in `/global/*` is read-only: it renders the server envelope's
 * `scope`, never sums GLOBAL and REGIONAL rows and never turns a missing figure
 * into zero. Pure helpers live in `reporting.ts` so this file only exports
 * components.
 */

import type { RegionRecord } from '@/lib/api';
import type { ReportingScope } from '@/lib/apiGlobal';
import { EmptyState } from '@/components/states';
import { formatDateTime } from '@/lib/format';
import { ScopeBanner } from '@/pages/global/overview/ScopeBanner';
import { scopeRegionLabels } from '@/pages/global/overview/model';
import { partialScopeLabel } from '@/pages/global/reporting';

interface GlobalScopeSummaryProps {
  scope: ReportingScope;
  records: readonly RegionRecord[];
  permittedCodes: ReadonlySet<string>;
  /** The `/regions` directory is still loading; no code is guessed. */
  pending?: boolean;
}

/**
 * The D-60 scope on a report: the fixed `coverage_note` verbatim plus the
 * persistent partial-view label. A specialist union is never presented as a
 * global total.
 */
export function GlobalScopeSummary({
  scope,
  records,
  permittedCodes,
  pending = false,
}: GlobalScopeSummaryProps) {
  return (
    <ScopeBanner
      scope={scope}
      labels={scopeRegionLabels(scope.regions_included, records, permittedCodes)}
      partialLabel={partialScopeLabel(scope)}
      pending={pending}
    />
  );
}

/** Empty-scope honesty: an empty report is never an all-clear. */
export function EmptyScopeReport({
  scope,
  reportName,
}: {
  scope: ReportingScope;
  reportName: string;
}) {
  return (
    <div data-testid="empty-scope" className="space-y-3">
      <EmptyState
        title={`No region in the ${reportName} reporting scope`}
        description={scope.coverage_note}
      />
      <p className="rounded-lg border border-dashed border-slate-300 bg-white px-4 py-3 text-xs leading-relaxed text-slate-600">
        This report is empty, not an all-clear. No portfolio total is shown and
        the absence of rows is not evidence of safe conditions. Ask an
        administrator about your reporting scope.
      </p>
    </div>
  );
}

/** Read-only statement shared by the three reporting screens. */
export function ReadOnlyNote() {
  return (
    <p className="rounded-md border border-slate-200/90 bg-white px-3 py-2 text-[11px] leading-relaxed text-slate-600">
      Read-only surface: the global tab issues <code>GET</code> requests only.
      Create, transition, approval and award actions live on the region surface
      that owns the record.
    </p>
  );
}

/** Shared "generated at / mode / projection" line. */
export function ReportGeneratedLine({
  generatedAt,
  mode,
  label,
}: {
  generatedAt: string;
  mode: string;
  label: string;
}) {
  return (
    <p className="text-xs text-slate-600">
      {label} generated {formatDateTime(generatedAt)} · {mode} namespace · a
      read-only server projection, not a live provider feed.
    </p>
  );
}
