/**
 * Per-provider freshness for the persistent strip.
 *
 * Everything here is derived from payloads a non-admin role can read:
 * `/regions`, `/regions/{id}/points`, `/regions/{id}/warnings` and the OWM
 * overlay manifest. `/admin/integrations` is deliberately not used: the map and
 * every region page are available to specialists and managers, so the strip
 * cannot depend on an admin-only telemetry endpoint.
 *
 * The rules are conservative (C-09):
 *  - an all-UNKNOWN input stays UNKNOWN, never FRESH;
 *  - a missing/failed provider never upgrades the overall state;
 *  - every timestamp shown comes from a real response field, otherwise the
 *    claim is omitted instead of invented.
 */
import type { Loadable } from '@/lib/loadable';
import type {
  FeedHealth,
  Mode,
  MonitoringPoint,
  OwmManifest,
  RegionWarningsResponse,
} from '@/lib/api';
import type { DataStatus } from '@/components/states/data-status';
import { normalizeFeedState, type FeedState } from '@/shell/feedStatus';
import { formatDateTime } from '@/lib/format';

export type ProviderRowKey = 'forecast' | 'overlay' | 'warnings';
export type RowState = FeedState;

export interface ProviderRow {
  key: ProviderRowKey;
  name: string;
  state: RowState;
  detail: string;
}

export interface RegionFreshnessInput {
  /** Non-null when the region UUID could not be resolved for this namespace. */
  regionFailure: string | null;
  points: Loadable<MonitoringPoint[]>;
  warnings: Loadable<RegionWarningsResponse>;
  manifest: Loadable<OwmManifest>;
}

function latestTimestamp(
  values: ReadonlyArray<string | null | undefined>,
): string | null {
  let best: { raw: string; ms: number } | null = null;
  for (const value of values) {
    if (!value) continue;
    const ms = Date.parse(value);
    if (!Number.isFinite(ms)) continue;
    if (best === null || ms > best.ms) best = { raw: value, ms };
  }
  return best?.raw ?? null;
}

function shorten(value: string, max = 120): string {
  const trimmed = value.trim().replace(/\s+/g, ' ');
  return trimmed.length > max ? `${trimmed.slice(0, max - 1)}…` : trimmed;
}

function failureText(label: string, failure: { message: string; status?: number }): string {
  const status = failure.status ? ` (HTTP ${failure.status})` : '';
  const unavailable =
    failure.status === 404
      ? ' The endpoint is not available in this build; its state is UNKNOWN, not empty.'
      : '';
  return `${label} request FAILED${status}: ${shorten(failure.message)}.${unavailable}`;
}

/** Worst-first, matching the backend's warning coverage precedence. */
const FEED_ORDER: Record<FeedState, number> = {
  FAILED: 4,
  UNKNOWN: 3,
  STALE: 2,
  PARTIAL: 1,
  FRESH: 0,
};

export function worstFeedState(states: readonly FeedState[]): FeedState {
  let worst: FeedState = 'FRESH';
  for (const state of states) {
    if (FEED_ORDER[state] > FEED_ORDER[worst]) worst = state;
  }
  return worst;
}

/**
 * A warning feed that declares coverage gaps is never presented as FRESH
 * (D-83): `coverage_state` describes the provider feed, not the gaps the same
 * response names. One implementation is shared by the integration-health strip
 * and the workspace legend so both tell the same story.
 *
 * A degraded or unknown state is never upgraded or downgraded here.
 */
export function conservativeWarningsState(
  state: FeedState,
  gapCount: number,
): FeedState {
  return state === 'FRESH' && gapCount > 0 ? 'PARTIAL' : state;
}

function unqueriedDetail(regionFailure: string): string {
  return `This provider was not queried: ${shorten(
    regionFailure,
  )} Its state is UNKNOWN and no empty all-clear is implied.`;
}

