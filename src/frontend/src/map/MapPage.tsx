import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import 'maplibre-gl/dist/maplibre-gl.css';
import { PageHeader } from '@/components/ui/PageHeader';
import { HelpTip } from '@/components/ui/HelpTip';
import { ListIcon, MapIcon } from '@/components/ui/icons';
import {
  ErrorState,
  LoadingState,
  PartialState,
  UnknownState,
} from '@/components/states';
import type { DataStatus } from '@/components/states/data-status';
import {
  getOwmManifest,
  getRegionAlerts,
  getRegionCases,
  getRegionForecast,
  getRegionPoints,
  getRegionWarnings,
  type CaseRecord,
  type Mode,
  type MonitoringPoint,
  type OwmManifest,
  type OfficialWarning,
  type InternalAlert,
  type RegionAlertsResponse,
  type RegionWarningsResponse,
} from '@/lib/api';
import {
  getWorkspace,
  type WorkspaceResponse,
  type WorkspaceTier,
  type WorkspaceWindow,
} from '@/lib/apiWorkspace';
import { useActiveRegion } from '@/state/region';
import { useAuth } from '@/state/auth';
import { useSharedRegionFeeds } from '@/shell/RegionFeedsContext';
import { useRegionRecord } from '@/shell/useRegionRecord';
import { normalizeFeedState, type FeedState } from '@/shell/feedStatus';
import { conservativeWarningsState } from '@/components/layout/freshness';
import { toFailure, type Loadable } from '@/lib/loadable';
import { formatDateTime } from '@/lib/format';
import {
  canQuickOpenUser,
  eventFromFeature,
  type QuickOpenEvent,
} from '@/alerts/quickOpen';
import { QuickOpenDialog } from '@/alerts/QuickOpenDialog';
import {
  OPENFREEMAP_ATTRIBUTION,
  OPEN_METEO_ATTRIBUTION,
  MAP_CANVAS_HEIGHT,
} from '@/map/constants';
import {
  DEFAULT_LAYER_VISIBILITY,
  type LayerVisibility,
  type MapLayerId,
} from '@/map/layers';
import {
  APPROXIMATION_RING_RADIUS_KM,
  buildMapFeatures,
  groupFeatureCollections,
  type MapCaseInput,
} from '@/map/features';
import {
  cameraTargetForFeature,
  findFeatureByFocusParam,
  isAlarmFeature,
  type MapCameraTarget,
} from '@/map/focus';
import { compareSeverityDesc } from '@/lib/severity';
import {
  forecastForPoint,
  normalizeForecast,
  type ForecastDataState,
  type ForecastEnvelope,
} from '@/map/forecast';
import { MapCanvas, type MapCanvasStatus } from '@/map/MapCanvas';
import { requestOverlayManifestRefresh } from '@/map/overlayLifecycle';
import type { OverlayRenderConfig } from '@/map/sync';
import { overlayTileUrls } from '@/map/sync';
import { AlarmFollowBar } from '@/map/components/AlarmFollowBar';
import {
  FeatureInspector,
  type CaseInspectorRecord,
} from '@/map/components/FeatureInspector';
import {
  WorkspaceLegend,
  type LayerStatus,
} from '@/map/components/WorkspaceLegend';
import { OverlayControls } from '@/map/components/OverlayControls';
import { FeatureTable } from '@/map/components/FeatureTable';
import { AcquisitionBar } from '@/map/components/AcquisitionBar';
import { WorkspaceCounts } from '@/map/components/WorkspaceCounts';
import { WorkspaceBoard } from '@/map/components/WorkspaceBoard';
import { CreateCaseDialog } from '@/cases/CreateCaseDialog';

const WORKSPACE_WINDOW_VALUES: readonly WorkspaceWindow[] = [
  'now',
  'next_24h',
  'next_72h',
  'all',
];

/**
 * D-91/AC-31: the default case layer is non-terminal only. The server already
 * filters `open_cases` and the active case list, but the client refuses to draw
 * a terminal row as active if one ever reaches this merge.
 */
const ACTIVE_CASE_STATUSES: ReadonlySet<string> = new Set([
  'OPEN',
  'IN_PROGRESS',
  'IN_TRANSPORT',
]);

function parseWorkspaceWindow(raw: string | null): WorkspaceWindow {
  if (raw && (WORKSPACE_WINDOW_VALUES as readonly string[]).includes(raw)) {
    return raw as WorkspaceWindow;
  }
  return 'now';
}

function failureNote(loadable: Loadable<unknown>, label: string): string {
  if (loadable.kind === 'error') {
    if (loadable.failure.status === 404) {
      return `${label}: the endpoint is not available in this build (404). State is UNKNOWN, not empty.`;
    }
    return `${label}: FAILED — ${loadable.failure.message}`;
  }
  if (loadable.kind === 'loading' || loadable.kind === 'idle') {
    return `${label}: loading; state is UNKNOWN until the response arrives.`;
  }
  return `${label}: request completed.`;
}

