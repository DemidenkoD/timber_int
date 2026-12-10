import { useMemo } from 'react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { cn } from '@/lib/cn';
import { formatDateTime } from '@/lib/format';
import { impactTierTone } from '@/lib/formatLabels';
import type { OfficialWarning } from '@/lib/api';
import { groupBySeverity, SEVERITY_TIER_META } from '@/lib/severity';
import { focusIdForWarning } from '@/map/focus';
import { formatPointLocation } from '@/map/features';
import {
  derivedTier,
  hazardClassLabel,
  warningPositionLabel,
  type SelectedAlertItem,
} from '@/alerts/alertsModel';

interface OfficialWarningsTableProps {
  warnings: OfficialWarning[];
  regionCode: string;
  regionName: string;
  selectedItem: SelectedAlertItem | null;
  canWrite: boolean;
  onToggleDetails: (warningId: string | null) => void;
  onOpenCase: (warning: OfficialWarning) => void;
}

/**
 * Severity-grouped official-warning table. Provider rows stay visually and
 * semantically distinct from internal alerts; missing coverage is a flag, not
 * an all-clear.
 */
export function OfficialWarningsTable({
  warnings,
  regionCode,
  regionName,
  selectedItem,
  canWrite,
  onToggleDetails,
  onOpenCase,
}: OfficialWarningsTableProps) {
  const groupedWarnings = useMemo(
    () => groupBySeverity(warnings),
    [warnings],
  );

  return (
    <div
      className="table-scroll mt-3"
      role="region"
      aria-label="Official warnings table"
      tabIndex={0}
    >
      <table className="w-full min-w-[900px] border-collapse text-left text-sm">
        <caption className="sr-only">
          Official warnings for {regionName}, ordered from highest
          severity to lowest. These are distinct from internal alerts.
        </caption>
        <thead>
          <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
            <th scope="col" className="px-2 py-2 font-semibold">Warning</th>
            <th scope="col" className="px-2 py-2 font-semibold">Hazard class</th>
            <th scope="col" className="px-2 py-2 font-semibold">Impact tier</th>
            <th scope="col" className="px-2 py-2 font-semibold">Severity</th>
            <th scope="col" className="px-2 py-2 font-semibold">Status</th>
            <th scope="col" className="px-2 py-2 font-semibold">Provider</th>
            <th scope="col" className="px-2 py-2 font-semibold">Valid from</th>
            <th scope="col" className="px-2 py-2 font-semibold">Valid to</th>
            <th scope="col" className="px-2 py-2 font-semibold">Position</th>
            <th scope="col" className="px-2 py-2 font-semibold">Flags</th>
            <th scope="col" className="px-2 py-2 font-semibold">Version</th>
            <th scope="col" className="px-2 py-2 font-semibold">Actions</th>
          </tr>
        </thead>
        {groupedWarnings.map((group) => {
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
              {group.items.map((warning) => {
                const isSelected =
                  selectedItem?.kind === 'warning' &&
                  selectedItem.warning.id === warning.id;
                return (
                  <tr
                    key={warning.id}
                    data-warning-id={warning.id}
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
                    <td className="px-2 py-2 text-xs text-slate-800">
                      <span className="font-medium">{warning.headline}</span>
                      <span className="mt-0.5 block text-[11px] text-slate-500">
                        {warning.alert_type} ·{' '}
                        {warning.category === 'DISASTER_OVERLAY'
                          ? `Disaster overlay (${
                              warning.region_id
                                ? 'assigned'
                                : 'intersects this region'
                            }) · context`
                          : 'Official warning'}
                        {formatPointLocation(warning.area_geojson)
                          ? ' · provider point location · no area drawn'
                          : ''}
                      </span>
                    </td>
                    <td className="px-2 py-2 text-xs text-slate-700">
                      {hazardClassLabel(warning)}
                    </td>
                    <td className="px-2 py-2 text-xs">
                      <Badge tone={impactTierTone(derivedTier(warning))}>
                        {derivedTier(warning)}
                      </Badge>
                    </td>
                    <td className="px-2 py-2 text-xs text-slate-700">
                      {warning.severity ?? 'UNKNOWN'}
                    </td>
                    <td className="px-2 py-2 text-xs text-slate-700">
                      {warning.status}
                    </td>
                    <td className="px-2 py-2 text-xs text-slate-700">
                      {warning.source}
                      {warning.source_record_id ? (
                        <span className="mt-0.5 block font-mono text-[10px] text-slate-500">
                          {warning.source_record_id}
                        </span>
                      ) : null}
                    </td>
                    <td className="px-2 py-2 text-xs text-slate-700">
                      {formatDateTime(warning.valid_from)}
                    </td>
                    <td className="px-2 py-2 text-xs text-slate-700">
                      {warning.expiry_unknown || !warning.valid_to
                        ? 'UNKNOWN'
                        : formatDateTime(warning.valid_to)}
                    </td>
                    <td className="px-2 py-2 text-xs text-slate-700">
                      {warningPositionLabel(warning)}
                    </td>
                    <td className="px-2 py-2 text-xs">
                      <span className="flex flex-wrap gap-1">
                        {!warning.area_geojson ? (
                          <Badge tone="warning">AREA UNKNOWN</Badge>
                        ) : null}
                        {warning.expiry_unknown ? (
                          <Badge tone="warning">EXPIRY UNKNOWN</Badge>
                        ) : null}
                        {warning.stale ? (
                          <Badge tone="warning">STALE</Badge>
                        ) : null}
                        {warning.partial ? (
                          <Badge tone="warning">PARTIAL</Badge>
                        ) : null}
                        {!warning.expiry_unknown &&
                        !warning.stale &&
                        !warning.partial &&
                        warning.area_geojson ? (
                          <span className="text-slate-500">—</span>
                        ) : null}
                      </span>
                    </td>
                    <td className="px-2 py-2 text-xs text-slate-700">
                      <span>v{warning.latest_version}</span>
                      <span className="mt-0.5 block text-[10px] text-slate-500">
                        fetched {formatDateTime(warning.fetched_at)}
                      </span>
                    </td>
                    <td className="px-2 py-2 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          aria-expanded={isSelected}
                          aria-label={`View details for ${warning.headline}`}
                          onClick={() =>
                            onToggleDetails(isSelected ? null : warning.id)
                          }
                          className="rounded text-xs font-medium text-slate-700 underline underline-offset-4 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                        >
                          {isSelected ? 'Hide details' : 'Details'}
                        </button>
                        <Link
                          to={`/r/${regionCode}/workspace?focus=${encodeURIComponent(
                            focusIdForWarning(warning.id),
                          )}`}
                          aria-label={`Show ${warning.headline} on map`}
                          className="rounded text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                        >
                          Show on map
                        </Link>
                        {canWrite ? (
                          <button
                            type="button"
                            onClick={() => onOpenCase(warning)}
                            aria-label={`Open case from ${warning.headline}`}
                            className="rounded text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                          >
                            Open case
                          </button>
                        ) : null}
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
  );
}
