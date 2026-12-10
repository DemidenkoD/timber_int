import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { OfficialWarningBadge } from '@/components/ui/ModeBadges';
import { Panel } from '@/components/ui/Panel';
import { EmptyState, LoadingState, UnknownState } from '@/components/states';
import { formatDateTime } from '@/lib/format';
import type {
  OfficialWarning,
  RegionWarningsResponse,
} from '@/lib/api';
import type { Loadable } from '@/lib/loadable';
import { normalizeFeedState, type FeedState } from '@/shell/feedStatus';
import { FeedStatusBadge } from '@/shell/components/FeedStatusBadge';
import { coverageTone, type SelectedAlertItem } from '@/alerts/alertsModel';
import { GlobalOverlayContext } from '@/alerts/GlobalOverlayContext';
import { OfficialWarningsTable } from '@/alerts/OfficialWarningsTable';

interface OfficialWarningsPanelProps {
  warnings: Loadable<RegionWarningsResponse>;
  regionCode: string;
  regionName: string;
  coverageLabel: FeedState | 'UNKNOWN';
  filteredWarnings: OfficialWarning[];
  sortedOverlayEvents: OfficialWarning[];
  showAllTiers: boolean;
  hiddenCountDescription: string;
  onShowAllTiers: () => void;
  onClearFilters: () => void;
  onRetry: () => void;
  canWrite: boolean;
  selectedItem: SelectedAlertItem | null;
  onToggleDetails: (warningId: string | null) => void;
  onOpenCase: (warning: OfficialWarning) => void;
}

/**
 * The official-warning panel. Provider label, coverage and gaps are always
 * shown; a cancelled/expired row stays in history and a broken feed renders
 * UNKNOWN, never zero warnings.
 */
