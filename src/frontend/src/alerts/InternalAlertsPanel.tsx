import { useMemo } from 'react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { InternalAlertBadge } from '@/components/ui/ModeBadges';
import { Panel } from '@/components/ui/Panel';
import { EmptyState, LoadingState, UnknownState } from '@/components/states';
import { cn } from '@/lib/cn';
import { formatDateTime } from '@/lib/format';
import { impactTierTone } from '@/lib/formatLabels';
import type { InternalAlert, RegionAlertsResponse } from '@/lib/api';
import type { Loadable } from '@/lib/loadable';
import { groupBySeverity, SEVERITY_TIER_META } from '@/lib/severity';
import { focusIdForInternalAlert } from '@/map/focus';
import {
  derivedTier,
  hazardClassLabel,
  severityLabel,
  STATUS_ORDER,
  type SelectedAlertItem,
} from '@/alerts/alertsModel';

interface InternalAlertsPanelProps {
  alerts: Loadable<RegionAlertsResponse>;
  regionCode: string;
  regionName: string;
  selectedStatuses: string[];
  onToggleStatus: (status: string) => void;
  filteredAlerts: InternalAlert[];
  showAllTiers: boolean;
  hiddenCountDescription: string;
  onShowAllTiers: () => void;
  onClearFilters: () => void;
  onRetry: () => void;
  selectedItem: SelectedAlertItem | null;
  onToggleDetails: (alertId: string | null) => void;
}

/**
 * The internal rule-alert panel: status filter, severity-grouped table and the
 * explicit loading/empty/error states. A quiet list is never an all-clear.
 */
