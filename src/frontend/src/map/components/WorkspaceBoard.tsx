import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { HelpTip } from '@/components/ui/HelpTip';
import type { WorkspaceAlert, WorkspaceCase } from '@/lib/apiWorkspace';
import { humanizeHazardClass, impactTierTone } from '@/lib/formatLabels';

interface WorkspaceBoardProps {
  alerts: readonly WorkspaceAlert[] | null;
  cases: readonly WorkspaceCase[] | null;
  loading: boolean;
  failed: boolean;
  selectedFeatureId: string | null;
  /** Selects the matching map feature (by stored alert/case id). */
  onSelect: (storedId: string) => void;
}

function outcomeTone(outcome: string): BadgeTone {
  if (outcome === 'SUCCESS') return 'success';
  if (outcome === 'FAILED') return 'danger';
  if (outcome === 'ONGOING') return 'info';
  return 'neutral';
}

function geometryClaim(alert: WorkspaceAlert): string {
  if (!alert.geometry_type) return 'AREA UNKNOWN';
  return alert.geometry_type === 'Point'
    ? 'approximate zone'
    : 'provider zone';
}

/**
 * The impact-lensed alert list and the open-case list (D-78).
 *
 * The two lists are stacked and each spans the full content width. They used to
 * share a two-column grid whose unequal column lengths read as a misaligned
 * board, and a long case key could squeeze the case title into a narrow
 * remainder. Rows now put the key on its own truncated line and the title
 * beneath it.
 *
 * Both lists carry the same records as the map and the list alternative — one
 * is never a summary of the other — and every empty state says why it is empty
 * without claiming an all-clear.
 */
