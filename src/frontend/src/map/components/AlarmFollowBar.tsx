import {
  ChevronLeftIcon,
  ChevronRightIcon,
  RefreshIcon,
  TargetIcon,
} from '@/components/ui/icons';
import type { MapFeature } from '@/map/features';
import { groupBySeverity, SEVERITY_TIER_META } from '@/lib/severity';
import { cn } from '@/lib/cn';

interface AlarmFollowBarProps {
  alarms: readonly MapFeature[];
  selectedFeatureId: string | null;
  following: boolean;
  refreshing: boolean;
  hasRegionBounds: boolean;
  /** Merges the bar into a shared toolbar row on wide screens. */
  className?: string;
  onSelectAlarm: (featureId: string) => void;
  onStepAlarm: (delta: -1 | 1) => void;
  onToggleFollow: () => void;
  onRefreshNow: () => void;
  onFitRegion: () => void;
}

function alarmOptionLabel(feature: MapFeature): string {
  const prefix =
    feature.layer === 'internalAlerts'
      ? '[Internal]'
      : feature.isGlobalOverlay
        ? '[Overlay]'
        : '[Official]';
  return `${prefix} ${feature.name}`;
}

export function AlarmFollowBar({
  alarms,
  selectedFeatureId,
  following,
  refreshing,
  hasRegionBounds,
  className,
  onSelectAlarm,
  onStepAlarm,
  onToggleFollow,
  onRefreshNow,
  onFitRegion,
}: AlarmFollowBarProps) {
  const activeIndex = selectedFeatureId
    ? alarms.findIndex((item) => item.id === selectedFeatureId)
    : -1;
  const selectValue = activeIndex >= 0 ? selectedFeatureId ?? '' : '';
  const groupedAlarms = groupBySeverity(alarms);

  return (
    <div
      role="region"
      aria-label="Alarm follow controls"
      className={cn(
        'flex flex-wrap items-center justify-between gap-1.5',
        className,
      )}
    >
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
        <div className="inline-flex overflow-hidden rounded-md border border-slate-300 bg-white">
          <button
            type="button"
            aria-label="Previous alarm"
            disabled={alarms.length === 0}
            onClick={() => onStepAlarm(-1)}
            className="inline-flex min-h-8 items-center gap-1 px-2 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 disabled:cursor-not-allowed disabled:text-slate-400"
          >
            <ChevronLeftIcon />
            <span>Prev</span>
          </button>
          <button
            type="button"
            aria-label="Next alarm"
            disabled={alarms.length === 0}
            onClick={() => onStepAlarm(1)}
            className="inline-flex min-h-8 items-center gap-1 border-l border-slate-200 px-2 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 disabled:cursor-not-allowed disabled:text-slate-400"
          >
            <span>Next</span>
            <ChevronRightIcon />
          </button>
        </div>

        {alarms.length > 0 ? (
          <>
            <select
              aria-label="Jump to alarm"
              value={selectValue}
              onChange={(event) => {
                const nextId = event.target.value;
                if (nextId) onSelectAlarm(nextId);
              }}
              className="min-h-8 w-full min-w-0 max-w-[17rem] flex-1 rounded-md border border-slate-300 bg-white px-2 text-xs text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            >
              <option value="">
                Jump to alarm ({alarms.length} loaded)
              </option>
              {groupedAlarms.map((group) => {
                const meta = SEVERITY_TIER_META[group.tier];
                return (
                  <optgroup
                    key={group.tier}
                    label={`${meta.label} — ${meta.leadHint} (${group.items.length})`}
                  >
                    {group.items.map((alarm) => (
                      <option key={alarm.id} value={alarm.id}>
                        {alarmOptionLabel(alarm)}
                      </option>
                    ))}
                  </optgroup>
                );
              })}
            </select>
            {activeIndex >= 0 ? (
              <span className="font-mono text-[11px] text-slate-600">
                {activeIndex + 1}/{alarms.length}
              </span>
            ) : null}
          </>
        ) : (
          <span className="px-1 text-xs text-slate-600">
            No active alarms in this response.
          </span>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          aria-pressed={following}
          onClick={onToggleFollow}
          className={cn(
            'inline-flex min-h-8 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600',
            following
              ? 'border-emerald-700 bg-emerald-700 text-white hover:bg-emerald-800'
              : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50',
          )}
        >
          <TargetIcon />
          <span>{following ? 'Following · polls 60s' : 'Follow'}</span>
        </button>

        <button
          type="button"
          onClick={onRefreshNow}
          disabled={refreshing}
          aria-busy={refreshing || undefined}
          className="inline-flex min-h-8 items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 disabled:cursor-not-allowed disabled:text-slate-400"
        >
          <RefreshIcon className={refreshing ? 'animate-spin' : undefined} />
          <span>Refresh</span>
        </button>

        {hasRegionBounds ? (
          <button
            type="button"
            onClick={onFitRegion}
            className="inline-flex min-h-8 items-center rounded-md border border-slate-300 bg-white px-2.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          >
            Fit region
          </button>
        ) : null}
      </div>
    </div>
  );
}