export function OfficialWarningsPanel({
  warnings,
  regionCode,
  regionName,
  coverageLabel,
  filteredWarnings,
  sortedOverlayEvents,
  showAllTiers,
  hiddenCountDescription,
  onShowAllTiers,
  onClearFilters,
  onRetry,
  canWrite,
  selectedItem,
  onToggleDetails,
  onOpenCase,
}: OfficialWarningsPanelProps) {
  return (
    <Panel
      id="official-warnings"
      tone="official"
      title="Official warnings"
      help="Provider-issued warnings. Provider label, coverage and gaps are always shown. Official warnings are never converted into internal alerts without a separate, audited correlation step; a cancelled or expired warning remains visible in history."
      actions={<OfficialWarningBadge />}
    >
      <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-slate-600">
        <span>Source: national CAP / GDACS overlay providers</span>
        <Badge tone={coverageTone(coverageLabel)}>
          Coverage {coverageLabel}
        </Badge>
        {warnings.kind === 'loaded' ? (
          <span>Generated {formatDateTime(warnings.data.generated_at)}</span>
        ) : null}
      </div>

      {!canWrite ? (
        <p className="mb-3 text-[11px] leading-relaxed text-slate-600">
          Open case actions are disabled for this account: creation needs an
          operational role and the CASE_OPEN grant. The server enforces
          both.
        </p>
      ) : null}

      {warnings.kind === 'loading' || warnings.kind === 'idle' ? (
        <LoadingState label="official warnings" />
      ) : warnings.kind === 'error' ? (
        <div>
          <UnknownState
            title="Official warnings UNKNOWN"
            description={`The official-warning service did not return a payload. Coverage is UNKNOWN and this is not an all-clear. ${warnings.failure.message}`}
          />
          <Button
            className="mt-3"
            size="sm"
            variant="secondary"
            onClick={onRetry}
          >
            Retry
          </Button>
        </div>
      ) : (
        <>
          <p className="text-sm leading-relaxed text-slate-700">
            {warnings.data.coverage_banner}
          </p>

          {warnings.data.coverage.length > 0 ? (
            <div
              className="table-scroll mt-3"
              role="region"
              aria-label="Official warning provider coverage table"
              tabIndex={0}
            >
              <table
                aria-label="Official warning provider coverage"
                className="w-full min-w-[420px] border-collapse text-left text-xs"
              >
                <thead>
                  <tr className="border-b border-slate-200 text-[10px] uppercase tracking-wide text-slate-500">
                    <th scope="col" className="px-2 py-1.5 font-semibold">Provider</th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">Scope</th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">State</th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">Last success</th>
                  </tr>
                </thead>
                <tbody>
                  {warnings.data.coverage.map((entry) => (
                    <tr
                      key={entry.provider}
                      className="border-b border-slate-100 align-top transition-colors hover:bg-slate-50/80"
                    >
                      <td className="px-2 py-1.5 font-medium text-slate-800">
                        {entry.provider}
                      </td>
                      <td className="px-2 py-1.5 text-slate-700">
                        {entry.national ? 'National' : 'Overlay'}
                      </td>
                      <td className="px-2 py-1.5">
                        <FeedStatusBadge
                          state={normalizeFeedState(entry.status)}
                        />
                      </td>
                      <td className="px-2 py-1.5 text-slate-700">
                        {formatDateTime(entry.last_success_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          {warnings.data.gaps.length > 0 ? (
            <div className="mt-3">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-amber-900">
                Coverage gaps
              </h3>
              <ul className="mt-1 space-y-1 text-[11px] leading-relaxed text-slate-700">
                {warnings.data.gaps.map((gap, index) => (
                  <li
                    key={`${gap.country}-${gap.provider ?? 'none'}-${index}`}
                    className="rounded border border-amber-200 bg-amber-50/60 px-2 py-1"
                  >
                    <span className="font-medium">{gap.country}</span>
                    {gap.provider ? ` · ${gap.provider}` : ''} ·{' '}
                    {gap.status}
                    {gap.reason ? ` — ${gap.reason}` : ''}
                    {gap.banner ? ` — ${gap.banner}` : ''}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {warnings.data.warnings.length === 0 ? (
            <div className="mt-3">
              <EmptyState
                title={
                  coverageLabel === 'UNKNOWN'
                    ? 'Official warning coverage UNKNOWN'
                    : warnings.data.overlay &&
                        warnings.data.overlay.total > 0
                      ? 'No regional warning rows — global overlay events exist'
                      : 'No official warnings in this response'
                }
                description={
                  coverageLabel === 'UNKNOWN'
                    ? 'No provider has reported coverage. This is not an all-clear.'
                    : warnings.data.overlay &&
                        warnings.data.overlay.total > 0
                      ? `No regional warning rows were returned, but the global disaster overlay holds ${warnings.data.overlay.total} event(s). Coverage limits still apply; this is not an all-clear.`
                      : 'The providers returned no warning rows. Coverage limits still apply; this is not an all-clear.'
                }
              />
            </div>
          ) : filteredWarnings.length === 0 && !showAllTiers ? (
            <div className="mt-3">
              <EmptyState
                title="No impactful official warnings"
                description={hiddenCountDescription}
                action={
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    onClick={onShowAllTiers}
                  >
                    Show all
                  </Button>
                }
              />
            </div>
          ) : filteredWarnings.length === 0 ? (
            <div className="mt-3">
              <EmptyState
                title="No official warnings match the severity or search filter"
                description={`${warnings.data.warnings.length} official warning(s) are loaded, but none match the active lead filter.`}
                action={
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    onClick={onClearFilters}
                  >
                    Clear filters
                  </Button>
                }
              />
            </div>
          ) : (
            <OfficialWarningsTable
              warnings={filteredWarnings}
              regionCode={regionCode}
              regionName={regionName}
              selectedItem={selectedItem}
              canWrite={canWrite}
              onToggleDetails={onToggleDetails}
              onOpenCase={onOpenCase}
            />
          )}

          <GlobalOverlayContext
            overlay={warnings.data.overlay}
            events={sortedOverlayEvents}
            regionCode={regionCode}
            regionName={regionName}
            selectedItem={selectedItem}
            canWrite={canWrite}
            onToggleDetails={onToggleDetails}
            onOpenCase={onOpenCase}
          />
        </>
      )}

      <p className="mt-3 text-[11px] leading-relaxed text-slate-500">
        Coverage gaps exist in every region. Missing, stale or failed
        official data is not an all-clear.
      </p>
    </Panel>
  );
}