export function WorkspaceBoard({
  alerts,
  cases,
  loading,
  failed,
  selectedFeatureId,
  onSelect,
}: WorkspaceBoardProps) {
  return (
    <section
      id="workspace-board"
      data-testid="workspace-board"
      aria-labelledby="workspace-board-heading"
      className="rounded-lg border border-slate-200/90 bg-white shadow-panel"
    >
      <div className="border-b border-slate-200/80 bg-slate-50/70 px-4 py-3 sm:px-5">
        <h2
          id="workspace-board-heading"
          className="text-sm font-semibold tracking-tight text-slate-900"
        >
          Alert &amp; case board
        </h2>
        <p className="mt-0.5 text-[11px] text-slate-500">
          Both lists carry the same records as the map above.
        </p>
      </div>

      <section
        data-testid="workspace-alerts-section"
        aria-labelledby="workspace-alerts-heading"
        aria-describedby="workspace-alerts-note"
        className="border-b border-slate-200/80 px-4 py-3 sm:px-5"
      >
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <h3
              id="workspace-alerts-heading"
              className="text-[11px] font-semibold uppercase tracking-wide text-slate-600"
            >
              Impactful alerts
            </h3>
            <HelpTip label="Impactful alerts">
              Official warning zones and internal rule zones in this window.
            </HelpTip>
          </div>
          <span
            id="workspace-alerts-note"
            className="text-[11px] text-slate-500"
          >
            A quiet list is not an all-clear: the impact lens can hide advisory,
            context and unknown rows, and warning coverage can be UNKNOWN.
          </span>
        </div>

        {failed ? (
          <p
            role="status"
            className="mt-1.5 text-[11px] leading-relaxed text-amber-900"
          >
            UNKNOWN — the workspace projection could not be read (or the region
            scope is unavailable), so the alert count and tier lens are not
            available. This board is not an all-clear.
          </p>
        ) : alerts === null ? (
          loading ? (
            <p role="status" className="mt-1.5 text-[11px] text-slate-500">
              Loading alerts; the list is UNKNOWN until the response arrives.
            </p>
          ) : (
            <p
              role="status"
              className="mt-1.5 text-[11px] leading-relaxed text-slate-600"
            >
              UNKNOWN — the alert list has not been read, so this board makes no
              statement about current alerts.
            </p>
          )
        ) : alerts.length === 0 ? (
          <p
            role="status"
            className="mt-1.5 text-[11px] leading-relaxed text-slate-600"
          >
            No impactful alert in this window.
          </p>
        ) : (
          <ul className="mt-1.5 space-y-1">
            {alerts.map((alert) => {
              const selected =
                selectedFeatureId ===
                `${alert.alert_kind === 'INTERNAL' ? 'alert' : 'warning'}-${alert.id}`;
              return (
                <li key={alert.id}>
                  <button
                    type="button"
                    onClick={() => onSelect(alert.id)}
                    aria-pressed={selected}
                    className={`block w-full rounded-md border px-3 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 ${
                      selected
                        ? 'border-brand-400 bg-brand-50/80 ring-1 ring-brand-300'
                        : 'border-slate-200 bg-white hover:bg-slate-50'
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-1.5">
                      <Badge
                        tone={
                          alert.alert_kind === 'INTERNAL' ? 'info' : 'official'
                        }
                      >
                        {alert.alert_kind === 'INTERNAL' ? 'Internal' : 'Official'}
                      </Badge>
                      <Badge tone={impactTierTone(alert.impact_tier)}>
                        {alert.impact_tier}
                      </Badge>
                      <span
                        className="min-w-0 flex-1 truncate text-xs font-medium text-slate-900"
                        title={alert.headline}
                      >
                        {alert.headline}
                      </span>
                    </span>
                    <span className="mt-1 block truncate text-[11px] text-slate-500">
                      {humanizeHazardClass(alert.hazard_class)} · {alert.status}{' '}
                      · {geometryClaim(alert)}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section
        data-testid="workspace-cases-section"
        aria-labelledby="workspace-cases-heading"
        aria-describedby="workspace-cases-note"
        className="px-4 py-3 sm:px-5"
      >
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <h3
              id="workspace-cases-heading"
              className="text-[11px] font-semibold uppercase tracking-wide text-slate-600"
            >
              Open cases
            </h3>
            <HelpTip label="Open cases">
              Cases are decisions taken from alerts.
            </HelpTip>
          </div>
          <span
            id="workspace-cases-note"
            className="text-[11px] text-slate-500"
          >
            An empty list is not a hazard statement.
          </span>
        </div>

        {failed ? (
          <p
            role="status"
            className="mt-1.5 text-[11px] leading-relaxed text-amber-900"
          >
            UNKNOWN — the open-case list could not be read. An empty board here
            would not mean there are no cases.
          </p>
        ) : cases === null ? (
          loading ? (
            <p role="status" className="mt-1.5 text-[11px] text-slate-500">
              Loading cases; the list is UNKNOWN until the response arrives.
            </p>
          ) : (
            <p
              role="status"
              className="mt-1.5 text-[11px] leading-relaxed text-slate-600"
            >
              UNKNOWN — the open-case list has not been read. An empty board
              here would not mean there are no cases.
            </p>
          )
        ) : cases.length === 0 ? (
          <p
            role="status"
            className="mt-1.5 text-[11px] leading-relaxed text-slate-600"
          >
            No ongoing case in this region yet.
          </p>
        ) : (
          <ul className="mt-1.5 space-y-1">
            {cases.map((caseRecord) => {
              const selected = selectedFeatureId === `case-${caseRecord.id}`;
              const priority = Number.isFinite(caseRecord.priority_score)
                ? caseRecord.priority_score.toFixed(1)
                : 'UNKNOWN';
              return (
                <li key={caseRecord.id}>
                  <button
                    type="button"
                    onClick={() => onSelect(caseRecord.id)}
                    aria-pressed={selected}
                    className={`block w-full rounded-md border px-3 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 ${
                      selected
                        ? 'border-brand-400 bg-brand-50/80 ring-1 ring-brand-300'
                        : 'border-slate-200 bg-white hover:bg-slate-50'
                    }`}
                  >
                    <span className="flex min-w-0 flex-col gap-1.5 sm:flex-row sm:items-center sm:justify-between">
                      <span
                        className="min-w-0 w-full flex-1 truncate font-mono text-[11px] font-semibold text-slate-700 sm:w-auto"
                        title={caseRecord.case_key}
                      >
                        {caseRecord.reference}
                      </span>
                      <span className="flex max-w-full flex-wrap items-center gap-1 sm:shrink-0 sm:justify-end">
                        <Badge
                          tone="neutral"
                          className="px-1.5 text-[10px] tracking-normal"
                        >
                          {caseRecord.status}
                        </Badge>
                        <Badge
                          tone={outcomeTone(caseRecord.outcome)}
                          className="px-1.5 text-[10px] tracking-normal"
                        >
                          {caseRecord.outcome}
                        </Badge>
                        <Badge
                          tone="neutral"
                          className="px-1.5 text-[10px] tracking-normal"
                          title={`Priority score ${priority}`}
                        >
                          P {priority}
                        </Badge>
                      </span>
                    </span>
                    <span
                      className="mt-0.5 block truncate text-xs font-medium text-slate-900"
                      title={caseRecord.title}
                    >
                      {caseRecord.title}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </section>
  );
}