export function MapPage() {
  const { region } = useActiveRegion();
  const auth = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const mode: Mode = searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
  const workspaceWindow = parseWorkspaceWindow(searchParams.get('window'));
  const workspaceAsOf = searchParams.get('as_of');

  const sharedFeeds = useSharedRegionFeeds();
  const useShared =
    sharedFeeds !== null &&
    sharedFeeds.regionCode === region.code &&
    sharedFeeds.mode === mode;
  const refreshSharedFeeds = sharedFeeds?.refreshFeeds;
  const refreshSharedManifest = sharedFeeds?.refreshManifest;

  const { state: regionState, reload: reloadRegion } = useRegionRecord(
    region.code,
    mode,
  );
  const regionRecord = regionState.kind === 'ready' ? regionState.record : null;
  const regionId = regionRecord?.id ?? null;

  const [reloadKey, setReloadKey] = useState(0);
  const [localPoints, setLocalPoints] = useState<Loadable<MonitoringPoint[]>>({
    kind: 'idle',
  });
  const [alerts, setAlerts] = useState<Loadable<RegionAlertsResponse>>({
    kind: 'idle',
  });
  const [localWarnings, setLocalWarnings] =
    useState<Loadable<RegionWarningsResponse>>({
      kind: 'idle',
    });
  const [cases, setCases] = useState<Loadable<CaseRecord[]>>({ kind: 'idle' });
  // D-96: the FAILED + CLOSED layer is off by default. `idle` means it has not
  // been read at all; the fetch effect below never runs while the toggle is off.
  const [historicalCases, setHistoricalCases] = useState<Loadable<CaseRecord[]>>(
    { kind: 'idle' },
  );
  const [historicalRetryKey, setHistoricalRetryKey] = useState(0);
  const [forecast, setForecast] = useState<Loadable<ForecastEnvelope>>({
    kind: 'idle',
  });
  const [localManifest, setLocalManifest] = useState<Loadable<OwmManifest>>({
    kind: 'idle',
  });
  const [workspace, setWorkspace] = useState<Loadable<WorkspaceResponse>>({
    kind: 'idle',
  });
  const [lensTier, setLensTier] = useState<WorkspaceTier>('IMPACTFUL');
  const [createCaseOpen, setCreateCaseOpen] = useState(false);

  const points = useShared ? sharedFeeds.points : localPoints;
  const warnings = useShared ? sharedFeeds.warnings : localWarnings;
  const manifest = useShared ? sharedFeeds.manifest : localManifest;

  const [visibility, setVisibility] = useState<LayerVisibility>({
    ...DEFAULT_LAYER_VISIBILITY,
  });
  const [overlayEnabled, setOverlayEnabled] = useState(false);
  const [overlayLayer, setOverlayLayer] = useState('precipitation_new');
  const [overlayOpacity, setOverlayOpacity] = useState(60);
  const [mapStatus, setMapStatus] = useState<{
    status: MapCanvasStatus;
    note?: string;
  }>({ status: 'LOADING' });
  const [mapKey, setMapKey] = useState(0);
  const [view, setView] = useState<'map' | 'list'>('map');
  const [overlayOpen, setOverlayOpen] = useState(false);
  const [overlayRuntimeError, setOverlayRuntimeError] = useState<string | null>(
    null,
  );
  const [quickOpen, setQuickOpen] = useState<QuickOpenEvent | null>(null);
  const canWrite = canQuickOpenUser(auth.user);
  const canCreateCase = canWrite && mode === 'LIVE';

  const focusParam = searchParams.get('focus');
  const [selectedFeatureId, setSelectedFeatureId] = useState<string | null>(
    focusParam,
  );
  const [hoveredFeatureId, setHoveredFeatureId] = useState<string | null>(null);
  const [focusTarget, setFocusTarget] = useState<MapCameraTarget | null>(null);
  const [focusToken, setFocusToken] = useState(0);
  const [fitBump, setFitBump] = useState(0);
  const [following, setFollowing] = useState(false);
  const [followNotice, setFollowNotice] = useState<string | null>(null);
  const [backgroundRefreshing, setBackgroundRefreshing] = useState(false);
  const loadedRegionIdRef = useRef<string | null>(null);
  const autoFocusedParamRef = useRef<string | null>(null);
  const prevRegionCodeRef = useRef(region.code);
  const followedSnapshotRef = useRef<{
    id: string;
    name: string;
    status?: string;
    latestVersion?: number;
    geometryJson: string;
  } | null>(null);

  const reloadAll = useCallback(() => {
    if (useShared) {
      refreshSharedFeeds?.({ background: true });
    }
    setReloadKey((value) => value + 1);
  }, [useShared, refreshSharedFeeds]);

  useEffect(() => {
    let cancelled = false;

    if (regionState.kind === 'loading') {
      loadedRegionIdRef.current = null;
      setBackgroundRefreshing(false);
      if (!useShared) {
        setLocalPoints({ kind: 'loading' });
        setLocalWarnings({ kind: 'loading' });
      }
      setAlerts({ kind: 'loading' });
      setCases({ kind: 'loading' });
      setHistoricalCases({ kind: 'idle' });
      return undefined;
    }
    if (regionState.kind !== 'ready') {
      loadedRegionIdRef.current = null;
      setBackgroundRefreshing(false);
      const failure =
        regionState.kind === 'not-found'
          ? {
              message: `The region service did not return ${regionState.code}. No map data is shown.`,
            }
          : {
              message: `Region scope unavailable: ${regionState.message}`,
              requestId: regionState.requestId,
            };
      if (!useShared) {
        setLocalPoints({ kind: 'error', failure });
        setLocalWarnings({ kind: 'error', failure });
      }
      setAlerts({ kind: 'error', failure });
      setCases({ kind: 'error', failure });
      setHistoricalCases({ kind: 'idle' });
      return undefined;
    }

    const id = regionState.record.id;
    const isBackgroundRefresh = loadedRegionIdRef.current === id;
    loadedRegionIdRef.current = id;

    if (isBackgroundRefresh) {
      setBackgroundRefreshing(true);
    } else {
      setBackgroundRefreshing(false);
      if (!useShared) {
        setLocalPoints({ kind: 'loading' });
        setLocalWarnings({ kind: 'loading' });
      }
      setAlerts({ kind: 'loading' });
      setCases({ kind: 'loading' });
    }

    let pendingCount = useShared ? 2 : 4;
    const finishOne = () => {
      pendingCount -= 1;
      if (!cancelled && pendingCount <= 0) {
        setBackgroundRefreshing(false);
      }
    };

    if (!useShared) {
      getRegionPoints(id, mode)
        .then((data) => {
          if (!cancelled) setLocalPoints({ kind: 'loaded', data });
        })
        .catch((error: unknown) => {
          if (!cancelled) {
            setLocalPoints({ kind: 'error', failure: toFailure(error) });
          }
        })
        .finally(finishOne);

      getRegionWarnings(id, mode)
        .then((data) => {
          if (!cancelled) setLocalWarnings({ kind: 'loaded', data });
        })
        .catch((error: unknown) => {
          if (!cancelled) {
            setLocalWarnings({ kind: 'error', failure: toFailure(error) });
          }
        })
        .finally(finishOne);
    }

    getRegionAlerts(id, { status: ['ACTIVE', 'UPDATED'] }, mode)
      .then((data) => {
        if (!cancelled) setAlerts({ kind: 'loaded', data });
      })
      .catch((error: unknown) => {
        if (!cancelled) setAlerts({ kind: 'error', failure: toFailure(error) });
      })
      .finally(finishOne);

    getRegionCases(id, {
      status: ['OPEN', 'IN_PROGRESS', 'IN_TRANSPORT'],
      mode,
    })
      .then((response) => {
        if (!cancelled) setCases({ kind: 'loaded', data: response.items });
      })
      .catch((error: unknown) => {
        if (!cancelled) setCases({ kind: 'error', failure: toFailure(error) });
      })
      .finally(finishOne);

    return () => {
      cancelled = true;
    };
  }, [regionState, mode, reloadKey, useShared]);

  // The workspace projection is the alert-first lens (D-61/D-66). Changing the
  // window/lens re-queries only this projection; the point/forecast feeds below
  // are unaffected.
  useEffect(() => {
    if (!regionId) {
      setWorkspace({ kind: 'idle' });
      return undefined;
    }
    let cancelled = false;
    setWorkspace({ kind: 'loading' });
    getWorkspace(regionId, {
      window: workspaceWindow,
      tier: lensTier,
      asOf: workspaceAsOf,
      mode,
    })
      .then((data) => {
        if (!cancelled) setWorkspace({ kind: 'loaded', data });
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setWorkspace({ kind: 'error', failure: toFailure(error) });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [regionId, workspaceWindow, lensTier, workspaceAsOf, mode, reloadKey]);

  // D-96: the historical layer is read only after an explicit toggle-on. While
  // it is off this effect does nothing, so no FAILED/CLOSED request is sent.
  // Toggling off clears the rows; a retry re-runs the read without touching the
  // active-case feed or the warning layers.
  const historicalLayerOn = visibility.historicalCases;
  useEffect(() => {
    if (!historicalLayerOn) {
      setHistoricalCases({ kind: 'idle' });
      return undefined;
    }
    if (!regionId) {
      setHistoricalCases({ kind: 'idle' });
      return undefined;
    }
    let cancelled = false;
    setHistoricalCases({ kind: 'loading' });
    getRegionCases(regionId, { status: ['FAILED', 'CLOSED'], mode })
      .then((response) => {
        if (cancelled) return;
        // Defence in depth: the layer draws terminal rows only, even when the
        // server ignores the repeated status filter.
        setHistoricalCases({
          kind: 'loaded',
          data: response.items.filter(
            (record) => record.status === 'FAILED' || record.status === 'CLOSED',
          ),
        });
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setHistoricalCases({ kind: 'error', failure: toFailure(error) });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [historicalLayerOn, regionId, mode, reloadKey, historicalRetryKey]);

  useEffect(() => {
    if (!regionId) {
      setForecast({ kind: 'idle' });
      return undefined;
    }
    let cancelled = false;
    setForecast({ kind: 'loading' });
    // D-78: the workspace has no forecast-horizon selector. It reads the
    // current server horizon; `/forecast?at=` itself is unchanged.
    getRegionForecast(regionId, 'now', mode)
      .then((payload) => {
        if (!cancelled) {
          setForecast({ kind: 'loaded', data: normalizeForecast(payload) });
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) setForecast({ kind: 'error', failure: toFailure(error) });
      });
    return () => {
      cancelled = true;
    };
  }, [regionId, mode, reloadKey]);

  useEffect(() => {
    if (useShared) return undefined;
    let cancelled = false;
    setLocalManifest({ kind: 'loading' });
    getOwmManifest()
      .then((data) => {
        if (!cancelled) setLocalManifest({ kind: 'loaded', data });
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setLocalManifest({ kind: 'error', failure: toFailure(error) });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey, useShared]);

  useEffect(() => {
    // Tile health only moves from UNKNOWN after MapLibre requests proxied tiles.
    // Re-read the manifest after the overlay is enabled (and once more a few
    // seconds later) so the badge cannot stay on the pre-enable snapshot.
    if (!overlayEnabled) return undefined;
    let cancelled = false;

    const refresh = () => {
      if (useShared) {
        void refreshSharedManifest?.();
        return;
      }
      requestOverlayManifestRefresh();
      getOwmManifest()
        .then((data) => {
          if (!cancelled) setLocalManifest({ kind: 'loaded', data });
        })
        .catch(() => {
          // A failed health re-read must not hide a working overlay. The previous
          // manifest remains; the overlay runtime error path handles tile errors.
        });
    };

    refresh();
    const timer = window.setTimeout(refresh, 4000);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [overlayEnabled, useShared, refreshSharedManifest]);

  useEffect(() => {
    if (manifest.kind !== 'loaded') return;
    const available = manifest.data.layers;
    if (available.length > 0 && !available.includes(overlayLayer)) {
      setOverlayLayer(available[0]!);
    }
  }, [manifest, overlayLayer]);

  const workspaceData = workspace.kind === 'loaded' ? workspace.data : null;
  const workspaceAlertIds = useMemo(() => {
    if (!workspaceData) return null;
    return new Set(workspaceData.impactful_alerts.map((alert) => alert.id));
  }, [workspaceData]);


  const lensedAlerts = useMemo((): InternalAlert[] | null => {
    if (alerts.kind !== 'loaded') return null;
    if (!workspaceAlertIds) return alerts.data.items;
    return alerts.data.items.filter((alert) => workspaceAlertIds.has(alert.id));
  }, [alerts, workspaceAlertIds]);

  const lensedWarnings = useMemo((): OfficialWarning[] | null => {
    if (warnings.kind !== 'loaded') return null;
    if (!workspaceAlertIds) return warnings.data.warnings;
    return warnings.data.warnings.filter((warning) =>
      workspaceAlertIds.has(warning.id),
    );
  }, [warnings, workspaceAlertIds]);

  // Active cases are the default layer. The fuller case list (fetched with the
  // three non-terminal statuses) carries the D-95 representative point; the
  // workspace rows carry no point, so the two are merged by case id. When the
  // case-list read fails, the workspace rows still draw — at the labelled
  // centroid fallback — and the failure is stated rather than read as "no
  // point" (D-95, AC-31).
  const activeCaseRows = useMemo((): MapCaseInput[] | null => {
    const listRows = cases.kind === 'loaded' ? cases.data : null;
    const workspaceCases = workspaceData?.open_cases ?? null;
    if (workspaceCases === null) {
      return (
        listRows?.filter((row) => ACTIVE_CASE_STATUSES.has(row.status)) ?? null
      );
    }
    const byId = new Map((listRows ?? []).map((row) => [row.id, row]));
    return workspaceCases
      .map((row) => {
        const listRow = byId.get(row.id);
        return {
          id: row.id,
          reference: listRow?.reference ?? row.reference,
          status: listRow?.status ?? row.status,
          outcome: listRow?.outcome ?? row.outcome,
          priority_score:
            listRow?.priority_score ?? row.priority_score ?? Number.NaN,
          // The list row (when present) is authoritative, including a null
          // point. Only a failed/absent list read falls back to the workspace
          // point.
          point: listRow ? (listRow.point ?? null) : (row.point ?? null),
          priority_components: listRow?.priority_components ?? null,
          human_severity_override: listRow?.human_severity_override ?? null,
          created_at: listRow?.created_at ?? null,
        };
      })
      .filter((row) => ACTIVE_CASE_STATUSES.has(row.status));
  }, [cases, workspaceData]);

  const casePointState: 'LOADED' | 'LOADING' | 'FAILED' =
    cases.kind === 'loaded'
      ? 'LOADED'
      : cases.kind === 'error'
        ? 'FAILED'
        : 'LOADING';

  // D-96: historical features exist only while the toggle is on and the read
  // has succeeded. Off, loading and failed all draw nothing, and the legend
  // states which of those it is — never an empty all-clear.
  const historicalCaseRows = useMemo((): MapCaseInput[] | null => {
    if (!historicalLayerOn || historicalCases.kind !== 'loaded') return null;
    // A case is drawn in exactly one layer (AC-31): if a status changed between
    // the two reads and the id appears in both, the active layer wins.
    const activeIds = new Set((activeCaseRows ?? []).map((row) => row.id));
    return historicalCases.data.filter((row) => !activeIds.has(row.id));
  }, [historicalLayerOn, historicalCases, activeCaseRows]);

  const lensedOverlayEvents = useMemo((): OfficialWarning[] | null => {
    if (warnings.kind !== 'loaded') return null;
    const events = warnings.data.overlay?.events ?? null;
    if (!workspaceData) return events;
    // Overlay rows are context only. The default lens does not draw them; the
    // "Show all" control reveals them together with advisory/context alerts.
    return lensTier === 'ALL' ? events : [];
  }, [warnings, workspaceData, lensTier]);

  const features = useMemo(
    () =>
      buildMapFeatures({
        region: regionRecord,
        points: points.kind === 'loaded' ? points.data : null,
        warnings: lensedWarnings,
        overlayEvents: lensedOverlayEvents,
        alerts: lensedAlerts,
        cases: activeCaseRows,
        historicalCases: historicalCaseRows,
        casePointState,
      }),
    [
      regionRecord,
      points,
      lensedWarnings,
      lensedOverlayEvents,
      lensedAlerts,
      activeCaseRows,
      historicalCaseRows,
      casePointState,
    ],
  );

  const selectedFeature = useMemo(() => {
    if (!selectedFeatureId) return null;
    return findFeatureByFocusParam(features, selectedFeatureId);
  }, [features, selectedFeatureId]);

  const collections = useMemo(
    () => groupFeatureCollections(features, selectedFeature?.id ?? null),
    [features, selectedFeature],
  );

  const alarmFeatures = useMemo(
    () =>
      features
        .filter((feature) => isAlarmFeature(feature))
        .sort(compareSeverityDesc),
    [features],
  );

  const hoveredFeature = useMemo(
    () =>
      hoveredFeatureId
        ? (features.find((feature) => feature.id === hoveredFeatureId) ?? null)
        : null,
    [features, hoveredFeatureId],
  );

  const updateFocusSearchParam = useCallback(
    (nextId: string | null) => {
      const params = new URLSearchParams(searchParams);
      if (nextId) {
        params.set('focus', nextId);
      } else {
        params.delete('focus');
      }
      setSearchParams(params, { replace: true });
    },
    [searchParams, setSearchParams],
  );

  useEffect(() => {
    if (prevRegionCodeRef.current === region.code) return;
    prevRegionCodeRef.current = region.code;
    autoFocusedParamRef.current = null;
    followedSnapshotRef.current = null;
    setFollowing(false);
    setFollowNotice(null);
    setHoveredFeatureId(null);
    setFocusTarget(null);
    setSelectedFeatureId(focusParam);
  }, [region.code, focusParam]);

  useEffect(() => {
    if (focusParam && focusParam !== selectedFeatureId) {
      setSelectedFeatureId(focusParam);
      autoFocusedParamRef.current = null;
    } else if (!focusParam && selectedFeatureId && !following) {
      // Keep selection in sync when user navigates back cleanly.
    }
  }, [focusParam, selectedFeatureId, following]);

  const bounds = useMemo((): [[number, number], [number, number]] | null => {
    const bbox = regionRecord?.bbox;
    if (!bbox || bbox.length !== 4) return null;
    const [west, south, east, north] = bbox;
    if (
      ![west, south, east, north].every(
        (value) => typeof value === 'number' && Number.isFinite(value),
      )
    ) {
      return null;
    }
    return [
      [west!, south!],
      [east!, north!],
    ];
  }, [regionRecord]);

  const manifestData = manifest.kind === 'loaded' ? manifest.data : null;
  const overlayProviderUsable =
    manifestData !== null &&
    manifestData.health.configured &&
    manifestData.health.state !== 'FAILED';

  useEffect(() => {
    if (!overlayProviderUsable && overlayEnabled) setOverlayEnabled(false);
  }, [overlayProviderUsable, overlayEnabled]);

  useEffect(() => {
    // A failed internal-alert feed leaves the toggle disabled and unchecked. The
    // layer row still explains FAILED/UNKNOWN; it is never silently removed.
    if (alerts.kind === 'error') {
      setVisibility((current) =>
        current.internalAlerts
          ? { ...current, internalAlerts: false }
          : current,
      );
    }
  }, [alerts.kind]);

  const overlayConfig: OverlayRenderConfig | null =
    manifestData && overlayProviderUsable
      ? {
          layer: overlayLayer,
          tiles: overlayTileUrls(
            manifestData.tile_url_template,
            overlayLayer,
          ),
          tileSize: manifestData.tile_size,
          minZoom: manifestData.min_zoom,
          maxZoom: manifestData.max_zoom,
          attribution: manifestData.attribution,
          opacity: overlayOpacity / 100,
          enabled: overlayEnabled,
          revision: `${overlayLayer}|${manifestData.tile_url_template}|${manifestData.min_zoom}-${manifestData.max_zoom}`,
        }
      : null;

  const forecastEnvelope = forecast.kind === 'loaded' ? forecast.data : null;
  // A response with no `points` is malformed: every active point must be
  // present. Show UNKNOWN rather than "0 of 0" or a server PRESENT label.
  const forecastHasPoints =
    forecastEnvelope !== null && forecastEnvelope.points.length > 0;
  const forecastFeedState: FeedState =
    forecastEnvelope === null
      ? forecast.kind === 'error'
        ? 'FAILED'
        : 'UNKNOWN'
      : forecastHasPoints
        ? forecastEnvelope.freshness
        : 'UNKNOWN';
  const forecastDataState: ForecastDataState =
    forecastEnvelope === null
      ? 'UNKNOWN'
      : forecastHasPoints
        ? forecastEnvelope.dataState
        : 'UNKNOWN';

  const layerStatuses: Record<MapLayerId, LayerStatus> = {
    officialWarnings: {
      state:
        warnings.kind === 'loaded'
          ? conservativeWarningsState(
              normalizeFeedState(warnings.data.coverage_state),
              warnings.data.gaps.length,
            )
          : warnings.kind === 'error'
            ? 'FAILED'
            : 'UNKNOWN',
      count:
        warnings.kind === 'loaded'
          ? features.filter((feature) => feature.layer === 'officialWarnings').length
          : null,
      note:
        warnings.kind === 'loaded'
          ? `${warnings.data.coverage_banner} ${warnings.data.gaps.length} coverage gap(s) listed.`
          : failureNote(warnings, 'Official warnings'),
    },
    internalAlerts: {
      state:
        alerts.kind === 'loaded'
          ? // The endpoint publishes no freshness/coverage field. A successful
            // read is not FRESH; UNKNOWN with generated_at shown is honest.
            'UNKNOWN'
          : alerts.kind === 'error'
            ? 'FAILED'
            : 'UNKNOWN',
      count:
        alerts.kind === 'loaded'
          ? features.filter((feature) => feature.layer === 'internalAlerts').length
          : null,
      note:
        alerts.kind === 'loaded'
          ? `${alerts.data.items.length} active/updated internal alert(s), response generated ${formatDateTime(
              alerts.data.generated_at,
            )}. The endpoint publishes no freshness field; absence of alerts is not evidence of safe conditions.`
          : alerts.kind === 'error'
            ? failureNote(alerts, 'Internal alerts')
            : 'Internal alerts are loading; the layer is UNKNOWN until the response arrives.',
      disabled: alerts.kind !== 'loaded',
    },
    cases: {
      state: cases.kind === 'error' ? 'FAILED' : 'UNKNOWN',
      count:
        cases.kind === 'loaded'
          ? features.filter((feature) => feature.layer === 'cases').length
          : null,
      note:
        cases.kind === 'loaded'
          ? `Active cases: OPEN, IN_PROGRESS and IN_TRANSPORT. ${
              activeCaseRows?.length ?? 0
            } row(s) in the workspace lens; a case sits on its representative point when the payload carries one, otherwise at LOCATION UNKNOWN — centroid fallback. The case payload has no freshness field.`
          : cases.kind === 'error'
            ? `${failureNote(cases, 'Cases')} Active cases still draw from the workspace projection (its point when present, the labelled centroid fallback otherwise); this failure is not "no point" and not "no case".`
            : 'Cases are loading; the layer is UNKNOWN until the response arrives.',
    },
    historicalCases: {
      // The case list publishes no freshness field: a successful read is still
      // UNKNOWN, and a failed read is FAILED. Off/never-read is UNKNOWN too,
      // with the note saying explicitly that nothing was fetched.
      state: historicalCases.kind === 'error' ? 'FAILED' : 'UNKNOWN',
      count:
        historicalLayerOn && historicalCases.kind === 'loaded'
          ? features.filter((feature) => feature.layer === 'historicalCases')
              .length
          : null,
      note: !historicalLayerOn
        ? 'OFF by default (D-96). No FAILED or CLOSED case has been fetched; this is not zero historical cases. Turn the layer on to read them.'
        : historicalCases.kind === 'error'
          ? `${failureNote(
              historicalCases,
              'Historical cases (FAILED + CLOSED)',
            )} State is FAILED/UNKNOWN, not an empty list.`
          : historicalCases.kind === 'loaded'
            ? `${features.filter((feature) => feature.layer === 'historicalCases').length} FAILED/CLOSED case record(s) loaded for this region. The case list publishes no freshness field; these markers are historical only and never appear as active.`
            : 'Historical cases are loading; the layer is UNKNOWN until the response arrives.',
    },
  };

  const areaUnknown = features.filter((feature) => feature.areaUnknown).length;
  const approximateZones = features.filter(
    (feature) => feature.approxZone === true,
  ).length;
  const overlay =
    warnings.kind === 'loaded' ? (warnings.data.overlay ?? null) : null;
  const tableNotes: string[] = [];
  if (workspace.kind === 'error') {
    tableNotes.push(
      'Workspace lens: FAILED — the impact-tier counts are UNKNOWN. The table is not an all-clear.',
    );
  }
  if (mode !== 'LIVE') {
    tableNotes.push(
      'Open case actions are disabled: REPLAY is read-only.',
    );
  } else if (!canWrite) {
    tableNotes.push(
      'Open case actions are disabled: creation needs an operational role and the CASE_OPEN grant. The server enforces both.',
    );
  }
  if (alerts.kind === 'error') {
    tableNotes.push(failureNote(alerts, 'Internal alerts'));
  } else if (alerts.kind !== 'loaded') {
    tableNotes.push('Internal alerts: loading; the layer is UNKNOWN until the response arrives.');
  }
  if (areaUnknown === 1) {
    tableNotes.push(
      `${areaUnknown} official warning(s) have no area geometry. They are shown with a labelled region-level marker and marked AREA UNKNOWN; no polygon was invented.`,
    );
  } else if (areaUnknown > 1) {
    // D-100: co-located AREA UNKNOWN warnings share one counted marker. The
    // table still lists every record, so say that explicitly.
    tableNotes.push(
      `${areaUnknown} official warnings have no area geometry and are grouped into one labelled region-level AREA UNKNOWN marker; no polygon was invented. The table below still lists every warning.`,
    );
  }
  if (approximateZones > 0) {
    tableNotes.push(
      `${approximateZones} hazard zone(s) are approximate ${APPROXIMATION_RING_RADIUS_KM} km rings around a point (a provider point or the sampled location a rule evaluated).`,
    );
  }
  if (points.kind === 'error') {
    tableNotes.push(
      failureNote(
        points,
        'Monitoring point coordinates (used only to place internal-alert zones)',
      ),
    );
  }
  if (cases.kind === 'error') {
    tableNotes.push(
      `${failureNote(
        cases,
        'Case representative points (active cases)',
      )} Active cases still draw from the workspace projection (its point when present, the labelled centroid fallback otherwise); this failure is stated and is not treated as "no point".`,
    );
  }
  if (historicalLayerOn) {
    if (historicalCases.kind === 'error') {
      tableNotes.push(
        `${failureNote(
          historicalCases,
          'Historical cases (FAILED + CLOSED)',
        )} The historical layer reads FAILED/UNKNOWN, not an empty all-clear.`,
      );
    } else if (historicalCases.kind !== 'loaded') {
      tableNotes.push(
        'Historical cases are loading; the FAILED + CLOSED layer is UNKNOWN until the response arrives, not empty.',
      );
    }
  }
  if (forecast.kind === 'error') {
    tableNotes.push(
      `${failureNote(
        forecast,
        'Forecast (server NOW horizon)',
      )} Point weather values are UNKNOWN for this horizon.`,
    );
  }
  if (bounds === null) {
    tableNotes.push(
      'The region payload has no bounding box or centroid, so the camera cannot fit the region. No boundary is drawn on this map in either case.',
    );
  }

  const warningCoverage =
    warnings.kind === 'loaded'
      ? normalizeFeedState(warnings.data.coverage_state)
      : null;

  const headerStatus = (): DataStatus => {
    if (workspace.kind === 'error') return 'ERROR';
    if (
      regionState.kind === 'error' ||
      mapStatus.status === 'ERROR' ||
      alerts.kind === 'error'
    ) {
      return 'ERROR';
    }
    if (workspace.kind !== 'loaded') return 'UNKNOWN';
    if (mapStatus.status === 'PARTIAL') return 'PARTIAL';
    if (
      regionState.kind !== 'ready' ||
      points.kind === 'loading' ||
      alerts.kind === 'loading' ||
      warnings.kind === 'loading' ||
      cases.kind === 'loading' ||
      forecast.kind === 'loading'
    ) {
      return 'UNKNOWN';
    }
    if (warningCoverage === 'FAILED') return 'ERROR';
    if (warningCoverage === 'UNKNOWN') return 'UNKNOWN';
    if (warningCoverage === 'STALE') return 'STALE';
    if (warningCoverage === 'PARTIAL') return 'PARTIAL';
    if (forecast.kind === 'loaded') {
      if (forecastFeedState === 'STALE') return 'STALE';
      if (
        forecastFeedState === 'UNKNOWN' ||
        forecastDataState === 'UNKNOWN' ||
        forecastDataState === 'NO_DATA'
      ) {
        return 'UNKNOWN';
      }
      if (forecastDataState === 'PARTIAL') return 'PARTIAL';
    }
    if (
      points.kind === 'error' ||
      warnings.kind === 'error' ||
      cases.kind === 'error' ||
      forecast.kind === 'error'
    ) {
      return 'PARTIAL';
    }
    if (mapStatus.status === 'UNSUPPORTED') return 'UNKNOWN';
    return 'FRESH';
  };

  const selectFeature = useCallback(
    (
      featureId: string | null,
      options: { pan?: boolean; showMap?: boolean } = {},
    ) => {
      setFollowNotice(null);
      if (!featureId) {
        setSelectedFeatureId(null);
        setFollowing(false);
        followedSnapshotRef.current = null;
        setFocusTarget(null);
        autoFocusedParamRef.current = null;
        updateFocusSearchParam(null);
        return;
      }

      const feature = findFeatureByFocusParam(features, featureId);
      const resolvedId = feature?.id ?? featureId;
      setSelectedFeatureId(resolvedId);
      autoFocusedParamRef.current = resolvedId;
      updateFocusSearchParam(resolvedId);

      if (feature) {
        if (feature.layer === 'internalAlerts' && alerts.kind === 'error') {
          // Failed feed stays disabled until recovered.
        } else {
          setVisibility((current) =>
            current[feature.layer]
              ? current
              : { ...current, [feature.layer]: true },
          );
        }
        if (options.pan) {
          const target = cameraTargetForFeature(feature);
          if (target) {
            setFocusTarget(target);
            setFocusToken((token) => token + 1);
          }
        }
        if (following && followedSnapshotRef.current?.id !== feature.id) {
          followedSnapshotRef.current = {
            id: feature.id,
            name: feature.name,
            status: feature.status,
            latestVersion: feature.latestVersion,
            geometryJson: JSON.stringify(feature.geometry),
          };
        }
      }

      if (options.showMap) {
        setView('map');
      }
    },
    [features, alerts.kind, following, updateFocusSearchParam],
  );

  // Auto-focus when entering the page with `?focus=...` once the target loads.
  useEffect(() => {
    if (!focusParam) return;
    if (autoFocusedParamRef.current === focusParam) return;
    const match = findFeatureByFocusParam(features, focusParam);
    if (!match) return;

    autoFocusedParamRef.current = focusParam;
    setSelectedFeatureId(match.id);
    if (!(match.layer === 'internalAlerts' && alerts.kind === 'error')) {
      setVisibility((current) =>
        current[match.layer] ? current : { ...current, [match.layer]: true },
      );
    }
    const target = cameraTargetForFeature(match);
    if (target) {
      setFocusTarget(target);
      setFocusToken((token) => token + 1);
    }
  }, [focusParam, features, alerts.kind]);

  // Poll every 60s when Follow is enabled; never claims real-time push.
  useEffect(() => {
    if (!following) return undefined;
    const timer = window.setInterval(() => {
      reloadAll();
    }, 60_000);
    return () => {
      window.clearInterval(timer);
    };
  }, [following, reloadAll]);

  // Compare followed alarm across refreshes to flag updates/disappearance.
  useEffect(() => {
    if (!following) return;
    if (
      alerts.kind === 'loading' ||
      alerts.kind === 'idle' ||
      warnings.kind === 'loading' ||
      warnings.kind === 'idle'
    ) {
      return;
    }

    const previous = followedSnapshotRef.current;
    if (!previous) {
      if (selectedFeature) {
        followedSnapshotRef.current = {
          id: selectedFeature.id,
          name: selectedFeature.name,
          status: selectedFeature.status,
          latestVersion: selectedFeature.latestVersion,
          geometryJson: JSON.stringify(selectedFeature.geometry),
        };
      }
      return;
    }

    const current = features.find((item) => item.id === previous.id);
    if (!current) {
      setFollowNotice(
        `Followed alarm "${previous.name}" is no longer in the active feed (it may have expired or been cancelled).`,
      );
      setFollowing(false);
      followedSnapshotRef.current = null;
      return;
    }

    const nextGeometryJson = JSON.stringify(current.geometry);
    const versionChanged =
      previous.latestVersion !== undefined &&
      current.latestVersion !== undefined &&
      current.latestVersion !== previous.latestVersion;
    const statusChanged =
      previous.status !== undefined &&
      current.status !== undefined &&
      current.status !== previous.status;
    const geometryChanged = nextGeometryJson !== previous.geometryJson;

    if (versionChanged || statusChanged || geometryChanged) {
      const parts: string[] = [];
      if (statusChanged) parts.push(`status ${current.status}`);
      if (versionChanged) parts.push(`v${current.latestVersion}`);
      if (geometryChanged) parts.push('geometry updated');
      setFollowNotice(
        `Followed alarm updated (${parts.join(' · ')}) at ${formatDateTime(
          current.fetchedAt,
        )}.`,
      );
      followedSnapshotRef.current = {
        id: current.id,
        name: current.name,
        status: current.status,
        latestVersion: current.latestVersion,
        geometryJson: nextGeometryJson,
      };
      if (geometryChanged) {
        const target = cameraTargetForFeature(current);
        if (target) {
          setFocusTarget(target);
          setFocusToken((token) => token + 1);
        }
      }
    }
  }, [following, alerts.kind, warnings.kind, features, selectedFeature]);

  const stepAlarm = useCallback(
    (delta: -1 | 1) => {
      if (alarmFeatures.length === 0) return;
      const currentIdx = selectedFeature
        ? alarmFeatures.findIndex((item) => item.id === selectedFeature.id)
        : -1;
      const nextIdx =
        currentIdx < 0
          ? delta > 0
            ? 0
            : alarmFeatures.length - 1
          : (currentIdx + delta + alarmFeatures.length) % alarmFeatures.length;
      const target = alarmFeatures[nextIdx];
      if (target) selectFeature(target.id, { pan: true });
    },
    [alarmFeatures, selectedFeature, selectFeature],
  );

  const toggleFollow = useCallback(() => {
    setFollowNotice(null);
    setFollowing((prev) => {
      const next = !prev;
      if (!next) {
        followedSnapshotRef.current = null;
        return false;
      }
      const targetFeature =
        selectedFeature && isAlarmFeature(selectedFeature)
          ? selectedFeature
          : (alarmFeatures[0] ?? null);
      if (targetFeature) {
        if (!selectedFeature || selectedFeature.id !== targetFeature.id) {
          selectFeature(targetFeature.id, { pan: true });
        }
        followedSnapshotRef.current = {
          id: targetFeature.id,
          name: targetFeature.name,
          status: targetFeature.status,
          latestVersion: targetFeature.latestVersion,
          geometryJson: JSON.stringify(targetFeature.geometry),
        };
      }
      return true;
    });
  }, [selectedFeature, alarmFeatures, selectFeature]);

  const fitRegionView = useCallback(() => {
    setFocusTarget(null);
    setFitBump((value) => value + 1);
  }, []);

  const selectedCaseRecord = useMemo((): CaseInspectorRecord | null => {
    if (!selectedFeature?.caseId) return null;
    if (selectedFeature.layer === 'historicalCases') {
      const record =
        historicalCases.kind === 'loaded'
          ? historicalCases.data.find(
              (row) => row.id === selectedFeature.caseId,
            )
          : null;
      if (!record) return null;
      return {
        title: record.reference,
        status: record.status,
        outcome: record.outcome,
        priority_score: record.priority_score,
      };
    }
    const workspaceRow = workspaceData?.open_cases.find(
      (record) => record.id === selectedFeature.caseId,
    );
    if (workspaceRow) return workspaceRow;
    const listRow = activeCaseRows?.find(
      (record) => record.id === selectedFeature.caseId,
    );
    if (!listRow) return null;
    return {
      title: listRow.reference,
      status: listRow.status,
      outcome: listRow.outcome ?? 'UNKNOWN',
      priority_score: listRow.priority_score ?? Number.NaN,
    };
  }, [selectedFeature, workspaceData, activeCaseRows, historicalCases]);

  const linkedInspectorForecast = useMemo(() => {
    if (!selectedFeature?.pointId || forecast.kind !== 'loaded') return null;
    return forecastForPoint(forecast.data.points, { id: selectedFeature.pointId });
  }, [selectedFeature, forecast]);

  const canOpenSelectedCase = useMemo(
    () => Boolean(selectedFeature && eventFromFeature(selectedFeature)),
    [selectedFeature],
  );

  const isRefreshingFeeds =
    backgroundRefreshing ||
    points.kind === 'loading' ||
    alerts.kind === 'loading' ||
    warnings.kind === 'loading';

  const setWorkspaceWindow = (value: WorkspaceWindow) => {
    const params = new URLSearchParams(searchParams);
    if (value === 'now') {
      params.delete('window');
    } else {
      params.set('window', value);
    }
    setSearchParams(params, { replace: true });
  };

  const setWorkspaceAsOf = (iso: string | null) => {
    const params = new URLSearchParams(searchParams);
    if (iso) {
      params.set('as_of', iso);
    } else {
      params.delete('as_of');
    }
    setSearchParams(params, { replace: true });
  };

  const toggleLayer = (layer: MapLayerId, visible: boolean) => {
    setVisibility((current) => ({ ...current, [layer]: visible }));
  };

  // D-78: the workspace always reads the current server horizon. There is no
  // forecast-horizon selector, so the label is a constant, not a URL parameter.
  const timeLabel = 'NOW';

  return (
    <div className="space-y-4">
      <PageHeader
        className="mb-0 pb-2.5"
        title="Workspace"
        region={region}
        mode={mode}
        status={headerStatus()}
        actions={
          <WorkspaceCounts
            regionCode={region.code}
            window={workspaceWindow}
            mode={mode}
            workspace={workspaceData}
            loading={workspace.kind === 'loading' || workspace.kind === 'idle'}
            failed={
              workspace.kind === 'error' ||
              regionState.kind === 'error' ||
              regionState.kind === 'not-found'
            }
          />
        }
      />

      <section
        id="map-canvas-panel"
        aria-labelledby="map-canvas-panel-heading"
        className="rounded-lg border border-slate-200/90 bg-white shadow-panel"
      >
        <div className="px-4 py-2.5 sm:px-5">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <h2
              id="map-canvas-panel-heading"
              className="mr-1 text-sm font-semibold tracking-tight text-slate-900"
            >
              Workspace map
            </h2>
            <HelpTip label="Workspace map">
              Official warning areas are drawn as zones from provider geometry; a
              warning that is only a point becomes a small dashed approximate
              ring. Internal alerts are drawn as approximate zones around the
              sampled location a rule evaluated. A dashed ring is an
              approximation, never an observed extent or a measured area, and the
              monitoring point itself is not drawn. Active case markers are
              points: a case sits on the representative point the payload carries,
              or at a labelled LOCATION UNKNOWN centroid fallback. The FAILED +
              CLOSED historical layer is off by default and is read only when
              toggled on. The region polygon only fits the camera and is never
              drawn.
            </HelpTip>
            <div
              role="group"
              aria-label="Map or list view"
              className="inline-flex shrink-0 overflow-hidden rounded-md border border-slate-300"
            >
              <button
                type="button"
                aria-pressed={view === 'map'}
                onClick={() => setView('map')}
                className={
                  view === 'map'
                    ? 'inline-flex items-center gap-1.5 bg-brand-700 px-3 py-1.5 text-xs font-semibold text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600'
                    : 'inline-flex items-center gap-1.5 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600'
                }
              >
                <MapIcon className="h-3.5 w-3.5" />
                Map
              </button>
              <button
                type="button"
                aria-pressed={view === 'list'}
                onClick={() => setView('list')}
                className={
                  view === 'list'
                    ? 'inline-flex items-center gap-1.5 bg-brand-700 px-3 py-1.5 text-xs font-semibold text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600'
                    : 'inline-flex items-center gap-1.5 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600'
                }
              >
                <ListIcon />
                List
              </button>
            </div>

            <AlarmFollowBar
              className="min-w-0 basis-full sm:basis-0 sm:flex-1"
              alarms={alarmFeatures}
              selectedFeatureId={selectedFeature?.id ?? null}
              following={following}
              refreshing={isRefreshingFeeds}
              hasRegionBounds={bounds !== null}
              onSelectAlarm={(featureId) =>
                selectFeature(featureId, { pan: true })
              }
              onStepAlarm={stepAlarm}
              onToggleFollow={toggleFollow}
              onRefreshNow={reloadAll}
              onFitRegion={fitRegionView}
            />
          </div>

          {followNotice && !selectedFeature ? (
            <p
              role="status"
              className="mb-3 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-950"
            >
              {followNotice}
            </p>
          ) : null}

          <div hidden={view !== 'map'}>
            <div
              data-testid="map-canvas-frame"
              className="relative overflow-hidden rounded-md border border-slate-200 bg-slate-200"
              style={{ height: MAP_CANVAS_HEIGHT }}
            >
              <MapCanvas
                key={mapKey}
                collections={collections}
                visibility={visibility}
                overlay={overlayConfig}
                bounds={bounds}
                fitKey={`${region.code}:${fitBump}`}
                focusTarget={focusTarget}
                focusToken={focusToken}
                onStatus={(status, note) => setMapStatus({ status, note })}
                onOverlayError={(message) => {
                  setOverlayRuntimeError(message);
                  setOverlayEnabled(false);
                }}
                onFeatureClick={(featureId) => {
                  selectFeature(featureId, { pan: true });
                }}
                onFeatureHover={setHoveredFeatureId}
              />
              {hoveredFeature ? (
                <p
                  role="status"
                  className="pointer-events-none absolute bottom-3 left-3 z-10 inline-flex flex-wrap items-center gap-1.5 rounded-md border border-slate-300 bg-white/95 px-2.5 py-1 text-[11px] text-slate-700 shadow-sm backdrop-blur-sm"
                >
                  <span className="font-semibold text-slate-900">
                    {hoveredFeature.name}
                  </span>
                  <span aria-hidden="true">·</span>
                  <span>{hoveredFeature.kind}</span>
                  <span aria-hidden="true">·</span>
                  <span>Severity {hoveredFeature.severity}</span>
                </p>
              ) : null}
            </div>

            {mapStatus.status !== 'READY' ? (
              <div className="mt-3 space-y-2">
                {mapStatus.status === 'LOADING' ? (
                  <LoadingState label="the base map" />
                ) : null}
                {mapStatus.status === 'UNSUPPORTED' ? (
                  <UnknownState
                    title="Map canvas cannot render in this browser"
                    description={
                      mapStatus.note ??
                      'No WebGL2 context is available. The list alternative contains the same records.'
                    }
                  />
                ) : null}
                {mapStatus.status === 'ERROR' ? (
                  <ErrorState
                    title="Map canvas failed"
                    message={
                      mapStatus.note ??
                      'The map engine could not start. The list alternative remains complete.'
                    }
                    onRetry={() => {
                      setMapStatus({ status: 'LOADING' });
                      setMapKey((value) => value + 1);
                    }}
                  />
                ) : null}
                {mapStatus.status === 'PARTIAL' ? (
                  <PartialState
                    description={
                      mapStatus.note ??
                      'Some map tiles failed to load. The list alternative remains complete.'
                    }
                  />
                ) : null}
              </div>
            ) : null}
          </div>

          {view === 'list' ? (
            <div
              id="map-table"
              role="region"
              aria-label="Map features table"
              className="mt-3"
            >
              <FeatureTable
                features={features}
                visibility={visibility}
                regionName={region.name}
                timeLabel={timeLabel}
                notes={tableNotes}
                selectedFeatureId={selectedFeature?.id ?? null}
                onLocate={(feature) =>
                  selectFeature(feature.id, { pan: true, showMap: true })
                }
                onQuickOpen={
                  canWrite && mode === 'LIVE'
                    ? (feature) => {
                        const nextEvent = eventFromFeature(feature);
                        if (nextEvent) setQuickOpen(nextEvent);
                      }
                    : undefined
                }
              />
              {regionState.kind === 'error' ? (
                <div className="mt-3">
                  <ErrorState
                    title="Region scope unavailable"
                    message={regionState.message}
                    requestId={regionState.requestId}
                    onRetry={() => {
                      reloadRegion();
                      reloadAll();
                    }}
                  />
                </div>
              ) : null}
            </div>
          ) : null}

          <WorkspaceLegend
            visibility={visibility}
            statuses={layerStatuses}
            onToggle={toggleLayer}
            onReset={() => setVisibility({ ...DEFAULT_LAYER_VISIBILITY })}
          />

          {cases.kind === 'error' ? (
            <p
              role="status"
              data-testid="case-point-read-failed"
              className="mt-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs leading-relaxed text-amber-950"
            >
              Case representative points: FAILED — {cases.failure.message}{' '}
              Active cases still draw from the workspace projection, using its
              representative point when present and the labelled LOCATION
              UNKNOWN — centroid fallback otherwise. The point state is UNKNOWN,
              not &quot;no point&quot;, and this is not an all-clear.
            </p>
          ) : null}

          {historicalLayerOn && historicalCases.kind === 'error' ? (
            <div
              role="status"
              data-testid="historical-layer-error"
              className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-1.5 text-xs text-red-900"
            >
              <span>
                Historical — failed / closed: FAILED / UNKNOWN —{' '}
                {historicalCases.failure.message} This is not an empty
                all-clear; the active-case counts are unchanged.
              </span>
              <button
                type="button"
                onClick={() => setHistoricalRetryKey((value) => value + 1)}
                className="rounded font-semibold text-red-900 underline underline-offset-4 hover:text-red-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-600"
              >
                Retry historical layer
              </button>
            </div>
          ) : null}

          {warnings.kind === 'loaded' && warnings.data.gaps.length > 0 ? (
            <p
              role="status"
              className="mt-2 rounded-md border border-amber-200 bg-amber-50/90 px-3 py-1.5 text-xs text-amber-950"
            >
              Coverage gaps:{' '}
              {warnings.data.gaps
                .map((gap) => `${gap.country} (${gap.status})`)
                .join(', ')}
              .
            </p>
          ) : null}

          <section
            id="map-overlay"
            aria-label="Weather overlay"
            className="mt-2.5 border-t border-slate-100 pt-2"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  aria-expanded={overlayOpen}
                  aria-controls="map-overlay-controls"
                  onClick={() => setOverlayOpen((open) => !open)}
                  className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-slate-300 bg-white px-2.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                >
                  <span>Weather overlay</span>
                  <span aria-hidden="true">{overlayOpen ? '▾' : '▸'}</span>
                </button>
                <HelpTip label="Weather overlay">
                  Server-proxied OWM raster tiles, separate from sampled forecasts.
                  Expand to configure the opt-in overlay.
                </HelpTip>
              </div>
              <p className="text-[10px] leading-relaxed text-slate-500">
                Attribution: {OPENFREEMAP_ATTRIBUTION} {OPEN_METEO_ATTRIBUTION}{' '}
                Overlay, when enabled: Weather data © OpenWeather. Point samples
                are never bridged into a continuous field or drawn as radar.
              </p>
            </div>
            <div
              id="map-overlay-controls"
              hidden={!overlayOpen}
              className="mt-2 rounded-md border border-slate-200 bg-slate-50/60 p-3"
            >
              <OverlayControls
                manifest={manifestData}
                state={
                  manifest.kind === 'error'
                    ? 'error'
                    : manifest.kind === 'loaded'
                      ? 'loaded'
                      : 'loading'
                }
                enabled={overlayEnabled}
                layer={overlayLayer}
                opacity={overlayOpacity}
                runtimeError={overlayRuntimeError}
                onToggle={(enabled) => {
                  setOverlayRuntimeError(null);
                  setOverlayEnabled(enabled);
                }}
                onLayerChange={(layer) => {
                  setOverlayRuntimeError(null);
                  setOverlayLayer(layer);
                }}
                onOpacityChange={setOverlayOpacity}
              />
            </div>
          </section>
        </div>
      </section>

      {/* Transient selection detail: directly below the map panel. */}
      {selectedFeature ? (
        <FeatureInspector
          feature={selectedFeature}
          regionId={regionId ?? undefined}
          regionCode={region.code}
          mode={mode}
          caseRecord={selectedCaseRecord}
          timeLabel={timeLabel}
          linkedForecast={linkedInspectorForecast}
          canWrite={canWrite}
          canOpenCase={canOpenSelectedCase}
          canCreateCase={canCreateCase}
          writeDeniedReason={
            canOpenSelectedCase
              ? mode !== 'LIVE'
                ? 'REPLAY is read-only. Case creation is disabled in this mode.'
                : 'Open case is disabled: creation needs an operational role and the CASE_OPEN grant. The server enforces both.'
              : null
          }
          following={following}
          followNotice={followNotice}
          onCenter={() => {
            const target = cameraTargetForFeature(selectedFeature);
            if (target) {
              setFocusTarget(target);
              setFocusToken((token) => token + 1);
              setView('map');
            }
          }}
          onToggleFollow={toggleFollow}
          onOpenCase={() => {
            const nextEvent = eventFromFeature(selectedFeature);
            if (nextEvent) setQuickOpen(nextEvent);
          }}
          onCaseCreated={reloadAll}
          onClose={() => selectFeature(null)}
        />
      ) : null}

      <AcquisitionBar
        window={workspaceWindow}
        windows={workspaceData?.windows ?? null}
        hidden={workspaceData?.hidden ?? null}
        showAll={lensTier === 'ALL'}
        asOf={workspaceAsOf}
        referenceAt={workspaceData?.as_of ?? null}
        timeZone={regionRecord?.timezone}
        mode={mode}
        loading={workspace.kind === 'loading' || workspace.kind === 'idle'}
        failed={workspace.kind === 'error'}
        canCreate={canCreateCase && Boolean(regionId)}
        onCreateCase={() => setCreateCaseOpen(true)}
        onWindowChange={setWorkspaceWindow}
        onToggleShowAll={(showAll) =>
          setLensTier(showAll ? 'ALL' : 'IMPACTFUL')
        }
        onAsOfChange={setWorkspaceAsOf}
      />

      {workspace.kind === 'error' ? (
        <ErrorState
          title="Workspace lens unavailable"
          message={`The alert-first workspace projection failed. The map is not an all-clear and the lens counts are UNKNOWN. ${workspace.failure.message}`}
          requestId={workspace.failure.requestId}
          onRetry={reloadAll}
        />
      ) : null}

      <WorkspaceBoard
        alerts={workspaceData?.impactful_alerts ?? null}
        cases={workspaceData?.open_cases ?? null}
        loading={workspace.kind === 'loading' || workspace.kind === 'idle'}
        failed={
          workspace.kind === 'error' ||
          regionState.kind === 'error' ||
          regionState.kind === 'not-found'
        }
        selectedFeatureId={selectedFeature?.id ?? null}
        onSelect={(storedId) => selectFeature(storedId, { pan: true })}
      />

      {warnings.kind === 'loaded' ? (
        <section
          aria-labelledby="global-overlay-heading"
          data-testid="global-overlay-count"
          className="rounded-lg border border-slate-300 bg-slate-50 px-4 py-2.5"
        >
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <h2
              id="global-overlay-heading"
              className="text-xs font-semibold uppercase tracking-wide text-slate-700"
            >
              Global disaster overlay
            </h2>
            {overlay?.events_truncated ? (
              <HelpTip label="Global disaster overlay">
                The counts still cover every event.
              </HelpTip>
            ) : null}
            {overlay ? (
              <p className="text-xs leading-relaxed text-slate-700">
                <span className="font-medium">{overlay.provider}</span> ·{' '}
                {overlay.total} overlay event(s) in this mode ·{' '}
                {overlay.assigned_this_region} assigned to {region.name} ·{' '}
                {overlay.unassigned_placed} unassigned with a location (drawn as
                global markers) · {overlay.unassigned_unplaced} unassigned with
                no location (count only; position UNKNOWN).
                {overlay.events_truncated
                  ? ' The drawn global list is truncated at the server cap.'
                  : ''}
              </p>
            ) : null}
          </div>
          {overlay ? (
            <>
              <p className="mt-1 text-xs leading-relaxed text-slate-600">
                {overlay.note}
              </p>
              {warnings.data.warnings.length === 0 && overlay.total > 0 ? (
                <p className="mt-1 text-xs font-medium text-amber-900">
                  This region&apos;s warning list is empty, but {overlay.total}{' '}
                  global overlay event(s) exist. This is not an all-clear.
                </p>
              ) : null}
            </>
          ) : (
            <p className="mt-1 text-xs leading-relaxed text-amber-900">
              The warnings response has no overlay block, so the global overlay
              population is UNKNOWN. The map does not claim there are no global
              events.
            </p>
          )}
        </section>
      ) : null}

      {createCaseOpen && regionId ? (
        <CreateCaseDialog
          regionId={regionId}
          regionCode={region.code}
          regionName={region.name}
          mode={mode}
          canCreate={canCreateCase}
          onClose={() => setCreateCaseOpen(false)}
          onCreated={() => reloadAll()}
        />
      ) : null}

      {quickOpen ? (
        <QuickOpenDialog
          event={quickOpen}
          mode={mode}
          onClose={() => setQuickOpen(null)}
        />
      ) : null}
    </div>
  );
}
