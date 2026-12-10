import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Button } from '@/components/ui/Button';
import { PageHeader } from '@/components/ui/PageHeader';
import {
  classifySeverity,
  compareSeverityDesc,
  type SeverityClass,
} from '@/lib/severity';
import { cn } from '@/lib/cn';
import type { DataStatus } from '@/components/states/data-status';
import {
  getRegionAlerts,
  getRegionWarnings,
  type RegionAlertsResponse,
  type RegionWarningsResponse,
} from '@/lib/api';
import { useActiveRegion } from '@/state/region';
import { useAuth } from '@/state/auth';
import { useRegionRecord } from '@/shell/useRegionRecord';
import { normalizeFeedState, type FeedState } from '@/shell/feedStatus';
import { toFailure, type Loadable } from '@/lib/loadable';
import {
  focusIdForInternalAlert,
  focusIdForOverlayEvent,
  focusIdForWarning,
} from '@/map/focus';
import {
  canQuickOpenUser,
  eventFromWarning,
  type QuickOpenEvent,
} from '@/alerts/quickOpen';
import { QuickOpenDialog } from '@/alerts/QuickOpenDialog';
import { AlertsFilterBar } from '@/alerts/AlertsFilterBar';
import { AlertsToolbar } from '@/alerts/AlertsToolbar';
import { InternalAlertsPanel } from '@/alerts/InternalAlertsPanel';
import { OfficialWarningsPanel } from '@/alerts/OfficialWarningsPanel';
import { SelectedAlarmPanel } from '@/alerts/SelectedAlarmPanel';
import {
  DEFAULT_STATUSES,
  STATUS_ORDER,
  derivedTier,
  hiddenCountsFrom,
  isLiveStatus,
  matchesSearch,
  statusesFromParams,
} from '@/alerts/alertsModel';

