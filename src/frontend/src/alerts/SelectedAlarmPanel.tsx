import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/Button';
import { CloseIcon, TargetIcon } from '@/components/ui/icons';
import {
  InternalAlertBadge,
  OfficialWarningBadge,
} from '@/components/ui/ModeBadges';
import { Panel } from '@/components/ui/Panel';
import type { OfficialWarning } from '@/lib/api';
import { focusIdForInternalAlert, focusIdForOverlayEvent, focusIdForWarning } from '@/map/focus';
import { AlertDetailPanel } from '@/alerts/AlertDetailPanel';
import {
  severityLabel,
  warningPositionLabel,
  type SelectedAlertItem,
} from '@/alerts/alertsModel';

interface SelectedAlarmPanelProps {
  item: SelectedAlertItem;
  regionCode: string;
  regionId: string | null;
  canWrite: boolean;
  onClose: () => void;
  onOpenCase: (warning: OfficialWarning) => void;
}

/**
 * Sticky detail card for the selected internal alert, official warning or
 * global overlay event, plus the embedded derived-impact panel.
 */
export function SelectedAlarmPanel({
  item,
  regionCode,
  regionId,
  canWrite,
  onClose,
  onOpenCase,
}: SelectedAlarmPanelProps) {
  return (
    <div className="xl:sticky xl:top-4 xl:order-2">
      <Panel
        id="selected-alarm-detail"
        tone={item.kind === 'internal' ? 'default' : 'official'}
        title="Selected alarm details"
        description={
          item.kind === 'internal'
            ? `Internal rule alert · ${item.alert.alert_type}`
            : item.kind === 'overlay'
              ? `Global disaster overlay · ${item.event.alert_type}`
              : `Official warning · ${item.warning.alert_type}`
        }
        actions={
          <div className="flex items-center gap-2">
            {item.kind === 'internal' ? (
              <InternalAlertBadge />
            ) : (
              <OfficialWarningBadge />
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close alarm details"
              className="rounded p-1 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            >
              <CloseIcon />
            </button>
          </div>
        }
      >
        {item.kind === 'internal' ? (
          <div className="space-y-3 text-xs">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">
                {item.alert.headline}
              </h3>
              <p className="mt-1 text-slate-700">
                {item.alert.description ?? 'Description UNKNOWN'}
              </p>
            </div>
            <dl className="grid gap-2 rounded-md border border-slate-200 bg-slate-50/70 p-3 sm:grid-cols-2">
              <div>
                <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  Status / severity
                </dt>
                <dd className="mt-0.5 font-medium text-slate-900">
                  {item.alert.status} · {severityLabel(item.alert)}
                </dd>
              </div>
              <div>
                <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  Point
                </dt>
                <dd className="mt-0.5 font-medium text-slate-900">
                  {item.alert.point_name}
                </dd>
              </div>
              <div>
                <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  Urgency / certainty
                </dt>
                <dd className="mt-0.5 text-slate-800">
                  {item.alert.urgency ?? 'UNKNOWN'} ·{' '}
                  {item.alert.certainty ?? 'UNKNOWN'}
                </dd>
              </div>
              <div>
                <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  Rule &amp; threshold
                </dt>
                <dd className="mt-0.5 font-mono text-[11px] text-slate-800">
                  {item.alert.rule_id} · v
                  {item.alert.threshold_version}
                </dd>
              </div>
            </dl>
            {Object.keys(item.alert.rule_facts ?? {}).length > 0 ? (
              <div className="rounded-md border border-slate-200 bg-white p-2.5">
                <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  Rule facts
                </p>
                <dl className="mt-1 grid gap-2 sm:grid-cols-2">
                  {Object.entries(item.alert.rule_facts).map(
                    ([key, value]) => (
                      <div key={key}>
                        <dt className="text-slate-500">{key}</dt>
                        <dd className="font-mono text-slate-900">
                          {typeof value === 'object' && value !== null
                            ? JSON.stringify(value)
                            : String(value ?? 'UNKNOWN')}
                        </dd>
                      </div>
                    ),
                  )}
                </dl>
              </div>
            ) : null}
            <div className="flex flex-wrap items-center gap-2">
              <Link
                to={`/r/${regionCode}/workspace?focus=${encodeURIComponent(
                  focusIdForInternalAlert(item.alert.id),
                )}`}
                className="inline-flex min-h-8 items-center gap-1.5 rounded-md bg-brand-700 px-3 text-xs font-medium text-white shadow-sm transition-colors hover:bg-brand-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
              >
                <TargetIcon />
                <span>Follow on map</span>
              </Link>
            </div>
          </div>
        ) : (
          (() => {
            const record =
              item.kind === 'warning' ? item.warning : item.event;
            const focusId =
              item.kind === 'warning'
                ? focusIdForWarning(record.id)
                : focusIdForOverlayEvent(record.id);
            const canFollowOnMap =
              item.kind === 'warning' || Boolean(record.area_geojson);
            return (
              <div className="space-y-3 text-xs">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">
                    {record.headline}
                  </h3>
                  <p className="mt-1 text-slate-700">
                    {record.description ?? 'Description UNKNOWN'}
                  </p>
                </div>
                <dl className="grid gap-2 rounded-md border border-slate-200 bg-slate-50/70 p-3 sm:grid-cols-2">
                  <div>
                    <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                      Status / severity
                    </dt>
                    <dd className="mt-0.5 font-medium text-slate-900">
                      {record.status} · {record.severity ?? 'UNKNOWN'}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                      Position
                    </dt>
                    <dd className="mt-0.5 text-slate-800">
                      {warningPositionLabel(record)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                      Urgency / certainty
                    </dt>
                    <dd className="mt-0.5 text-slate-800">
                      {record.urgency ?? 'UNKNOWN'} ·{' '}
                      {record.certainty ?? 'UNKNOWN'}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                      Provider &amp; version
                    </dt>
                    <dd className="mt-0.5 text-slate-800">
                      {record.source} · v{record.latest_version}
                    </dd>
                  </div>
                </dl>
                <div className="flex flex-wrap items-center gap-2">
                  {canFollowOnMap ? (
                    <Link
                      to={`/r/${regionCode}/workspace?focus=${encodeURIComponent(
                        focusId,
                      )}`}
                      className="inline-flex min-h-8 items-center gap-1.5 rounded-md bg-brand-700 px-3 text-xs font-medium text-white shadow-sm transition-colors hover:bg-brand-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                    >
                      <TargetIcon />
                      <span>Follow on map</span>
                    </Link>
                  ) : null}
                  {canWrite ? (
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      onClick={() => onOpenCase(record)}
                    >
                      Open case
                    </Button>
                  ) : (
                    <p className="text-[11px] leading-relaxed text-slate-600">
                      Open case is disabled: creation needs an operational
                      role and the CASE_OPEN grant. The server enforces
                      both.
                    </p>
                  )}
                </div>
              </div>
            );
          })()
        )}
      </Panel>
      {regionId && (item.kind === 'internal' || item.kind === 'warning') ? (
        <div className="mt-5">
          <AlertDetailPanel
            regionId={regionId}
            regionCode={regionCode}
            alertId={
              item.kind === 'internal' ? item.alert.id : item.warning.id
            }
            mode="LIVE"
            canCreate={canWrite}
            onClose={onClose}
          />
        </div>
      ) : null}
    </div>
  );
}
