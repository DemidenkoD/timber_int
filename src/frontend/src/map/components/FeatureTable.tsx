import { formatProviderSource } from '@/lib/formatLabels';
import type { MapFeature } from '@/map/features';
import type { LayerVisibility } from '@/map/layers';
import { layerLabel, layerSymbol } from '@/map/layers';

interface FeatureTableProps {
  features: readonly MapFeature[];
  visibility: LayerVisibility;
  regionName: string;
  timeLabel: string;
  notes: readonly string[];
  selectedFeatureId?: string | null;
  onLocate?: (feature: MapFeature) => void;
  /**
   * Present only for roles that may create a case. The server still
   * authorizes every `POST /cases` (C-06); hiding the action is not security.
   */
  onQuickOpen?: (feature: MapFeature) => void;
}

/**
 * The accessible list alternative required by AC-20. It is generated from the
 * same feature list as the map and filtered by the same layer toggles, so a
 * map-only fact cannot exist.
 */
export function FeatureTable({
  features,
  visibility,
  regionName,
  timeLabel,
  notes,
  selectedFeatureId = null,
  onLocate,
  onQuickOpen,
}: FeatureTableProps) {
  const visible = features.filter((feature) => visibility[feature.layer]);
  const historicalVisible = visible.filter(
    (feature) => feature.layer === 'historicalCases',
  ).length;
  const hasActions = Boolean(onLocate || onQuickOpen);
  const columnCount = hasActions ? 8 : 7;

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
        <span>
          Forecast horizon: <span className="font-mono">{timeLabel}</span>
        </span>
        <span aria-hidden="true">·</span>
        <span>{visible.length} row(s) matching the visible layers</span>
      </div>

      {visibility.historicalCases ? (
        <p
          data-testid="historical-rows-note"
          role="status"
          className="mb-2 rounded-md border border-slate-300 bg-slate-50 px-3 py-2 text-[11px] leading-relaxed text-slate-700"
        >
          Historical layer ON — {historicalVisible} FAILED / CLOSED case
          record(s) are listed below as{' '}
          <span className="font-semibold">Historical — failed / closed</span>.
          They are never active cases and they never change the active-case
          counts. An empty historical list is not an all-clear for the read.
        </p>
      ) : null}

      {notes.length > 0 ? (
        <ul className="mb-3 space-y-1 rounded-md border border-amber-200 bg-amber-50/60 px-3 py-2 text-[11px] leading-relaxed text-amber-950">
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      ) : null}

      <div
        className="table-scroll border border-slate-200/80"
        role="region"
        aria-label="Map features table, scrollable"
        tabIndex={0}
      >
        <table
          aria-label={`Accessible list alternative for ${regionName}`}
          className="w-full min-w-[820px] border-collapse text-left text-sm"
        >
          <caption className="sr-only">
            Accessible list alternative for {regionName}, including the alert and
            case board for {regionName}. Rows match the visible map layers and
            update with every layer toggle, including the off-by-default
            Historical — failed / closed layer. Active cases are OPEN,
            IN_PROGRESS and IN_TRANSPORT; historical rows are FAILED or CLOSED
            and are labelled as such, never as active. Hazard rows are zones:
            provider area geometry or an approximate zone ring around a point,
            never a measured area. Case rows are points on the representative
            point, or a labelled centroid fallback when it is UNKNOWN. Missing
            sources are labelled UNKNOWN, STALE, PARTIAL or AREA UNKNOWN.
          </caption>
          <thead>
            <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
              <th scope="col" className="sticky-col px-2.5 py-2 font-semibold">
                Feature
              </th>
              <th scope="col" className="px-2.5 py-2 font-semibold">
                Type
              </th>
              <th scope="col" className="px-2.5 py-2 font-semibold">
                Time / validity
              </th>
              <th scope="col" className="px-2.5 py-2 font-semibold">
                Severity
              </th>
              <th scope="col" className="px-2.5 py-2 font-semibold">
                Source
              </th>
              <th scope="col" className="px-2.5 py-2 font-semibold">
                Freshness
              </th>
              <th scope="col" className="px-2.5 py-2 font-semibold">
                Priority / status
              </th>
              {hasActions ? (
                <th scope="col" className="px-2.5 py-2 font-semibold">
                  Actions
                </th>
              ) : null}
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 ? (
              <tr>
                <td colSpan={columnCount} className="px-2.5 py-4">
                  <p className="rounded-md border border-dashed border-slate-300 bg-slate-50/70 px-4 py-3 text-sm text-slate-700">
                    No features are available for the visible layers. A layer
                    whose source failed is labelled FAILED/UNKNOWN above; an
                    empty table is not an empty region.
                  </p>
                </td>
              </tr>
            ) : (
              visible.map((feature) => {
                const isSelected = selectedFeatureId === feature.id;
                const showLocate = Boolean(onLocate && feature.geometry);
                const showQuickOpen = Boolean(onQuickOpen && feature.alertId);
                return (
                  <tr
                    key={feature.id}
                    data-feature-id={feature.id}
                    data-layer={feature.layer}
                    className={
                      isSelected
                        ? 'border-b border-brand-200 bg-brand-50/70 align-top transition-colors'
                        : 'border-b border-slate-100 bg-white align-top transition-colors hover:bg-slate-50/80'
                    }
                  >
                    <td
                      className={`sticky-col max-w-[20rem] px-2.5 py-2 ${
                        isSelected ? 'bg-brand-50' : 'bg-white'
                      }`}
                    >
                      <span className="font-medium text-slate-900">
                        {feature.name}
                      </span>
                      {feature.note ? (
                        <span className="mt-0.5 block text-[11px] leading-snug text-slate-500">
                          {feature.note}
                        </span>
                      ) : null}
                    </td>
                    <td className="px-2.5 py-2 text-xs text-slate-700">
                      <span className="font-medium text-slate-800">
                        <span aria-hidden="true" className="mr-1 font-mono">
                          {layerSymbol(feature.layer)}
                        </span>
                        {layerLabel(feature.layer)}
                      </span>
                      <span className="mt-0.5 block text-[11px] text-slate-500">
                        {feature.kind}
                      </span>
                    </td>
                    <td className="px-2.5 py-2 text-xs text-slate-700">
                      {feature.time}
                    </td>
                    <td className="px-2.5 py-2 text-xs text-slate-700">
                      {feature.severity}
                    </td>
                    <td className="px-2.5 py-2 text-xs text-slate-700">
                      {formatProviderSource(feature.source)}
                    </td>
                    <td className="px-2.5 py-2 text-xs">
                      <span
                        className={
                          feature.freshness === 'FRESH'
                            ? 'inline-flex rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 ring-1 ring-emerald-200'
                            : feature.freshness === 'STALE' ||
                                feature.freshness === 'PARTIAL'
                              ? 'inline-flex rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800 ring-1 ring-amber-200'
                              : 'inline-flex rounded-full border border-dashed border-slate-300 bg-slate-50 px-2 py-0.5 text-[11px] font-semibold text-slate-600'
                        }
                      >
                        {feature.freshness}
                      </span>
                    </td>
                    <td className="px-2.5 py-2 text-xs text-slate-700">
                      {feature.priority ?? feature.status ?? '—'}
                    </td>
                    {hasActions ? (
                      <td className="px-2.5 py-2 text-xs">
                        {showLocate || showQuickOpen ? (
                          <div className="flex flex-wrap items-center gap-2">
                            {showLocate ? (
                              <button
                                type="button"
                                onClick={() => onLocate?.(feature)}
                                aria-label={`Locate ${feature.name} on map`}
                                className="rounded text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                              >
                                {isSelected ? 'Focused' : 'Locate'}
                              </button>
                            ) : null}
                            {showQuickOpen ? (
                              <button
                                type="button"
                                onClick={() => onQuickOpen?.(feature)}
                                aria-label={`Open case from ${feature.name}`}
                                className="rounded text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                              >
                                Open case
                              </button>
                            ) : null}
                          </div>
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
                      </td>
                    ) : null}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