export function AlertsPage() {
  const { region } = useActiveRegion();
  const auth = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const selectedStatuses = statusesFromParams(searchParams);
  const statusKey = useMemo(
    () => STATUS_ORDER.filter((status) => selectedStatuses.includes(status)).join(','),
    [selectedStatuses],
  );

  const { state: regionState, reload: reloadRegion } = useRegionRecord(region.code);

  const [reloadKey, setReloadKey] = useState(0);
  const [alerts, setAlerts] = useState<Loadable<RegionAlertsResponse>>({
    kind: 'idle',
  });
  const [warnings, setWarnings] = useState<Loadable<RegionWarningsResponse>>({
    kind: 'idle',
  });
  const [quickOpen, setQuickOpen] = useState<QuickOpenEvent | null>(null);
  const canWrite = canQuickOpenUser(auth.user);
  const [showAllTiers, setShowAllTiers] = useState(false);

  const alertParam = searchParams.get('alert');
  const [selectedAlertId, setSelectedAlertId] = useState<string | null>(
    alertParam,
  );
  const [dismissedMissingAlert, setDismissedMissingAlert] = useState(false);
  const [severityFilter, setSeverityFilter] = useState<SeverityClass | 'ALL'>(
    'ALL',
  );
  const [searchQuery, setSearchQuery] = useState('');

  const reloadAll = () => setReloadKey((value) => value + 1);

  useEffect(() => {
    setSelectedAlertId(alertParam);
    setDismissedMissingAlert(false);
  }, [alertParam]);

  const updateAlertParam = useCallback(
    (nextId: string | null) => {
      setSelectedAlertId(nextId);
      setDismissedMissingAlert(false);
      const params = new URLSearchParams(searchParams);
      if (nextId) {
        params.set('alert', nextId);
      } else {
        params.delete('alert');
      }
      setSearchParams(params, { replace: true });
    },
    [searchParams, setSearchParams],
  );

  // The default filter is ACTIVE + UPDATED; persist it in the URL so the view
  // is deep-linkable and a reload cannot silently change the query.
  useEffect(() => {
    if (searchParams.getAll('status').length === 0) {
      const params = new URLSearchParams(searchParams);
      for (const status of DEFAULT_STATUSES) params.append('status', status);
      setSearchParams(params, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  useEffect(() => {
    if (regionState.kind === 'loading') {
      setAlerts({ kind: 'loading' });
      return;
    }
    if (regionState.kind !== 'ready') {
      const failure =
        regionState.kind === 'not-found'
          ? {
              message: `The region service did not return ${regionState.code}. Internal alerts are UNKNOWN.`,
            }
          : {
              message: `Region scope unavailable: ${regionState.message}`,
              requestId: regionState.requestId,
            };
      setAlerts({ kind: 'error', failure });
      return;
    }

    let cancelled = false;
    setAlerts({ kind: 'loading' });
    const statuses = statusKey.length > 0 ? statusKey.split(',') : DEFAULT_STATUSES;
    getRegionAlerts(
      regionState.record.id,
      { status: statuses.length > 0 ? statuses : [...DEFAULT_STATUSES] },
      'LIVE',
    )
      .then((response) => {
        if (!cancelled) setAlerts({ kind: 'loaded', data: response });
      })
      .catch((error: unknown) => {
        if (!cancelled) setAlerts({ kind: 'error', failure: toFailure(error) });
      });

    return () => {
      cancelled = true;
    };
  }, [regionState, statusKey, reloadKey]);

  useEffect(() => {
    if (regionState.kind === 'loading') {
      setWarnings({ kind: 'loading' });
      return;
    }
    if (regionState.kind !== 'ready') {
      const failure =
        regionState.kind === 'not-found'
          ? {
              message: `The region service did not return ${regionState.code}. Official warnings are UNKNOWN.`,
            }
          : {
              message: `Region scope unavailable: ${regionState.message}`,
              requestId: regionState.requestId,
            };
      setWarnings({ kind: 'error', failure });
      return;
    }

    let cancelled = false;
    setWarnings({ kind: 'loading' });
    getRegionWarnings(regionState.record.id, 'LIVE')
      .then((response) => {
        if (!cancelled) setWarnings({ kind: 'loaded', data: response });
      })
      .catch((error: unknown) => {
        if (!cancelled) setWarnings({ kind: 'error', failure: toFailure(error) });
      });

    return () => {
      cancelled = true;
    };
  }, [regionState, reloadKey]);

  const toggleStatus = (status: string) => {
    const next = selectedStatuses.includes(status)
      ? selectedStatuses.filter((value) => value !== status)
      : [...selectedStatuses, status];
    // Keep at least one status so the query never becomes an implicit "all".
    if (next.length === 0) return;
    const params = new URLSearchParams(searchParams);
    params.delete('status');
    for (const value of STATUS_ORDER) {
      if (next.includes(value)) params.append('status', value);
    }
    setSearchParams(params, { replace: true });
  };

  const retry = () => {
    if (regionState.kind !== 'ready') reloadRegion();
    reloadAll();
  };

  const clearFilters = () => {
    setSeverityFilter('ALL');
    setSearchQuery('');
  };

  const selectedItem = useMemo(() => {
    const key = selectedAlertId?.trim();
    if (!key) return null;

    if (alerts.kind === 'loaded') {
      const matchedAlert = alerts.data.items.find(
        (item) => item.id === key || focusIdForInternalAlert(item.id) === key,
      );
      if (matchedAlert) {
        return { kind: 'internal' as const, alert: matchedAlert };
      }
    }

    if (warnings.kind === 'loaded') {
      const matchedWarning = warnings.data.warnings.find(
        (item) => item.id === key || focusIdForWarning(item.id) === key,
      );
      if (matchedWarning) {
        return { kind: 'warning' as const, warning: matchedWarning };
      }

      const matchedOverlay = warnings.data.overlay?.events.find(
        (item) => item.id === key || focusIdForOverlayEvent(item.id) === key,
      );
      if (matchedOverlay) {
        return { kind: 'overlay' as const, event: matchedOverlay };
      }
    }

    return null;
  }, [selectedAlertId, alerts, warnings]);

  const missingDeepLinkedAlert =
    Boolean(alertParam) &&
    !dismissedMissingAlert &&
    selectedItem === null &&
    alerts.kind !== 'loading' &&
    alerts.kind !== 'idle' &&
    warnings.kind !== 'loading' &&
    warnings.kind !== 'idle';

  const coverageState: FeedState | null =
    warnings.kind === 'loaded'
      ? normalizeFeedState(warnings.data.coverage_state)
      : null;
  const coverageLabel = coverageState ?? 'UNKNOWN';

  const severityCounts = useMemo(() => {
    const counts: Record<SeverityClass, number> = {
      EXTREME: 0,
      HIGH: 0,
      MEDIUM: 0,
      LOW: 0,
      UNKNOWN: 0,
    };
    if (alerts.kind === 'loaded') {
      for (const item of alerts.data.items) {
        counts[classifySeverity(item.severity)] += 1;
      }
    }
    if (warnings.kind === 'loaded') {
      for (const item of warnings.data.warnings) {
        counts[classifySeverity(item.severity)] += 1;
      }
    }
    return counts;
  }, [alerts, warnings]);

  const totalLoadedLeads =
    (alerts.kind === 'loaded' ? alerts.data.items.length : 0) +
    (warnings.kind === 'loaded' ? warnings.data.warnings.length : 0);

  const hiddenCounts = hiddenCountsFrom(alerts, warnings);
  const hiddenTotal =
    hiddenCounts.kind === 'ready'
      ? hiddenCounts.advisory + hiddenCounts.context + hiddenCounts.unknown
      : null;
  const hiddenCountDescription =
    hiddenCounts.kind === 'ready'
      ? `${hiddenTotal} alert(s) are hidden by the IMPACTFUL lens (advisory, context or unknown). This is not an all-clear.`
      : hiddenCounts.kind === 'loading'
        ? 'The hidden count is still loading, so this is not an all-clear.'
        : 'The hidden count is UNKNOWN because a feed did not load. This is not an all-clear.';

  const filteredAlerts = useMemo(() => {
    if (alerts.kind !== 'loaded') return [];
    return alerts.data.items.filter((item) => {
      if (
        severityFilter !== 'ALL' &&
        classifySeverity(item.severity) !== severityFilter
      ) {
        return false;
      }
      if (
        !showAllTiers &&
        isLiveStatus(item) &&
        derivedTier(item) !== 'IMPACTFUL'
      ) {
        return false;
      }
      return matchesSearch(searchQuery, [
        item.headline,
        item.alert_type,
        item.point_name,
        item.provider,
        item.rule_id,
      ]);
    });
  }, [alerts, severityFilter, searchQuery, showAllTiers]);

  const filteredWarnings = useMemo(() => {
    if (warnings.kind !== 'loaded') return [];
    return warnings.data.warnings.filter((item) => {
      if (
        severityFilter !== 'ALL' &&
        classifySeverity(item.severity) !== severityFilter
      ) {
        return false;
      }
      if (
        !showAllTiers &&
        isLiveStatus(item) &&
        derivedTier(item) !== 'IMPACTFUL'
      ) {
        return false;
      }
      return matchesSearch(searchQuery, [
        item.headline,
        item.alert_type,
        item.source,
        item.source_record_id,
      ]);
    });
  }, [warnings, severityFilter, searchQuery, showAllTiers]);

  const sortedOverlayEvents = useMemo(() => {
    if (warnings.kind !== 'loaded' || !warnings.data.overlay) return [];
    return [...warnings.data.overlay.events]
      .filter((item) => {
        if (
          severityFilter !== 'ALL' &&
          classifySeverity(item.severity) !== severityFilter
        ) {
          return false;
        }
        return matchesSearch(searchQuery, [
          item.headline,
          item.alert_type,
          item.source,
          item.source_record_id,
        ]);
      })
      .sort(compareSeverityDesc);
  }, [warnings, severityFilter, searchQuery]);

  const isFilteringLeads =
    severityFilter !== 'ALL' || searchQuery.trim().length > 0;
  const anyLoading =
    alerts.kind === 'loading' || warnings.kind === 'loading';

  const headerStatus = (): DataStatus => {
    if (
      regionState.kind === 'error' ||
      alerts.kind === 'error' ||
      warnings.kind === 'error'
    ) {
      return 'ERROR';
    }
    if (
      regionState.kind !== 'ready' ||
      alerts.kind !== 'loaded' ||
      warnings.kind !== 'loaded'
    ) {
      return 'UNKNOWN';
    }
    const state = normalizeFeedState(warnings.data.coverage_state);
    if (state === 'UNKNOWN') return 'UNKNOWN';
    if (state === 'FAILED') return 'ERROR';
    if (state === 'STALE') return 'STALE';
    if (state === 'PARTIAL') return 'PARTIAL';
    // The internal-alert response has no freshness/coverage field, so this
    // combined header can never legitimately claim FRESH.
    return 'PARTIAL';
  };

  return (
    <>
      <PageHeader
        eyebrow="Alerts"
        title="Alerts & official warnings"
        help="Internal rule alerts and official provider warnings are shown in separate panels with their own source and freshness. An internal alert is never rendered as an official warning."
        region={region}
        status={headerStatus()}
      />

      <AlertsToolbar
        alerts={alerts}
        warnings={warnings}
        filteredAlertsCount={filteredAlerts.length}
        filteredWarningsCount={filteredWarnings.length}
        isFilteringLeads={isFilteringLeads}
        anyLoading={anyLoading}
        onRefresh={reloadAll}
      />

      <AlertsFilterBar
        showAllTiers={showAllTiers}
        onToggleShowAll={() => setShowAllTiers((current) => !current)}
        hiddenCounts={hiddenCounts}
        hiddenTotal={hiddenTotal}
        severityFilter={severityFilter}
        onSeverityFilterChange={setSeverityFilter}
        severityCounts={severityCounts}
        totalLoadedLeads={totalLoadedLeads}
        searchQuery={searchQuery}
        onSearchQueryChange={setSearchQuery}
        isFilteringLeads={isFilteringLeads}
        onClearFilters={clearFilters}
      />

      <div
        className={cn(
          selectedItem
            ? 'grid gap-5 xl:grid-cols-[minmax(0,1fr)_24rem] xl:items-start'
            : 'space-y-5',
        )}
      >
        {selectedItem ? (
          <SelectedAlarmPanel
            item={selectedItem}
            regionCode={region.code}
            regionId={regionState.kind === 'ready' ? regionState.record.id : null}
            canWrite={canWrite}
            onClose={() => updateAlertParam(null)}
            onOpenCase={(warning) => setQuickOpen(eventFromWarning(warning))}
          />
        ) : null}

        <div className={cn('min-w-0 space-y-5', selectedItem ? 'xl:order-1' : '')}>
          {missingDeepLinkedAlert ? (
            <div
              role="status"
              className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950"
            >
              <p>
                Linked item <span className="font-mono">{alertParam}</span> is not in
                the active/filtered rows for {region.name}. Try including
                CANCELLED or EXPIRED statuses or checking the map.
              </p>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => {
                  setDismissedMissingAlert(true);
                  updateAlertParam(null);
                }}
              >
                Dismiss
              </Button>
            </div>
          ) : null}

        <InternalAlertsPanel
          alerts={alerts}
          regionCode={region.code}
          regionName={region.name}
          selectedStatuses={selectedStatuses}
          onToggleStatus={toggleStatus}
          filteredAlerts={filteredAlerts}
          showAllTiers={showAllTiers}
          hiddenCountDescription={hiddenCountDescription}
          onShowAllTiers={() => setShowAllTiers(true)}
          onClearFilters={clearFilters}
          onRetry={retry}
          selectedItem={selectedItem}
          onToggleDetails={updateAlertParam}
        />

        <OfficialWarningsPanel
          warnings={warnings}
          regionCode={region.code}
          regionName={region.name}
          coverageLabel={coverageLabel}
          filteredWarnings={filteredWarnings}
          sortedOverlayEvents={sortedOverlayEvents}
          showAllTiers={showAllTiers}
          hiddenCountDescription={hiddenCountDescription}
          onShowAllTiers={() => setShowAllTiers(true)}
          onClearFilters={clearFilters}
          onRetry={retry}
          canWrite={canWrite}
          selectedItem={selectedItem}
          onToggleDetails={updateAlertParam}
          onOpenCase={(warning) => setQuickOpen(eventFromWarning(warning))}
        />
        </div>
      </div>

      {quickOpen ? (
        <QuickOpenDialog
          event={quickOpen}
          // AlertsPage reads the LIVE namespace only; the dialog itself
          // disables the action when a surface passes REPLAY.
          mode="LIVE"
          onClose={() => setQuickOpen(null)}
        />
      ) : null}
    </>
  );
}
