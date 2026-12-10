import type {
  CaseRecord,
  FeedHealth,
  RegionAlertsResponse,
  RegionWarningsResponse,
  ScoreState,
} from '@/lib/api';
import { normalizeFeedState, type FeedState } from '@/shell/feedStatus';
import { statusLabel } from '@/shell/statusLabel';

export type { FeedState };
export { normalizeFeedState, statusLabel };

export function normalizeCoverageState(raw: FeedHealth | string | null | undefined): FeedState {
  return normalizeFeedState(raw);
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return 'UNKNOWN';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'UNKNOWN';
  return `${date.toISOString().slice(0, 16).replace('T', ' ')} UTC`;
}

export function formatAge(value: string | null | undefined, now: number): string {
  if (!value) return 'UNKNOWN';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'UNKNOWN';
  const minutes = Math.max(0, Math.floor((now - date.getTime()) / 60_000));
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours} h`;
  const days = Math.floor(hours / 24);
  return `${days} d`;
}

export interface ScoreDisplay {
  state: ScoreState;
  /** Never a numeric placeholder when the state is UNKNOWN. */
  text: string;
  confidenceText: string;
  tone: 'success' | 'warning' | 'neutral';
}

export function scoreDisplay(caseRecord: CaseRecord): ScoreDisplay {
  const components = caseRecord.priority_components;
  const state: ScoreState = components?.score_state ?? 'UNKNOWN';

  if (state === 'UNKNOWN') {
    return {
      state,
      text: 'UNKNOWN',
      confidenceText:
        components === null
          ? 'Confidence UNKNOWN'
          : `Confidence ${formatConfidence(components.confidence)}`,
      tone: 'neutral',
    };
  }

  const score =
    typeof components?.score === 'number'
      ? components.score
      : caseRecord.priority_score;
  return {
    state,
    text: Number.isFinite(score) ? score.toFixed(1) : 'UNKNOWN',
    confidenceText: `Confidence ${formatConfidence(
      components?.confidence ?? caseRecord.confidence,
    )}`,
    tone: state === 'COMPUTED' ? 'success' : 'warning',
  };
}

function formatConfidence(value: number): string {
  if (!Number.isFinite(value)) return 'UNKNOWN';
  return `${Math.round(value * 100)}%`;
}

export type CaseSeverity = 'LOW' | 'MEDIUM' | 'HIGH' | 'EXTREME' | 'UNKNOWN';

export function caseSeverity(caseRecord: CaseRecord): CaseSeverity {
  const level = caseRecord.priority_components?.severity_level;
  return level ?? 'UNKNOWN';
}

/**
 * Priority descending, then age ascending (older first). A case whose score
 * state is UNKNOWN is sorted after every scored case: its scalar placeholder is
 * not a real priority and must not be read as "lowest risk".
 */
export function compareCases(a: CaseRecord, b: CaseRecord): number {
  const aKnown = (a.priority_components?.score_state ?? 'UNKNOWN') !== 'UNKNOWN';
  const bKnown = (b.priority_components?.score_state ?? 'UNKNOWN') !== 'UNKNOWN';
  if (aKnown !== bKnown) return aKnown ? -1 : 1;

  if (aKnown) {
    const delta = b.priority_score - a.priority_score;
    if (Math.abs(delta) > 1e-9) return delta;
  }

  const aCreated = a.created_at ? Date.parse(a.created_at) : Number.NaN;
  const bCreated = b.created_at ? Date.parse(b.created_at) : Number.NaN;
  const aHasDate = Number.isFinite(aCreated);
  const bHasDate = Number.isFinite(bCreated);
  if (aHasDate && bHasDate && aCreated !== bCreated) return aCreated - bCreated;
  if (aHasDate !== bHasDate) return aHasDate ? -1 : 1;

  return a.id.localeCompare(b.id);
}

/**
 * Open cases = the server's derived `outcome === 'ONGOING'` (D-64), the same
 * value `/overview/overview` counts in `kpis.open_cases`. It is deliberately
 * *not* re-derived from `status`: `REJECTED` and `UNAVAILABLE` are non-terminal
 * statuses whose derived outcome is `FAILED`, so a status test would report
 * them as open and the region workspace would disagree with the Global tab.
 */
export function countOpenCases(items: readonly CaseRecord[]): number {
  return items.filter((item) => item.outcome === 'ONGOING').length;
}

export interface CountResult {
  state: 'KNOWN' | 'PARTIAL' | 'UNKNOWN';
  value: number | null;
  note: string;
}

/**
 * Official-warning count. A missing/unknown coverage state is never rendered
 * as zero: `0` is only shown when the provider reports an OK feed *and* the
 * response contains no active warnings.
 *
 * Disaster-overlay rows (`category = DISASTER_OVERLAY`, e.g. GDACS) are
 * context, never national coverage (specs/07 §5.1, contract §3.3, ADR-0018
 * §4.3). They are excluded from the count and named in the note so an assigned
 * overlay point cannot inflate "Official warnings".
 */
export function countOfficialWarnings(
  response: RegionWarningsResponse | null,
): CountResult {
  if (response === null) {
    return {
      state: 'UNKNOWN',
      value: null,
      note: 'No official-warning response has been received. Coverage is UNKNOWN.',
    };
  }

  const isActive = (warning: RegionWarningsResponse['warnings'][number]) =>
    warning.status === 'ACTIVE' || warning.status === 'UPDATED';
  const activeNational = response.warnings.filter(
    (warning) =>
      isActive(warning) && warning.category !== 'DISASTER_OVERLAY',
  ).length;
  const activeOverlay = response.warnings.filter(
    (warning) => isActive(warning) && warning.category === 'DISASTER_OVERLAY',
  ).length;
  const coverage = normalizeCoverageState(response.coverage_state);

  if (coverage === 'UNKNOWN') {
    return {
      state: 'UNKNOWN',
      value: null,
      note: `${response.coverage_banner || 'Provider coverage is unknown.'} No all-clear is implied.`,
    };
  }
  if (coverage === 'FAILED' && response.warnings.length === 0) {
    return {
      state: 'UNKNOWN',
      value: null,
      note: 'The official-warning feed failed and no last-good records exist. This is not zero warnings.',
    };
  }

  const overlayNote =
    activeOverlay > 0
      ? ` ${activeOverlay} disaster-overlay event(s) are context and are not counted here.`
      : '';
  return {
    state: coverage === 'FRESH' ? 'KNOWN' : 'PARTIAL',
    value: activeNational,
    note:
      coverage === 'FRESH'
        ? `Coverage ${response.coverage_state}. ${activeNational} active national warning(s) in the response.${overlayNote}`
        : `Coverage ${response.coverage_state}: the count may be incomplete.${overlayNote}`,
  };
}

export interface ProviderFreshness {
  key: string;
  provider: string;
  state: FeedState;
  detail: string;
  lastSuccessAt: string | null;
  source: string;
}

/**
 * Active internal-alert count. Both ACTIVE and UPDATED are live states, so the
 * KPI counts them together. A failed/missing response is UNKNOWN, never 0: only
 * a delivered payload can report zero alerts, and even then the absence of
 * alerts is not evidence of safe conditions.
 */
export function countInternalAlerts(
  response: RegionAlertsResponse | null,
): CountResult {
  if (response === null) {
    return {
      state: 'UNKNOWN',
      value: null,
      note: 'No internal-alert response has been received. Active internal alerts are UNKNOWN — not zero alerts.',
    };
  }

  const active = response.items.filter(
    (alert) => alert.status === 'ACTIVE' || alert.status === 'UPDATED',
  ).length;

  return {
    state: 'KNOWN',
    value: active,
    note: `ACTIVE + UPDATED rule alerts, generated ${formatDateTime(
      response.generated_at,
    )}. Absence of alerts is not evidence of safe conditions.`,
  };
}

export function countStaleFeeds(providers: readonly ProviderFreshness[]): CountResult {
  if (providers.length === 0) {
    return {
      state: 'UNKNOWN',
      value: null,
      note: 'No provider freshness has been reported. Stale feeds cannot be counted.',
    };
  }
  const unknown = providers.filter((provider) => provider.state === 'UNKNOWN').length;
  const stale = providers.filter(
    (provider) => provider.state === 'STALE' || provider.state === 'FAILED',
  ).length;

  if (unknown === providers.length) {
    return {
      state: 'UNKNOWN',
      value: null,
      note: 'Every provider freshness state is UNKNOWN. This is not zero stale feeds.',
    };
  }

  return {
    state: unknown > 0 ? 'PARTIAL' : 'KNOWN',
    value: stale,
    note:
      unknown > 0
        ? `${stale} stale/failed of ${providers.length - unknown} known provider(s); ${unknown} provider(s) UNKNOWN.`
        : `${stale} stale/failed provider(s) of ${providers.length}.`,
  };
}