export function forecastRow(
  points: Loadable<MonitoringPoint[]>,
  regionFailure: string | null,
): ProviderRow {
  const base = { key: 'forecast' as const, name: 'Open-Meteo forecast' };
  if (regionFailure) {
    return { ...base, state: 'UNKNOWN', detail: unqueriedDetail(regionFailure) };
  }
  if (points.kind === 'idle' || points.kind === 'loading') {
    return {
      ...base,
      state: 'UNKNOWN',
      detail:
        'Monitoring-point freshness is loading. The forecast state is UNKNOWN until the response arrives.',
    };
  }
  if (points.kind === 'error') {
    return {
      ...base,
      state: 'FAILED',
      detail: `${failureText(
        'Monitoring-point',
        points.failure,
      )} Forecast state is UNKNOWN, not an absence of weather.`,
    };
  }

  const rows = points.data;
  if (rows.length === 0) {
    return {
      ...base,
      state: 'UNKNOWN',
      detail:
        'The API returned no monitoring points for this region. Forecast coverage is UNKNOWN, not zero hazards.',
    };
  }

  const present = rows.filter((row) => row.data_state === 'PRESENT').length;
  const noData = rows.length - present;
  const fresh = rows.filter((row) => row.freshness === 'FRESH').length;
  const stale = rows.filter((row) => row.freshness === 'STALE').length;
  const unknown = rows.filter((row) => row.freshness === 'UNKNOWN').length;
  const coverage =
    present === rows.length ? 'PRESENT' : present === 0 ? 'NO_DATA' : 'PARTIAL';

  const providers = Array.from(
    new Set(
      rows
        .map((row) => row.provider)
        .filter((provider): provider is string => Boolean(provider)),
    ),
  );
  const providerText =
    providers.length > 0
      ? providers.join(', ')
      : 'UNKNOWN (no point reported a provider)';

  let state: RowState;
  if (stale > 0) state = 'STALE';
  else if (fresh > 0 && unknown > 0) state = 'PARTIAL';
  else if (fresh > 0) state = 'FRESH';
  else state = 'UNKNOWN';

  const latest = latestTimestamp(rows.map((row) => row.last_fetched_at));
  const timestampText = latest
    ? `Latest forecast fetch ${formatDateTime(latest)}.`
    : 'No forecast fetch timestamp was returned.';

  const detail =
    `Providers: ${providerText}. Coverage ${coverage}: ${present} of ${rows.length} ` +
    `point(s) PRESENT, ${noData} NO_DATA. Freshness: ${fresh} FRESH / ${stale} STALE / ` +
    `${unknown} UNKNOWN. ${timestampText}` +
    (state === 'UNKNOWN' ? ' No point has verified freshness; this is not an all-clear.' : '');

  return { ...base, state, detail };
}

function gapLabel(status: FeedHealth): string {
  // A declared gap has no verified feed. "NONE/UNVERIFIED" is the backend's own
  // label; it is never rendered as zero warnings.
  return status === 'UNKNOWN' ? 'NONE/UNVERIFIED' : status;
}

