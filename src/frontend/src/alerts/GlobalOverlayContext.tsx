import { Link } from 'react-router-dom';
import { formatDateTime } from '@/lib/format';
import type { OfficialWarning, WarningOverlay } from '@/lib/api';
import { focusIdForOverlayEvent } from '@/map/focus';
import { warningPositionLabel, type SelectedAlertItem } from '@/alerts/alertsModel';

interface GlobalOverlayContextProps {
  overlay: WarningOverlay | null | undefined;
  events: OfficialWarning[];
  regionCode: string;
  regionName: string;
  selectedItem: SelectedAlertItem | null;
  canWrite: boolean;
  onToggleDetails: (eventId: string | null) => void;
  onOpenCase: (event: OfficialWarning) => void;
}

/**
 * The global disaster overlay is context only: it is never counted in national
 * coverage and never an automatic case trigger. A missing overlay block is
 * UNKNOWN, not "no global events".
 */
export function GlobalOverlayContext({
  overlay,
  events,
  regionCode,
  regionName,
  selectedItem,
  canWrite,
  onToggleDetails,
  onOpenCase,
}: GlobalOverlayContextProps) {
  return (
    <section
      aria-labelledby="overlay-context-heading"
      data-testid="alerts-overlay-context"
      className="mt-4 rounded-md border border-slate-300 bg-slate-50 px-3 py-2"
    >
      <h3
        id="overlay-context-heading"
        className="text-[11px] font-semibold uppercase tracking-wide text-slate-700"
      >
        Global disaster overlay — context, not national coverage
      </h3>
      {overlay ? (
        <>
          <p className="mt-1 text-[11px] leading-relaxed text-slate-700">
            <span className="font-medium">{overlay.provider}</span> ·{' '}
            {overlay.total} event(s) in this mode ·{' '}
            {overlay.assigned_this_region} assigned to {regionName} ·{' '}
            {overlay.unassigned_placed} unassigned with a location (shown as
            global markers) · {overlay.unassigned_unplaced} unassigned with no
            location (count only; position UNKNOWN).
            {overlay.events_truncated
              ? ' The list below is truncated at the server cap; the counts still cover every event.'
              : ''}
          </p>
          <p className="mt-1 text-[11px] leading-relaxed text-slate-600">
            {overlay.note}
          </p>

          {events.length > 0 ? (
            <div
              className="table-scroll mt-2"
              role="region"
              aria-label="Unassigned global overlay events table"
              tabIndex={0}
            >
              <table
                aria-label="Unassigned global overlay events"
                className="w-full min-w-[560px] border-collapse text-left text-xs"
              >
                <thead>
                  <tr className="border-b border-slate-200 text-[10px] uppercase tracking-wide text-slate-500">
                    <th scope="col" className="px-2 py-1.5 font-semibold">Event</th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">Severity</th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">Valid from</th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">Position</th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">Provider</th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {events.map((overlayEvent) => {
                    const isSelected =
                      selectedItem?.kind === 'overlay' &&
                      selectedItem.event.id === overlayEvent.id;
                    return (
                      <tr
                        key={overlayEvent.id}
                        data-overlay-event-id={overlayEvent.id}
                        className={
                          isSelected
                            ? 'border-b border-brand-200 bg-brand-50/70 align-top transition-colors'
                            : 'border-b border-slate-100 align-top transition-colors hover:bg-slate-50/80'
                        }
                      >
                        <td className="px-2 py-1.5 text-slate-800">
                          <span className="font-medium">
                            {overlayEvent.headline}
                          </span>
                          <span className="mt-0.5 block text-[10px] text-slate-500">
                            {overlayEvent.alert_type} · unassigned global
                            overlay · not a regional warning
                          </span>
                        </td>
                        <td className="px-2 py-1.5 text-slate-700">
                          {overlayEvent.severity ?? 'UNKNOWN'}
                        </td>
                        <td className="px-2 py-1.5 text-slate-700">
                          {formatDateTime(overlayEvent.valid_from)}
                        </td>
                        <td className="px-2 py-1.5 text-slate-700">
                          {warningPositionLabel(overlayEvent)}
                        </td>
                        <td className="px-2 py-1.5 text-slate-700">
                          {overlayEvent.source}
                          {overlayEvent.source_record_id ? (
                            <span className="mt-0.5 block font-mono text-[10px] text-slate-500">
                              {overlayEvent.source_record_id}
                            </span>
                          ) : null}
                        </td>
                        <td className="px-2 py-1.5">
                          <div className="flex flex-wrap items-center gap-2">
                            <button
                              type="button"
                              aria-expanded={isSelected}
                              aria-label={`View details for ${overlayEvent.headline}`}
                              onClick={() =>
                                onToggleDetails(
                                  isSelected ? null : overlayEvent.id,
                                )
                              }
                              className="rounded text-xs font-medium text-slate-700 underline underline-offset-4 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                            >
                              {isSelected ? 'Hide details' : 'Details'}
                            </button>
                            {overlayEvent.area_geojson ? (
                              <Link
                                to={`/r/${regionCode}/workspace?focus=${encodeURIComponent(
                                  focusIdForOverlayEvent(overlayEvent.id),
                                )}`}
                                aria-label={`Show ${overlayEvent.headline} on map`}
                                className="rounded text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                              >
                                Show on map
                              </Link>
                            ) : null}
                            {canWrite ? (
                              <button
                                type="button"
                                onClick={() => onOpenCase(overlayEvent)}
                                aria-label={`Open case from ${overlayEvent.headline}`}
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
              </table>
            </div>
          ) : (
            <p className="mt-2 text-[11px] leading-relaxed text-slate-600">
              No unassigned global overlay events are listed in this
              response. That describes this response only; it is not
              an all-clear.
            </p>
          )}

          <p className="mt-2 text-[10px] leading-relaxed text-slate-500">
            Overlay rows are never counted in this region&apos;s
            national coverage and are never an automatic case
            trigger. Opening a case is an explicit human action, and
            the event is linked as context only.
          </p>
        </>
      ) : (
        <p className="mt-1 text-[11px] leading-relaxed text-amber-900">
          Global overlay population UNKNOWN: the response has no
          overlay block. This is not a claim that no global events
          exist.
        </p>
      )}
    </section>
  );
}
