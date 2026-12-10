import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import {
  InternalAlertBadge,
  OfficialWarningBadge,
} from '@/components/ui/ModeBadges';
import { Panel } from '@/components/ui/Panel';
import { CloseIcon, TargetIcon } from '@/components/ui/icons';
import {
  AlertDetailPanel,
  type AlertDetailLoadedState,
} from '@/alerts/AlertDetailPanel';
import type { Mode } from '@/lib/api';
import { formatDateTime } from '@/lib/format';
import { formatProviderSource } from '@/lib/formatLabels';
import {
  APPROXIMATION_RING_RADIUS_KM,
  formatPointLocation,
  type MapFeature,
} from '@/map/features';
import { isAlarmFeature } from '@/map/focus';
import { forecastSummary, type ForecastPoint } from '@/map/forecast';
import { layerLabel } from '@/map/layers';

export interface CreateCaseSeed {
  alertId?: string;
  initialSpeciesIds?: string[];
}

/**
 * The small case summary the inspector shows. `WorkspaceCase` is structurally
 * assignable (it carries `title`); a historical `CaseRecord` has no `title`, so
 * the caller passes its reference as the title.
 */
export interface CaseInspectorRecord {
  title: string;
  status: string;
  outcome: string;
  priority_score: number;
}

interface FeatureInspectorProps {
  feature: MapFeature;
  regionId?: string;
  regionCode: string;
  mode?: Mode;
  caseRecord?: CaseInspectorRecord | null;
  timeLabel: string;
  linkedForecast: ForecastPoint | null;
  canWrite: boolean;
  canOpenCase: boolean;
  canCreateCase?: boolean;
  /** Explains why a permitted-looking Open case control is disabled. */
  writeDeniedReason?: string | null;
  following: boolean;
  followNotice: string | null;
  onCenter: () => void;
  onToggleFollow: () => void;
  onOpenCase: () => void;
  onCreateCase?: (seed: CreateCaseSeed) => void;
  onCaseCreated?: () => void;
  onClose: () => void;
}

const INITIAL_ALERT_DETAIL_STATE: AlertDetailLoadedState = {
  loaded: false,
  hasWeatherEvidence: false,
  hasLinkedCase: false,
};

function caseOutcomeTone(outcome: string): BadgeTone {
  if (outcome === 'SUCCESS') return 'success';
  if (outcome === 'FAILED') return 'danger';
  if (outcome === 'ONGOING') return 'info';
  return 'neutral';
}

function locationHonestyLabel(feature: MapFeature): string {
  if (feature.areaUnknown) {
    if (feature.groupSize !== undefined && feature.groupSize > 1) {
      return `AREA UNKNOWN — one of ${feature.groupSize} official warnings grouped on the labelled region-level marker; no polygon was invented.`;
    }
    return 'AREA UNKNOWN — labelled region-level marker; no polygon was invented.';
  }
  if (feature.kind === 'Internal alert (POINT UNKNOWN)') {
    return 'POINT UNKNOWN — monitoring point missing from payload; region-level marker only.';
  }
  if (
    (feature.layer === 'cases' || feature.layer === 'historicalCases') &&
    feature.locationUnknown
  ) {
    return `LOCATION UNKNOWN — centroid fallback. The case payload carries no readable representative point; this marker is a labelled deterministic offset near the region centroid, not a real case location.${
      feature.layer === 'historicalCases'
        ? ' Historical record: failed or closed, never an active case.'
        : ''
    }`;
  }
  if (feature.approxZone) {
    const center = feature.zoneCenter
      ? formatPointLocation({ type: 'Point', coordinates: feature.zoneCenter })
      : null;
    const radius = feature.zoneRadiusKm ?? APPROXIMATION_RING_RADIUS_KM;
    return `Approximate ${radius} km zone ring${
      center ? ` around ${center}` : ''
    } · a display approximation, not an observed extent and not a measured area`;
  }
  if (feature.layer === 'cases' || feature.layer === 'historicalCases') {
    const formatted = formatPointLocation(feature.geometry);
    const pointName = feature.casePointName
      ? ` ${feature.casePointName}`
      : '';
    return `Representative point${pointName}${
      formatted ? ` at ${formatted}` : ''
    } carried by the case payload · not a monitoring-point popup and not a weather value.`;
  }
  if (feature.geometry?.type === 'Point') {
    const formatted = formatPointLocation(feature.geometry);
    if (formatted) {
      return `Coordinates ${formatted}`;
    }
    return 'Coordinates UNKNOWN';
  }
  if (
    feature.geometry?.type === 'Polygon' ||
    feature.geometry?.type === 'MultiPolygon'
  ) {
    return 'Provider area geometry, drawn as a zone';
  }
  return 'Geometry UNKNOWN';
}

function alertQueryParam(feature: MapFeature): string | null {
  if (feature.alertId) return feature.alertId;
  if (feature.id.startsWith('alert-')) return feature.id.slice('alert-'.length);
  return null;
}

