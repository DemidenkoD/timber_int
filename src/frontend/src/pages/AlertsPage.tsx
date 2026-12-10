import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { CloseIcon, RefreshIcon, TargetIcon } from '@/components/ui/icons';
import {
  InternalAlertBadge,
  OfficialWarningBadge,
} from '@/components/ui/ModeBadges';
import {
  classifySeverity,
  compareSeverityDesc,
  groupBySeverity,
  SEVERITY_ORDER,
  SEVERITY_TIER_META,
  type SeverityClass,
} from '@/lib/severity';
import { cn } from '@/lib/cn';
import { PageHeader } from '@/components/ui/PageHeader';
import { Panel } from '@/components/ui/Panel';
import { HelpTip } from '@/components/ui/HelpTip';
import {
  EmptyState,
  LoadingState,
  UnknownState,
} from '@/components/states';
import type { DataStatus } from '@/components/states/data-status';
import {
  getRegionAlerts,
  getRegionWarnings,
  type AlertImpactTier,
  type InternalAlert,
  type OfficialWarning,
  type RegionAlertsResponse,
  type RegionWarningsResponse,
} from '@/lib/api';
import { useActiveRegion } from '@/state/region';
import { useAuth } from '@/state/auth';
import { useRegionRecord } from '@/shell/useRegionRecord';
import { normalizeFeedState, type FeedState } from '@/shell/feedStatus';
import { FeedStatusBadge } from '@/shell/components/FeedStatusBadge';
import { formatDateTime } from '@/lib/format';
import { impactTierTone } from '@/lib/formatLabels';
import { toFailure, type Loadable } from '@/lib/loadable';
import { formatPointLocation } from '@/map/features';
import { AlertDetailPanel } from '@/alerts/AlertDetailPanel';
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

const STATUS_ORDER = ['ACTIVE', 'UPDATED', 'CANCELLED', 'EXPIRED'] as const;
const DEFAULT_STATUSES = ['ACTIVE', 'UPDATED'];
const ALL_STATUSES: readonly string[] = STATUS_ORDER;

function statusesFromParams(params: URLSearchParams): string[] {
  const values = params
    .getAll('status')
    .filter((value) => ALL_STATUSES.includes(value));
  return values.length > 0 ? values : [...DEFAULT_STATUSES];
}

function coverageTone(
  state: FeedState,
): 'success' | 'warning' | 'danger' | 'neutral' {
  if (state === 'FRESH') return 'success';
  if (state === 'FAILED') return 'danger';
  if (state === 'STALE' || state === 'PARTIAL') return 'warning';
  return 'neutral';
}

function severityLabel(alert: InternalAlert): string {
  // Raw provider label when present; never a guessed classification.
  return alert.severity ?? 'UNKNOWN';
}

/**
 * A provider `Point` is a location, never an area. It must not be shown as
 * `AREA UNKNOWN`; only a warning with no geometry at all uses that label
 * (ADR-0018 §3.2, contract §4.1).
 */
function warningPositionLabel(warning: OfficialWarning): string {
  if (!warning.area_geojson) return 'AREA UNKNOWN';
  const point = formatPointLocation(warning.area_geojson);
  if (point) return `Point ${point} · no area drawn`;
  return 'Area geometry';
}

function matchesSearch(
  query: string,
  parts: ReadonlyArray<string | null | undefined>,
): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return parts.some((part) => (part ?? '').toLowerCase().includes(needle));
}

type RegionAlertRow = InternalAlert | OfficialWarning;

function derivedTier(row: RegionAlertRow): AlertImpactTier {
  if (row.impact_tier === 'IMPACTFUL' || row.impact_tier === 'ADVISORY') {
    return row.impact_tier;
  }
  return 'UNKNOWN';
}

function hazardClassLabel(row: RegionAlertRow): string {
  return row.hazard_class ?? 'UNKNOWN';
}

function isOverlayRow(row: RegionAlertRow): boolean {
  return 'category' in row && row.category === 'DISASTER_OVERLAY';
}

function isLiveStatus(row: RegionAlertRow): boolean {
  return row.status === 'ACTIVE' || row.status === 'UPDATED';
}