export function warningsRow(
  warnings: Loadable<RegionWarningsResponse>,
  regionFailure: string | null,
  mode: Mode,
): ProviderRow {
  const base = { key: 'warnings' as const, name: 'Official warnings' };
  if (regionFailure) {
    return { ...base, state: 'UNKNOWN', detail: unqueriedDetail(regionFailure) };
  }
  if (warnings.kind === 'idle' || warnings.kind === 'loading') {
    return {
      ...base,
      state: 'UNKNOWN',
      detail:
        'Official warning coverage is loading. The provider state is UNKNOWN until the response arrives.',
    };
  }
  if (warnings.kind === 'error') {
    return {
      ...base,
      state: 'FAILED',
      detail: `${failureText(
        'Official-warning coverage',
        warnings.failure,
      )} Coverage is UNKNOWN; absence of warning data is not an absence of hazard.`,
    };
  }

  const response = warnings.data;
  if (response.mode !== mode) {
    return {
      ...base,
      state: 'FAILED',
      detail: `The warnings response is from the ${response.mode} namespace, not ${mode}. It is not displayed as ${mode}.`,
    };
  }

  const coverage = response.coverage;
  if (coverage.length === 0) {
    return {
      ...base,
      state: 'UNKNOWN',
      detail:
        'The API returned no per-provider coverage row for this region. Coverage is UNKNOWN; no all-clear is implied.',
    };
  }

  const national = coverage.filter((entry) => entry.national);
  const declared = normalizeFeedState(response.coverage_state);
  const state = worstFeedState([
    declared,
    ...national.map((entry) => normalizeFeedState(entry.status)),
  ]);
  // A region can have a healthy national feed and still have declared gaps.
  // That is PARTIAL coverage, never complete (D-83, shared with the legend).
  const adjusted: RowState = conservativeWarningsState(
    state,
    response.gaps.length,
  );

  const providerText = coverage
    .map((entry) => {
      const role = entry.national ? 'national' : 'overlay';
      const reason =
        entry.status !== 'OK' && entry.reason
          ? ` — ${shorten(entry.reason)}`
          : '';
      return `${entry.provider} (${role}) ${entry.status}${reason}`;
    })
    .join('; ');

  const gapText =
    response.gaps.length > 0
      ? `Coverage gaps (${response.gaps.length}): ${response.gaps
          .map((gap) => `${gap.country} ${gapLabel(gap.status)}`)
          .join(', ')}.`
      : 'No declared coverage gaps.';

  const latest = latestTimestamp(coverage.map((entry) => entry.last_success_at));
  const timestampText = latest
    ? `Latest successful warning run ${formatDateTime(latest)}.`
    : 'No successful warning-run timestamp was returned.';

  const detail =
    `Per provider: ${providerText}. ${gapText} ${timestampText} ` +
    'Absence of warning data is not an absence of hazard.';

  return { ...base, state: adjusted, detail };
}

export function overlayRow(manifest: Loadable<OwmManifest>): ProviderRow {
  const base = { key: 'overlay' as const, name: 'OpenWeatherMap overlay' };
  if (manifest.kind === 'idle' || manifest.kind === 'loading') {
    return {
      ...base,
      state: 'UNKNOWN',
      detail:
        'The overlay manifest is loading. Overlay state is UNKNOWN until the response arrives.',
    };
  }
  if (manifest.kind === 'error') {
    return {
      ...base,
      state: 'FAILED',
      detail: `${failureText(
        'Overlay manifest',
        manifest.failure,
      )} The raster overlay is OFFLINE; the basemap and record layers are unaffected.`,
    };
  }

  const health = manifest.data.health;
  if (!health.configured) {
    return {
      ...base,
      state: 'UNKNOWN',
      detail:
        'No OWM key is configured on the server, so the overlay is unavailable. This is UNKNOWN, not an empty weather field.',
    };
  }

  const state = normalizeFeedState(health.state);
  const parts = [
    `Provider state ${health.state}.`,
    'Overlay health is global, not region-scoped.',
    'Raster tiles only; never the source of record.',
  ];
  if (health.last_success_at) {
    parts.push(`Latest tile success ${formatDateTime(health.last_success_at)}.`);
  } else {
    parts.push('No successful tile has been fetched in this process.');
  }
  if (state !== 'FRESH' && health.last_error_at) {
    const reason = health.last_error_class ?? 'UNKNOWN';
    parts.push(`Last tile error ${formatDateTime(health.last_error_at)} (${reason}).`);
  }
  if (state === 'UNKNOWN') {
    parts.push('UNKNOWN is not an empty weather field.');
  }

  return { ...base, state, detail: parts.join(' ') };
}

export function buildProviderRows(
  input: RegionFreshnessInput,
  mode: Mode,
): ProviderRow[] {
  return [
    forecastRow(input.points, input.regionFailure),
    overlayRow(input.manifest),
    warningsRow(input.warnings, input.regionFailure, mode),
  ];
}

export type RegionPhase = 'loading' | 'ready' | 'not-found' | 'error';

/**
 * Cross-provider state. A single UNKNOWN provider among FRESH ones becomes
 * PARTIAL: the strip may not collapse a mixed picture into one reassuring badge.
 * A FAILED provider is an ERROR; all-UNKNOWN stays UNKNOWN.
 */