export function FeatureInspector({
  feature,
  regionId,
  regionCode,
  mode = 'LIVE',
  caseRecord = null,
  timeLabel,
  linkedForecast,
  canWrite,
  canOpenCase,
  canCreateCase,
  writeDeniedReason,
  following,
  followNotice,
  onCenter,
  onToggleFollow,
  onOpenCase,
  onCaseCreated,
  onClose,
}: FeatureInspectorProps) {
  const isOfficial = feature.layer === 'officialWarnings';
  const isInternal = feature.layer === 'internalAlerts';
  const isHistorical = feature.layer === 'historicalCases';
  const isCase = feature.layer === 'cases' || isHistorical;
  const isAlarm = isAlarmFeature(feature);
  const alertsTarget = alertQueryParam(feature);
  const factEntries = feature.ruleFacts
    ? Object.entries(feature.ruleFacts)
    : [];

  const [alertDetailState, setAlertDetailState] =
    useState<AlertDetailLoadedState>(INITIAL_ALERT_DETAIL_STATE);

  useEffect(() => {
    setAlertDetailState(INITIAL_ALERT_DETAIL_STATE);
  }, [feature.id]);

  const shouldEmbedAlertDetail = Boolean(
    feature.alertId && !feature.isGlobalOverlay && regionId,
  );
  const embeddedHandlesCaseAction =
    shouldEmbedAlertDetail && alertDetailState.loaded;
  const replay = mode !== 'LIVE';
  const effectiveCanCreate = canCreateCase ?? canWrite;

  return (
    <Panel
      id="map-feature-inspector"
      tone={isOfficial ? 'official' : 'default'}
      title="Selected feature inspector"
      description={feature.kind}
      actions={
        <div className="flex items-center gap-1.5">
          {isInternal ? (
            <InternalAlertBadge />
          ) : isOfficial ? (
            <OfficialWarningBadge />
          ) : isHistorical ? (
            <Badge tone="warning">Historical — failed / closed</Badge>
          ) : isCase ? (
            <Badge tone="neutral">Case</Badge>
          ) : (
            <Badge tone="neutral">{layerLabel(feature.layer)}</Badge>
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label="Close inspector"
            className="rounded p-1 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          >
            <CloseIcon />
          </button>
        </div>
      }
    >
      <div className="space-y-3 text-xs">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">{feature.name}</h3>
          <p className="mt-0.5 text-[11px] leading-relaxed text-slate-600">
            {locationHonestyLabel(feature)}
          </p>
        </div>

        {followNotice ? (
          <p
            role="status"
            className="rounded-md border border-amber-300 bg-amber-50 px-2.5 py-2 text-[11px] font-medium text-amber-950"
          >
            {followNotice}
          </p>
        ) : null}

        {isCase && caseRecord ? (
          <div className="space-y-1.5 rounded-md border border-slate-200 bg-slate-50/70 p-2.5">
            {isHistorical ? (
              <p className="text-[11px] leading-relaxed text-amber-900">
                Historical record — stored status{' '}
                <span className="font-semibold">{caseRecord.status}</span> ·
                derived outcome{' '}
                <span className="font-semibold">{caseRecord.outcome}</span>.
                This is not an active case and it is not in the active-case
                counts.
              </p>
            ) : null}
            <p className="text-xs font-semibold text-slate-900">
              {caseRecord.title}
            </p>
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge tone="neutral">{caseRecord.status}</Badge>
              <Badge tone={caseOutcomeTone(caseRecord.outcome)}>
                {caseRecord.outcome}
              </Badge>
              <Badge tone="neutral">
                P{' '}
                {Number.isFinite(caseRecord.priority_score)
                  ? caseRecord.priority_score.toFixed(1)
                  : 'UNKNOWN'}
              </Badge>
            </div>
          </div>
        ) : null}

        <dl className="grid grid-cols-2 gap-2 rounded-md border border-slate-200 bg-slate-50/70 p-2.5">
          <div>
            <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
              Severity
            </dt>
            <dd className="mt-0.5 font-medium text-slate-900">
              {feature.severity}
            </dd>
          </div>
          <div>
            <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
              Status
            </dt>
            <dd className="mt-0.5 font-medium text-slate-900">
              {feature.status ?? feature.freshness}
            </dd>
          </div>
          <div className="col-span-2">
            <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
              Time / validity
            </dt>
            <dd className="mt-0.5 text-slate-800">{feature.time}</dd>
          </div>
          <div>
            <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
              Source
            </dt>
            <dd className="mt-0.5 text-slate-800">
              {formatProviderSource(feature.source)}
            </dd>
          </div>
          <div>
            <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
              Freshness / version
            </dt>
            <dd className="mt-0.5 text-slate-800">
              {feature.freshness}
              {feature.latestVersion !== undefined
                ? ` · v${feature.latestVersion}`
                : ''}
              {feature.fetchedAt
                ? ` · fetched ${formatDateTime(feature.fetchedAt)}`
                : ''}
            </dd>
          </div>
        </dl>

        {feature.flags &&
        (feature.flags.expiryUnknown ||
          feature.flags.stale ||
          feature.flags.partial ||
          feature.areaUnknown) ? (
          <div className="flex flex-wrap gap-1">
            {feature.flags.expiryUnknown ? (
              <Badge tone="warning">EXPIRY UNKNOWN</Badge>
            ) : null}
            {feature.flags.stale ? <Badge tone="warning">STALE</Badge> : null}
            {feature.flags.partial ? (
              <Badge tone="warning">PARTIAL</Badge>
            ) : null}
            {feature.areaUnknown ? (
              <Badge tone="warning">AREA UNKNOWN</Badge>
            ) : null}
          </div>
        ) : null}

        {feature.description ? (
          <p className="rounded border border-slate-200 bg-white px-2.5 py-2 text-[11px] leading-relaxed text-slate-700">
            {feature.description}
          </p>
        ) : null}

        {isInternal && feature.ruleId ? (
          <div className="rounded-md border border-slate-200 bg-slate-50/60 p-2.5">
            <p className="font-mono text-[11px] font-medium text-slate-800">
              Rule {feature.ruleId} · v{feature.thresholdVersion ?? '?'}
              {feature.pointName ? ` · Point: ${feature.pointName}` : ''}
            </p>
            {factEntries.length > 0 ? (
              <details className="mt-2">
                <summary className="disclosure-summary text-[11px] font-medium text-slate-700">
                  <span>Rule trigger values</span>
                </summary>
                <dl className="mt-1.5 grid grid-cols-2 gap-x-3 gap-y-1 border-t border-slate-200/80 pt-1.5 text-[11px]">
                  {factEntries.map(([key, value]) => (
                    <div key={key}>
                      <dt className="text-slate-500">{key}</dt>
                      <dd className="font-mono text-slate-800">
                        {typeof value === 'object' && value !== null
                          ? JSON.stringify(value)
                          : String(value ?? 'UNKNOWN')}
                      </dd>
                    </div>
                  ))}
                </dl>
              </details>
            ) : null}
          </div>
        ) : null}

        {feature.pointId && !alertDetailState.hasWeatherEvidence ? (
          <div className="rounded-md border border-sky-200 bg-sky-50/50 p-2.5">
            <p className="text-[10px] font-semibold uppercase tracking-wide text-sky-900">
              Sampled-location forecast evidence ({timeLabel})
            </p>
            <p className="mt-1 font-medium text-slate-900">
              {forecastSummary(linkedForecast)}
            </p>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center gap-2 pt-1">
          {feature.geometry ? (
            <Button
              type="button"
              size="sm"
              variant="secondary"
              leadingIcon={<TargetIcon />}
              onClick={onCenter}
            >
              Re-center
            </Button>
          ) : null}

          {isAlarm ? (
            <Button
              type="button"
              size="sm"
              variant={following ? 'primary' : 'secondary'}
              onClick={onToggleFollow}
            >
              {following ? 'Stop following' : 'Follow'}
            </Button>
          ) : null}

          {!embeddedHandlesCaseAction && canWrite && canOpenCase ? (
            <Button
              type="button"
              size="sm"
              variant="primary"
              onClick={onOpenCase}
              disabled={replay}
              title={
                replay
                  ? 'REPLAY is read-only. Case creation is disabled in this mode.'
                  : undefined
              }
            >
              Open case
            </Button>
          ) : null}

          {!embeddedHandlesCaseAction &&
          !canWrite &&
          canOpenCase &&
          writeDeniedReason ? (
            <p className="basis-full text-[11px] leading-relaxed text-slate-600">
              {writeDeniedReason}
            </p>
          ) : null}

          {!embeddedHandlesCaseAction &&
          replay &&
          canWrite &&
          canOpenCase ? (
            <p className="basis-full text-[11px] leading-relaxed text-slate-600">
              REPLAY is read-only. Case creation is disabled in this mode.
            </p>
          ) : null}

          {isAlarm && alertsTarget ? (
            <Link
              to={`/r/${regionCode}/alerts?alert=${encodeURIComponent(alertsTarget)}${
                mode === 'REPLAY' ? '&mode=REPLAY' : ''
              }`}
              className="rounded px-1.5 py-1 text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            >
              View in alerts
            </Link>
          ) : null}

          {feature.caseId ? (
            <Link
              to={`/r/${regionCode}/cases/${encodeURIComponent(feature.caseId)}${
                mode === 'REPLAY' ? '?mode=REPLAY' : ''
              }`}
              className="rounded px-1.5 py-1 text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            >
              View case
            </Link>
          ) : null}
        </div>

        {shouldEmbedAlertDetail ? (
          <AlertDetailPanel
            embedded
            regionId={regionId!}
            regionCode={regionCode}
            alertId={feature.alertId!}
            mode={mode}
            canCreate={effectiveCanCreate}
            onLoadedState={setAlertDetailState}
            onCreated={onCaseCreated}
          />
        ) : null}
      </div>
    </Panel>
  );
}