export function InternalAlertsPanel({
  alerts,
  regionCode,
  regionName,
  selectedStatuses,
  onToggleStatus,
  filteredAlerts,
  showAllTiers,
  hiddenCountDescription,
  onShowAllTiers,
  onClearFilters,
  onRetry,
  selectedItem,
  onToggleDetails,
}: InternalAlertsPanelProps) {
  const groupedAlerts = useMemo(
    () => groupBySeverity(filteredAlerts),
    [filteredAlerts],
  );

  return (
    <Panel
      id="internal-alerts"
      title="Internal alerts"
      help="Deterministic threshold alerts from the configured regional rules. Both ACTIVE and UPDATED are live states. Internal alerts are rule outcomes, never official warnings; the response publishes no freshness field, so generated-at and each row's fetched-at are shown instead of an invented feed state."
      actions={<InternalAlertBadge />}
    >
      <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <span>Source: internal rule engine</span>
        {alerts.kind === 'loaded' ? (
          <>
            <span aria-hidden="true">·</span>
            <span>Generated {formatDateTime(alerts.data.generated_at)}</span>
          </>
        ) : null}
        <Badge tone={alerts.kind === 'error' ? 'warning' : 'neutral'}>
          {alerts.kind === 'error' ? 'Feed UNKNOWN' : 'Internal feed'}
        </Badge>
      </div>

      <fieldset className="mb-4">
        <legend className="text-[11px] font-semibold uppercase tracking-wide text-slate-600">
          Status filter
        </legend>
        <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-2">
          {STATUS_ORDER.map((status) => {
            const checked = selectedStatuses.includes(status);
            return (
              <label
                key={status}
                className="flex items-center gap-1.5 text-xs text-slate-700"
              >
                <input
                  type="checkbox"
                  className="h-4 w-4 rounded border-slate-300 text-brand-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                  checked={checked}
                  onChange={() => onToggleStatus(status)}
                />
                {status}
              </label>
            );
          })}
          <HelpTip label="Status filter">
            Default: ACTIVE + UPDATED. At least one status stays selected; the
            filter is stored in the URL.
          </HelpTip>
        </div>
      </fieldset>

      {alerts.kind === 'loading' || alerts.kind === 'idle' ? (
        <LoadingState label="internal alerts" />
      ) : alerts.kind === 'error' ? (
        <div>
          <UnknownState
            title="Internal alerts UNKNOWN"
            description={`The internal-alert service did not return a payload. This is UNKNOWN, not zero alerts. ${
              alerts.failure.message
            }`}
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
      ) : alerts.data.items.length === 0 ? (
        <div>
          <EmptyState
            title={
              selectedStatuses.every(
                (status) => status === 'ACTIVE' || status === 'UPDATED',
              )
                ? `No active internal alerts for ${regionName}`
                : `No internal alerts for ${regionName} in the selected statuses`
            }
            description={`The rule engine returned no matching alerts. Absence of alerts is not evidence of safe conditions. Generated ${formatDateTime(
              alerts.data.generated_at,
            )}.`}
          />
          <p className="mt-3 text-[11px] leading-relaxed text-slate-500">
            An empty rule feed can mean the forecast did not cross a
            configured threshold; it is not an all-clear.
          </p>
        </div>
      ) : filteredAlerts.length === 0 && !showAllTiers ? (
        <EmptyState
          title="No impactful internal alerts"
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
      ) : filteredAlerts.length === 0 ? (
        <EmptyState
          title="No internal alerts match the severity or search filter"
          description={`${alerts.data.items.length} internal alert(s) are loaded, but none match the active lead filter.`}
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
      ) : (
        <>
          <div
            className="table-scroll"
            role="region"
            aria-label="Internal alerts table"
            tabIndex={0}
          >
            <table className="w-full min-w-[980px] border-collapse text-left text-sm">
              <caption className="sr-only">
                Internal rule alerts for {regionName}, ordered from highest
                severity to lowest. An internal alert is never an official
                warning.
              </caption>
              <thead>
                <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                  <th scope="col" className="px-2 py-2 font-semibold">Status</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Type</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Hazard class</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Impact tier</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Severity</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Point</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Valid from</th>
                  <th scope="col" className="px-2 py-2 font-semibold">End</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Provider</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Rule</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Fetched at</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Actions</th>
                </tr>
              </thead>
              {groupedAlerts.map((group) => {
                const meta = SEVERITY_TIER_META[group.tier];
                return (
                  <tbody key={group.tier}>
                    <tr
                      data-severity-group={group.tier}
                      className={meta.headerClass}
                    >
                      <td
                        colSpan={12}
                        className="px-2.5 py-1.5 text-left text-xs font-semibold"
                      >
                        <span className="inline-flex flex-wrap items-center gap-2">
                          <Badge tone={meta.badgeTone}>{meta.label}</Badge>
                          <span>{meta.leadHint}</span>
                          <span className="font-mono text-[11px] font-normal opacity-80">
                            ({group.items.length})
                          </span>
                        </span>
                      </td>
                    </tr>
                    {group.items.map((alert) => {
                      const isSelected =
                        selectedItem?.kind === 'internal' &&
                        selectedItem.alert.id === alert.id;
                      return (
                        <tr
                          key={alert.id}
                          data-alert-id={alert.id}
                          className={
                            isSelected
                              ? cn(
                                  'border-b border-brand-200 bg-brand-50/70 align-top transition-colors',
                                  meta.rowAccent,
                                )
                              : cn(
                                  'border-b border-slate-100 align-top transition-colors hover:bg-slate-50/80',
                                  meta.rowAccent,
                                )
                          }
                        >
                          <td className="px-2 py-2 text-xs text-slate-700">
                            {alert.status}
                          </td>
                          <td className="px-2 py-2 text-xs text-slate-800">
                            <span className="font-medium">{alert.headline}</span>
                            <span className="mt-0.5 block text-[11px] text-slate-500">
                              {alert.alert_type}
                            </span>
                          </td>
                          <td className="px-2 py-2 text-xs text-slate-700">
                            {hazardClassLabel(alert)}
                          </td>
                          <td className="px-2 py-2 text-xs">
                            <Badge tone={impactTierTone(derivedTier(alert))}>
                              {derivedTier(alert)}
                            </Badge>
                          </td>
                          <td className="px-2 py-2 text-xs text-slate-700">
                            {severityLabel(alert)}
                          </td>
                          <td className="px-2 py-2 text-xs text-slate-700">
                            {alert.point_name}
                          </td>
                          <td className="px-2 py-2 text-xs text-slate-700">
                            {formatDateTime(alert.valid_from)}
                          </td>
                          <td
                            data-column="end"
                            className="px-2 py-2 text-xs text-slate-700"
                          >
                            {alert.valid_to
                              ? formatDateTime(alert.valid_to)
                              : 'UNKNOWN'}
                          </td>
                          <td className="px-2 py-2 text-xs text-slate-700">
                            <span>{alert.provider}</span>
                            {alert.source_record_id ? (
                              <span className="mt-0.5 block font-mono text-[10px] text-slate-500">
                                {alert.source_record_id}
                              </span>
                            ) : null}
                          </td>
                          <td className="px-2 py-2 text-xs text-slate-700">
                            <span className="font-mono text-[11px]">
                              {alert.rule_id} · v{alert.threshold_version}
                            </span>
                            <span className="mt-0.5 block font-mono text-[10px] text-slate-500">
                              threshold {alert.threshold_id}
                            </span>
                          </td>
                          <td className="px-2 py-2 text-xs text-slate-700">
                            {formatDateTime(alert.fetched_at)}
                          </td>
                          <td className="px-2 py-2 text-xs">
                            <div className="flex flex-wrap items-center gap-2">
                              <button
                                type="button"
                                aria-expanded={isSelected}
                                aria-label={`View details for ${alert.headline}`}
                                onClick={() =>
                                  onToggleDetails(isSelected ? null : alert.id)
                                }
                                className="rounded text-xs font-medium text-slate-700 underline underline-offset-4 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                              >
                                {isSelected ? 'Hide details' : 'Details'}
                              </button>
                              <Link
                                to={`/r/${regionCode}/workspace?focus=${encodeURIComponent(
                                  focusIdForInternalAlert(alert.id),
                                )}`}
                                aria-label={`Show ${alert.headline} on map`}
                                className="rounded text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                              >
                                Show on map
                              </Link>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                );
              })}
            </table>
          </div>
        </>
      )}
    </Panel>
  );
}