type HiddenCountsState =
  | { kind: 'loading' }
  | { kind: 'unavailable' }
  | {
      kind: 'ready';
      advisory: number;
      context: number;
      unknown: number;
    };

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
  const canCreateCase = canWrite;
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

  const hiddenCounts = useMemo((): HiddenCountsState => {
    if (
      alerts.kind === 'loading' ||
      alerts.kind === 'idle' ||
      warnings.kind === 'loading' ||
      warnings.kind === 'idle'
    ) {
      return { kind: 'loading' };
    }
    if (alerts.kind === 'error' || warnings.kind === 'error') {
      return { kind: 'unavailable' };
    }
    const counts = { advisory: 0, context: 0, unknown: 0 };
    for (const item of alerts.data.items) {
      if (!isLiveStatus(item)) continue;
      if (isOverlayRow(item)) {
        counts.context += 1;
      } else {
        const tier = derivedTier(item);
        if (tier === 'ADVISORY') counts.advisory += 1;
        if (tier === 'UNKNOWN') counts.unknown += 1;
      }
    }
    for (const item of warnings.data.warnings) {
      if (!isLiveStatus(item)) continue;
      if (isOverlayRow(item)) {
        counts.context += 1;
      } else {
        const tier = derivedTier(item);
        if (tier === 'ADVISORY') counts.advisory += 1;
        if (tier === 'UNKNOWN') counts.unknown += 1;
      }
    }
    // Unassigned overlay rows live only in the overlay population, never in
    // the list payloads. Count them as context; the label says this is over the
    // loaded rows and the workspace server figure is authoritative.
    counts.context += warnings.data.overlay?.events.length ?? 0;
    return { kind: 'ready', ...counts };
  }, [alerts, warnings]);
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

  const groupedAlerts = useMemo(
    () => groupBySeverity(filteredAlerts),
    [filteredAlerts],
  );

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

  const groupedWarnings = useMemo(
    () => groupBySeverity(filteredWarnings),
    [filteredWarnings],
  );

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

      <nav
        aria-label="Alert sections"
        className="mb-3 flex flex-wrap items-center justify-between gap-2 text-xs"
      >
        <div className="flex flex-wrap items-center gap-2">
          <a
            href="#internal-alerts"
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-1.5 font-medium text-slate-700 shadow-sm transition-colors hover:border-slate-300 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          >
            <span>Jump to internal alerts</span>
            {alerts.kind === 'loaded' ? (
              <span className="font-mono text-[11px] text-slate-500">
                ({filteredAlerts.length}
                {isFilteringLeads ? `/${alerts.data.items.length}` : ''})
              </span>
            ) : null}
          </a>
          <a
            href="#official-warnings"
            className="inline-flex items-center gap-1.5 rounded-md border border-amber-300 bg-amber-50/70 px-3 py-1.5 font-medium text-amber-950 shadow-sm transition-colors hover:bg-amber-100/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          >
            <span>Jump to official warnings</span>
            {warnings.kind === 'loaded' ? (
              <span className="font-mono text-[11px] text-amber-800">
                ({filteredWarnings.length}
                {isFilteringLeads ? `/${warnings.data.warnings.length}` : ''})
              </span>
            ) : null}
          </a>
        </div>
        <Button
          type="button"
          size="sm"
          variant="secondary"
          leadingIcon={<RefreshIcon />}
          isLoading={anyLoading}
          onClick={reloadAll}
        >
          Refresh feeds
        </Button>
      </nav>

      <section
        aria-label="Impact lens"
        className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200/90 bg-white px-3.5 py-2 text-xs shadow-panel"
      >
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={showAllTiers ? 'info' : 'neutral'}>
            {showAllTiers ? 'Showing all tiers' : 'Impactful only'}
          </Badge>
          <span className="text-slate-700" data-testid="alerts-hidden-counts">
            {hiddenCounts.kind === 'loading' ? (
              <>Hidden by the lens: … loading (no count is claimed).</>
            ) : hiddenCounts.kind === 'unavailable' ? (
              <>
                Hidden by the lens: UNKNOWN — a feed did not load. This is not an
                all-clear.
              </>
            ) : (
              <>
                Hidden by the lens over loaded rows: {hiddenCounts.advisory}{' '}
                advisory · {hiddenCounts.context} context ·{' '}
                {hiddenCounts.unknown} unknown. The workspace server hidden
                counts remain authoritative for the region.
              </>
            )}
          </span>
          <span className="text-slate-500">
            {hiddenCounts.kind === 'ready' && hiddenTotal === 0
              ? 'A quiet list is not an all-clear.'
              : 'This is never an all-clear.'}
          </span>
        </div>
        <button
          type="button"
          aria-pressed={showAllTiers}
          onClick={() => setShowAllTiers((current) => !current)}
          className="rounded text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
        >
          {showAllTiers ? 'Show impactful only' : 'Show all'}
        </button>
      </section>

      <section
        aria-label="Severity triage and search"
        className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200/90 bg-white px-3.5 py-2.5 shadow-panel"
      >
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by severity tier">
          <span className="mr-1 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Lead severity
          </span>
          <button
            type="button"
            aria-pressed={severityFilter === 'ALL'}
            onClick={() => setSeverityFilter('ALL')}
            className={cn(
              'inline-flex min-h-7 items-center gap-1 rounded-full border px-2.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600',
              severityFilter === 'ALL'
                ? 'border-ink bg-ink text-white'
                : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100',
            )}
          >
            <span>All tiers</span>
            <span className="font-mono text-[10px] opacity-80">
              ({totalLoadedLeads})
            </span>
          </button>
          {SEVERITY_ORDER.map((tier) => {
            const meta = SEVERITY_TIER_META[tier];
            const active = severityFilter === tier;
            return (
              <button
                key={tier}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  setSeverityFilter((current) =>
                    current === tier ? 'ALL' : tier,
                  )
                }
                className={cn(
                  'inline-flex min-h-7 items-center gap-1 rounded-full border px-2.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600',
                  active
                    ? 'border-brand-700 bg-brand-700 text-white'
                    : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50',
                )}
              >
                <span>{meta.label}</span>
                <span className="font-mono text-[10px] opacity-80">
                  ({severityCounts[tier]})
                </span>
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label
            htmlFor="alerts-search"
            className="text-[11px] font-semibold uppercase tracking-wide text-slate-500"
          >
            Search
          </label>
          <input
            id="alerts-search"
            type="search"
            value={searchQuery}
            onChange={(event) => setSearchQuery(event.target.value)}
            placeholder="Headline, type, point, source…"
            className="min-h-8 w-56 rounded-md border border-slate-300 bg-white px-2.5 text-xs text-slate-900 placeholder:text-slate-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          />
          {isFilteringLeads ? (
            <button
              type="button"
              onClick={() => {
                setSeverityFilter('ALL');
                setSearchQuery('');
              }}
              className="rounded text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            >
              Clear
            </button>
          ) : null}
        </div>
      </section>

      <div
        className={cn(
          selectedItem
            ? 'grid gap-5 xl:grid-cols-[minmax(0,1fr)_24rem] xl:items-start'
            : 'space-y-5',
        )}
      >
        {selectedItem ? (
          <div className="xl:sticky xl:top-4 xl:order-2">
            <Panel
              id="selected-alarm-detail"
              tone={selectedItem.kind === 'internal' ? 'default' : 'official'}
              title="Selected alarm details"
              description={
                selectedItem.kind === 'internal'
                  ? `Internal rule alert · ${selectedItem.alert.alert_type}`
                  : selectedItem.kind === 'overlay'
                    ? `Global disaster overlay · ${selectedItem.event.alert_type}`
                    : `Official warning · ${selectedItem.warning.alert_type}`
              }
              actions={
                <div className="flex items-center gap-2">
                  {selectedItem.kind === 'internal' ? (
                    <InternalAlertBadge />
                  ) : (
                    <OfficialWarningBadge />
                  )}
                  <button
                    type="button"
                    onClick={() => updateAlertParam(null)}
                    aria-label="Close alarm details"
                    className="rounded p-1 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                  >
                    <CloseIcon />
                  </button>
                </div>
              }
            >
              {selectedItem.kind === 'internal' ? (
                <div className="space-y-3 text-xs">
                  <div>
                    <h3 className="text-sm font-semibold text-slate-900">
                      {selectedItem.alert.headline}
                    </h3>
                    <p className="mt-1 text-slate-700">
                      {selectedItem.alert.description ?? 'Description UNKNOWN'}
                    </p>
                  </div>
                  <dl className="grid gap-2 rounded-md border border-slate-200 bg-slate-50/70 p-3 sm:grid-cols-2">
                    <div>
                      <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                        Status / severity
                      </dt>
                      <dd className="mt-0.5 font-medium text-slate-900">
                        {selectedItem.alert.status} · {severityLabel(selectedItem.alert)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                        Point
                      </dt>
                      <dd className="mt-0.5 font-medium text-slate-900">
                        {selectedItem.alert.point_name}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                        Urgency / certainty
                      </dt>
                      <dd className="mt-0.5 text-slate-800">
                        {selectedItem.alert.urgency ?? 'UNKNOWN'} ·{' '}
                        {selectedItem.alert.certainty ?? 'UNKNOWN'}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                        Rule &amp; threshold
                      </dt>
                      <dd className="mt-0.5 font-mono text-[11px] text-slate-800">
                        {selectedItem.alert.rule_id} · v
                        {selectedItem.alert.threshold_version}
                      </dd>
                    </div>
                  </dl>
                  {Object.keys(selectedItem.alert.rule_facts ?? {}).length > 0 ? (
                    <div className="rounded-md border border-slate-200 bg-white p-2.5">
                      <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                        Rule facts
                      </p>
                      <dl className="mt-1 grid gap-2 sm:grid-cols-2">
                        {Object.entries(selectedItem.alert.rule_facts).map(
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
                      to={`/r/${region.code}/workspace?focus=${encodeURIComponent(
                        focusIdForInternalAlert(selectedItem.alert.id),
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
                    selectedItem.kind === 'warning'
                      ? selectedItem.warning
                      : selectedItem.event;
                  const focusId =
                    selectedItem.kind === 'warning'
                      ? focusIdForWarning(record.id)
                      : focusIdForOverlayEvent(record.id);
                  const canFollowOnMap =
                    selectedItem.kind === 'warning' || Boolean(record.area_geojson);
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
                            to={`/r/${region.code}/workspace?focus=${encodeURIComponent(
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
                            onClick={() => setQuickOpen(eventFromWarning(record))}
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
            {regionState.kind === 'ready' &&
            (selectedItem.kind === 'internal' ||
              selectedItem.kind === 'warning') ? (
              <div className="mt-5">
                <AlertDetailPanel
                  regionId={regionState.record.id}
                  regionCode={region.code}
                  alertId={
                    selectedItem.kind === 'internal'
                      ? selectedItem.alert.id
                      : selectedItem.warning.id
                  }
                  mode="LIVE"
                  canCreate={canCreateCase}
                  onClose={() => updateAlertParam(null)}
                />
              </div>
            ) : null}
          </div>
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
                      onChange={() => toggleStatus(status)}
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
                onClick={retry}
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
                    ? `No active internal alerts for ${region.name}`
                    : `No internal alerts for ${region.name} in the selected statuses`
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
                  onClick={() => setShowAllTiers(true)}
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
                  onClick={() => {
                    setSeverityFilter('ALL');
                    setSearchQuery('');
                  }}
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
                    Internal rule alerts for {region.name}, ordered from highest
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
                                      updateAlertParam(isSelected ? null : alert.id)
                                    }
                                    className="rounded text-xs font-medium text-slate-700 underline underline-offset-4 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                                  >
                                    {isSelected ? 'Hide details' : 'Details'}
                                  </button>
                                  <Link
                                    to={`/r/${region.code}/workspace?focus=${encodeURIComponent(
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
                onClick={retry}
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
                        onClick={() => setShowAllTiers(true)}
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
                        onClick={() => {
                          setSeverityFilter('ALL');
                          setSearchQuery('');
                        }}
                      >
                        Clear filters
                      </Button>
                    }
                  />
                </div>
              ) : (
                <div
                  className="table-scroll mt-3"
                  role="region"
                  aria-label="Official warnings table"
                  tabIndex={0}
                >
                  <table className="w-full min-w-[900px] border-collapse text-left text-sm">
                    <caption className="sr-only">
                      Official warnings for {region.name}, ordered from highest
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
                                        updateAlertParam(
                                          isSelected ? null : warning.id,
                                        )
                                      }
                                      className="rounded text-xs font-medium text-slate-700 underline underline-offset-4 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                                    >
                                      {isSelected ? 'Hide details' : 'Details'}
                                    </button>
                                    <Link
                                      to={`/r/${region.code}/workspace?focus=${encodeURIComponent(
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
                                        onClick={() =>
                                          setQuickOpen(eventFromWarning(warning))
                                        }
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
              )}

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
                {warnings.data.overlay ? (
                  <>
                    <p className="mt-1 text-[11px] leading-relaxed text-slate-700">
                      <span className="font-medium">
                        {warnings.data.overlay.provider}
                      </span>{' '}
                      · {warnings.data.overlay.total} event(s) in this mode ·{' '}
                      {warnings.data.overlay.assigned_this_region} assigned to{' '}
                      {region.name} ·{' '}
                      {warnings.data.overlay.unassigned_placed} unassigned with
                      a location (shown as global markers) ·{' '}
                      {warnings.data.overlay.unassigned_unplaced} unassigned with
                      no location (count only; position UNKNOWN).
                      {warnings.data.overlay.events_truncated
                        ? ' The list below is truncated at the server cap; the counts still cover every event.'
                        : ''}
                    </p>
                    <p className="mt-1 text-[11px] leading-relaxed text-slate-600">
                      {warnings.data.overlay.note}
                    </p>

                    {sortedOverlayEvents.length > 0 ? (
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
                            {sortedOverlayEvents.map((overlayEvent) => {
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
                                        updateAlertParam(
                                          isSelected ? null : overlayEvent.id,
                                        )
                                      }
                                      className="rounded text-xs font-medium text-slate-700 underline underline-offset-4 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                                    >
                                      {isSelected ? 'Hide details' : 'Details'}
                                    </button>
                                    {overlayEvent.area_geojson ? (
                                      <Link
                                        to={`/r/${region.code}/workspace?focus=${encodeURIComponent(
                                          focusIdForOverlayEvent(
                                            overlayEvent.id,
                                          ),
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
                                        onClick={() =>
                                          setQuickOpen(
                                            eventFromWarning(overlayEvent),
                                          )
                                        }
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
            </>
          )}

          <p className="mt-3 text-[11px] leading-relaxed text-slate-500">
            Coverage gaps exist in every region. Missing, stale or failed
            official data is not an all-clear.
          </p>
        </Panel>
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