export function overallDataStatus(
  phase: RegionPhase,
  rows: readonly ProviderRow[],
): DataStatus {
  if (phase === 'error') return 'ERROR';
  if (phase === 'not-found') return 'UNKNOWN';

  const states = rows.map((row) => row.state);
  if (states.includes('FAILED')) return 'ERROR';
  if (states.every((state) => state === 'UNKNOWN')) return 'UNKNOWN';
  if (states.some((state) => state === 'UNKNOWN')) return 'PARTIAL';
  if (states.some((state) => state === 'STALE')) return 'STALE';
  if (states.some((state) => state === 'PARTIAL')) return 'PARTIAL';
  return 'FRESH';
}

const SHORT_LABEL: Record<ProviderRowKey, string> = {
  forecast: 'forecast',
  overlay: 'overlay',
  warnings: 'warnings',
};

/**
 * One-line integration-health summary (D-82).
 *
 * `FRESH` is presented as `Actual`; a degraded aggregate names every provider
 * that is not FRESH, so a failed/stale/partial feed is provable from the
 * surface without opening the detail popover. An all-unknown aggregate stays
 * the bare `UNKNOWN` (the providers are named in the popover).
 */
export function integrationHealthLabel(
  overall: DataStatus,
  rows: readonly ProviderRow[],
): string {
  if (overall === 'FRESH') return 'Actual';
  if (overall === 'LOADING') return 'LOADING';
  if (overall === 'UNKNOWN') return 'UNKNOWN';

  const degraded = Array.from(
    new Set(
      rows
        .filter((row) => row.state !== 'FRESH')
        .map((row) => SHORT_LABEL[row.key]),
    ),
  );
  return degraded.length > 0 ? `${overall} · ${degraded.join(', ')}` : overall;
}

export function freshnessSummaryText(
  regionName: string,
  mode: Mode,
  phase: RegionPhase,
  regionFailure: string | null,
  rows: readonly ProviderRow[],
): string {
  const namespace = mode === 'REPLAY' ? 'REPLAY namespace' : 'LIVE namespace';

  if (phase === 'loading') {
    const known = rows.filter((row) => row.state !== 'UNKNOWN');
    if (known.length === 0) {
      return `No provider has reported data yet for ${regionName}; provider state is loading (${namespace}). Every provider is UNKNOWN until its response arrives, and UNKNOWN is not an all-clear.`;
    }
    const knownStates = known
      .map((row) => `${SHORT_LABEL[row.key]} ${row.state}`)
      .join('; ');
    return `Provider state for ${regionName} (${namespace}) is still loading: ${knownStates} known, other providers UNKNOWN. UNKNOWN is not an all-clear.`;
  }
  if (phase === 'error') {
    return `No provider has reported data for ${regionName}: the region scope request FAILED (${
      regionFailure ?? 'no detail returned'
    }). Provider state is UNKNOWN, not an empty all-clear. Overlay health, where shown, is global and is not region coverage.`;
  }
  if (phase === 'not-found') {
    return `No provider has reported data for ${regionName}: ${
      regionFailure ?? 'the region is unavailable in this namespace'
    } Provider state is UNKNOWN, not an empty all-clear. Overlay health, where shown, is global and is not region coverage.`;
  }

  const states = rows
    .map((row) => `${SHORT_LABEL[row.key]} ${row.state}`)
    .join('; ');

  let text = `Provider state for ${regionName} (${namespace}): ${states}.`;
  if (rows.some((row) => row.state === 'UNKNOWN')) {
    text += ' An UNKNOWN provider is not an all-clear.';
  }
  if (rows.some((row) => row.state === 'FAILED')) {
    text += ' A FAILED provider is not shown as current.';
  }
  if (rows.some((row) => row.state === 'STALE')) {
    text += ' STALE means last-good data only.';
  }
  if (mode === 'REPLAY') {
    text += ' Replay rows are never presented as LIVE.';
  }
  return text;
}
