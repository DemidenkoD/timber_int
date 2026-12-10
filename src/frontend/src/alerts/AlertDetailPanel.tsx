import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Panel } from '@/components/ui/Panel';
import { CloseIcon } from '@/components/ui/icons';
import { HelpTip } from '@/components/ui/HelpTip';
import { InternalAlertBadge, OfficialWarningBadge } from '@/components/ui/ModeBadges';
import { ErrorState, LoadingState } from '@/components/states';
import type { Mode } from '@/lib/api';
import {
  getAlertDetail,
  type AlertDetailResponse,
  type ClassificationSource,
  type ImpactCandidateSpecies,
  type ImpactMatchingOrder,
} from '@/lib/apiWorkspace';
import { formatDateTime } from '@/lib/format';
import {
  formatProviderSource,
  humanizeHazardClass,
  impactTierTone,
  wmoWeatherLabel,
} from '@/lib/formatLabels';
import { CreateCaseDialog, type OrderOption, type SpeciesOption } from '@/cases/CreateCaseDialog';

export interface AlertDetailLoadedState {
  loaded: boolean;
  hasWeatherEvidence: boolean;
  hasLinkedCase: boolean;
}

interface AlertDetailPanelProps {
  regionId: string;
  regionCode: string;
  alertId: string;
  mode?: Mode;
  canCreate: boolean;
  embedded?: boolean;
  onLoadedState?: (state: AlertDetailLoadedState) => void;
  onCreated?: () => void;
  onClose?: () => void;
}

type DetailState =
  | { kind: 'loading' }
  | { kind: 'ready'; data: AlertDetailResponse }
  | { kind: 'error'; message: string; requestId?: string };

const UNLOADED_STATE: AlertDetailLoadedState = {
  loaded: false,
  hasWeatherEvidence: false,
  hasLinkedCase: false,
};

function classificationLabel(source: ClassificationSource): string {
  if (source === 'RULE_THRESHOLD') return 'Rule threshold (immutable row/version)';
  if (source === 'EVENT_TYPE_MAP') return 'Official event-type map';
  return 'UNCLASSIFIED — rendered UNKNOWN';
}

function valueOrUnknown(value: number | null, unit: string): string {
  return value === null ? 'UNKNOWN' : `${value} ${unit}`;
}

function formatWeatherCode(code: number | null): string {
  if (code === null) return 'UNKNOWN';
  const label = wmoWeatherLabel(code);
  return label ? `${label} (${code})` : String(code);
}

function toSpeciesOption(candidate: ImpactCandidateSpecies): SpeciesOption {
  return {
    id: candidate.species_id,
    scientific_name: candidate.scientific_name,
    common_names: candidate.common_names,
    presence_status: candidate.presence_status,
  };
}

function toOrderOption(order: ImpactMatchingOrder): OrderOption {
  return {
    demand_id: order.demand_id,
    species_id: order.species_id,
    scope: order.scope,
    remaining: order.remaining,
    unit: order.unit,
    progress_state: order.progress_state,
  };
}

const ALERT_DETAIL_HELP =
  'Derived impact, weather evidence, candidate species and matching open orders. Display only — no score or compliance change. Creating a case is still checked by the server: CASE_OPEN, species presence and order scope.';

/**
 * Alert detail view used standalone on the Alerts screen and embedded inside
 * the workspace FeatureInspector (D-61, D-66).
 *
 * It reads the derived `impact` block from the server; it never re-derives a
 * tier/hazard, never invents a candidate species and never turns an unknown
 * into "no wood here".
 */
export function AlertDetailPanel({
  regionId,
  regionCode,
  alertId,
  mode = 'LIVE',
  canCreate,
  embedded = false,
  onLoadedState,
  onCreated,
  onClose,
}: AlertDetailPanelProps) {
  const [state, setState] = useState<DetailState>({ kind: 'loading' });
  const [reloadKey, setReloadKey] = useState(0);
  const [createOpen, setCreateOpen] = useState(false);

  const onLoadedStateRef = useRef(onLoadedState);
  onLoadedStateRef.current = onLoadedState;

  useEffect(() => {
    let cancelled = false;
    setState({ kind: 'loading' });
    getAlertDetail(regionId, alertId, mode)
      .then((data) => {
        if (cancelled) return;
        if (
          !data ||
          typeof data !== 'object' ||
          !data.alert ||
          typeof data.alert !== 'object' ||
          !data.alert.impact ||
          typeof data.alert.impact !== 'object'
        ) {
          setState({
            kind: 'error',
            message:
              'The alert detail response was malformed (no alert.impact block). The detail is UNKNOWN, not an empty alert.',
          });
          return;
        }
        setState({ kind: 'ready', data });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        const message =
          error instanceof Error
            ? error.message
            : 'The alert detail could not be loaded.';
        const requestId =
          error !== null &&
          typeof error === 'object' &&
          'requestId' in error &&
          typeof (error as { requestId?: unknown }).requestId === 'string'
            ? (error as { requestId: string }).requestId
            : undefined;
        setState({ kind: 'error', message, requestId });
      });
    return () => {
      cancelled = true;
    };
  }, [regionId, alertId, mode, reloadKey]);

  useEffect(() => {
    if (
      state.kind === 'ready' &&
      state.data &&
      state.data.alert &&
      state.data.alert.impact
    ) {
      onLoadedStateRef.current?.({
        loaded: true,
        hasWeatherEvidence: Boolean(state.data.alert.impact.weather_evidence),
        hasLinkedCase: Boolean(state.data.alert.impact.linked_case),
      });
    } else {
      onLoadedStateRef.current?.(UNLOADED_STATE);
    }
  }, [state]);

  useEffect(() => {
    return () => {
      onLoadedStateRef.current?.(UNLOADED_STATE);
    };
  }, []);

  const reopen = useCallback(() => {
    setReloadKey((value) => value + 1);
  }, []);

  const detail = state.kind === 'ready' ? state.data?.alert : null;
  const impact = detail?.impact ?? null;
  const hasValidPayload = Boolean(detail && impact);

  const candidateSpecies = useMemo(
    () =>
      impact && Array.isArray(impact.candidate_species)
        ? impact.candidate_species
        : [],
    [impact],
  );
  const matchingOrders = useMemo(
    () =>
      impact && Array.isArray(impact.matching_orders)
        ? impact.matching_orders
        : [],
    [impact],
  );
  const basisCodes = useMemo(
    () => (impact && Array.isArray(impact.basis) ? impact.basis : []),
    [impact],
  );

  const candidateOptions = useMemo(
    () => candidateSpecies.map(toSpeciesOption),
    [candidateSpecies],
  );
  const orderOptions = useMemo(
    () => matchingOrders.map(toOrderOption),
    [matchingOrders],
  );

  const replay = mode !== 'LIVE';
  const createDisabled = !canCreate || replay;
  const createDisabledTitle = replay
    ? 'REPLAY is read-only. Case creation is disabled in this mode.'
    : canCreate
      ? undefined
      : 'No CASE_OPEN permission; the server enforces this.';

  const renderSections = () => {
    if (!detail || !impact) {
      return (
        <ErrorState
          title="Alert detail UNKNOWN"
          message="The alert detail response was malformed (no alert.impact block). The detail is UNKNOWN, not an empty alert."
          onRetry={reopen}
        />
      );
    }

    const weather = impact.weather_evidence;

    return (
      <>
        {embedded ? (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge tone="neutral">
                {humanizeHazardClass(impact.hazard_class)}
              </Badge>
              <Badge tone={impactTierTone(impact.impact_tier)}>
                {impact.impact_tier}
              </Badge>
              {impact.context_only ? (
                <Badge tone="warning">CONTEXT ONLY</Badge>
              ) : null}
              {detail.alert_kind === 'INTERNAL' ? (
                <code className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[11px] text-slate-700">
                  {impact.rule_id ?? detail.alert_type} · v
                  {impact.threshold_version ?? 'UNKNOWN'}
                </code>
              ) : null}
            </div>
            <HelpTip label="Alert detail">{ALERT_DETAIL_HELP}</HelpTip>
          </div>
        ) : (
          <>
            <div>
              <h3 className="text-sm font-semibold text-slate-900">
                {detail.headline}
              </h3>
              <p className="mt-1 text-slate-700">
                {detail.description ?? 'Description UNKNOWN'}
              </p>
            </div>

            <dl className="grid gap-2 rounded-md border border-slate-200 bg-slate-50/70 p-3 sm:grid-cols-2">
              <div>
                <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  Type / status
                </dt>
                <dd className="mt-0.5 font-medium text-slate-900">
                  {detail.alert_type} · {detail.status}
                </dd>
              </div>
              <div>
                <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  Hazard class / derived tier
                </dt>
                <dd className="mt-0.5 flex flex-wrap items-center gap-1.5">
                  <Badge tone="neutral">
                    {humanizeHazardClass(impact.hazard_class)}
                  </Badge>
                  <Badge tone={impactTierTone(impact.impact_tier)}>
                    {impact.impact_tier}
                  </Badge>
                  {impact.context_only ? (
                    <Badge tone="warning">CONTEXT ONLY</Badge>
                  ) : null}
                </dd>
              </div>
              <div>
                <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  Validity
                </dt>
                <dd className="mt-0.5 text-slate-800">
                  {formatDateTime(detail.valid_from)} →{' '}
                  {detail.valid_to ? formatDateTime(detail.valid_to) : 'UNKNOWN'}
                </dd>
              </div>
              <div>
                <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  Provider / source
                </dt>
                <dd className="mt-0.5 text-slate-800">
                  {formatProviderSource(detail.provider, detail.source)}
                </dd>
              </div>
              <div>
                <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  Freshness / mode
                </dt>
                <dd className="mt-0.5 text-slate-800">
                  {detail.mode} · fetched {formatDateTime(detail.fetched_at)}
                  {detail.stale ? ' · STALE' : ''}
                  {detail.partial ? ' · PARTIAL' : ''}
                  {detail.expiry_unknown ? ' · EXPIRY UNKNOWN' : ''}
                </dd>
              </div>
              {detail.alert_kind === 'INTERNAL' ? (
                <div>
                  <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                    Rule / version
                  </dt>
                  <dd className="mt-0.5 font-mono text-[11px] text-slate-800">
                    {impact.rule_id ?? detail.alert_type} · v
                    {impact.threshold_version ?? 'UNKNOWN'}
                  </dd>
                </div>
              ) : null}
            </dl>
          </>
        )}

        <section
          aria-labelledby="alert-derivation-basis"
          className="rounded-md border border-slate-200 bg-white p-3"
        >
          <div className="flex items-center gap-1.5">
            <h4
              id="alert-derivation-basis"
              className="text-[10px] font-semibold uppercase tracking-wide text-slate-500"
            >
              Derivation basis
            </h4>
            <HelpTip label="Derivation basis">
              Every derived class/tier claim cites its server basis here, so
              an official warning can be audited without re-deriving it in
              the browser.
            </HelpTip>
          </div>
          {basisCodes.length === 0 ? (
            <p className="mt-2 text-[11px] font-medium text-slate-800">
              UNKNOWN — the server returned no basis codes.
            </p>
          ) : (
            <ul className="mt-2 flex flex-wrap gap-1.5">
              {basisCodes.map((code) => (
                <li key={code}>
                  <code className="rounded border border-slate-300 bg-slate-50 px-1.5 py-0.5 font-mono text-[10px] text-slate-800">
                    {code}
                  </code>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section
          aria-labelledby="alert-weather-evidence"
          className="rounded-md border border-slate-200 bg-white p-3"
        >
          <h4
            id="alert-weather-evidence"
            className="text-[10px] font-semibold uppercase tracking-wide text-slate-500"
          >
            Weather evidence
          </h4>
          {weather ? (
            <div className="mt-2 space-y-2">
              <p className="text-slate-800">
                {formatProviderSource(weather.provider)} · point{' '}
                {weather.point_name} · fetched{' '}
                {formatDateTime(weather.fetched_at)}
              </p>
              <p className="text-slate-600">
                Valid {formatDateTime(weather.valid_from)} →{' '}
                {weather.valid_to ? formatDateTime(weather.valid_to) : 'UNKNOWN'}
              </p>
              <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                <div>
                  <dt className="text-slate-500">Temperature</dt>
                  <dd>{valueOrUnknown(weather.values.temperature_c, '°C')}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Wind speed</dt>
                  <dd>{valueOrUnknown(weather.values.wind_speed_kmh, 'km/h')}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Wind gust</dt>
                  <dd>{valueOrUnknown(weather.values.wind_gust_kmh, 'km/h')}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Precipitation</dt>
                  <dd>{valueOrUnknown(weather.values.precipitation_mm, 'mm')}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Weather code</dt>
                  <dd>{formatWeatherCode(weather.values.weather_code)}</dd>
                </div>
              </dl>
            </div>
          ) : (
            <p className="mt-2 text-slate-700">
              Weather evidence: <span className="font-semibold">null</span>
              {detail.alert_kind === 'OFFICIAL'
                ? ' — an official warning is provider-issued; no forecast produced it.'
                : ' — no monitoring point is cited, so the evidence is UNKNOWN.'}
            </p>
          )}
        </section>

        <section
          aria-labelledby="alert-candidates"
          className="rounded-md border border-slate-200 bg-white p-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4
              id="alert-candidates"
              className="text-[10px] font-semibold uppercase tracking-wide text-slate-500"
            >
              Candidate species
            </h4>
            <Badge tone="neutral">{candidateSpecies.length} listed</Badge>
          </div>
          {!impact.presence_known ? (
            <p className="mt-2 rounded border border-amber-300 bg-amber-50 px-2.5 py-2 text-[11px] font-medium text-amber-950">
              Presence UNKNOWN: this region has no catalogue presence rows in
              the response. That is not evidence that no wood exists here.
            </p>
          ) : null}
          <p className="mt-2 text-[11px] leading-relaxed text-slate-600">
            {impact.note}
          </p>
          {candidateSpecies.length === 0 ? (
            <p className="mt-2 text-[11px] font-medium text-slate-700">
              No candidate species are listed in this response; the note
              above explains why. This is not an all-clear.
            </p>
          ) : (
            <div
              className="table-scroll mt-2"
              role="region"
              aria-label="Candidate species table"
              tabIndex={0}
            >
              <table className="w-full min-w-[520px] border-collapse text-left text-[11px]">
                <thead>
                  <tr className="border-b border-slate-200 text-[10px] uppercase tracking-wide text-slate-500">
                    <th scope="col" className="px-2 py-1.5 font-semibold">
                      Species
                    </th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">
                      Presence
                    </th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">
                      Susceptibility
                    </th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">
                      Active orders
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {candidateSpecies.map((candidate) => (
                    <tr
                      key={candidate.species_id}
                      className="border-b border-slate-100"
                    >
                      <td className="px-2 py-1.5">
                        <span className="font-medium text-slate-900">
                          {candidate.scientific_name}
                        </span>
                        {candidate.common_name ? (
                          <span className="block text-[10px] text-slate-500">
                            {candidate.common_name}
                          </span>
                        ) : null}
                      </td>
                      <td className="px-2 py-1.5">{candidate.presence_status}</td>
                      <td className="px-2 py-1.5">
                        {candidate.susceptibility === 'UNKNOWN' ? (
                          <Badge tone="neutral">UNKNOWN</Badge>
                        ) : (
                          candidate.susceptibility
                        )}
                      </td>
                      <td className="px-2 py-1.5">
                        {candidate.active_order_ids.length}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {impact.excluded_unknown_presence > 0 ||
          impact.excluded_unknown_susceptibility > 0 ? (
            <p className="mt-2 text-[10px] text-slate-500">
              Excluded as UNKNOWN: {impact.excluded_unknown_presence}{' '}
              presence row(s), {impact.excluded_unknown_susceptibility}{' '}
              susceptibility row(s). Unknown is counted, not treated as
              absent.
            </p>
          ) : null}
        </section>

        <section
          aria-labelledby="alert-matching-orders"
          className="rounded-md border border-slate-200 bg-white p-3"
        >
          <h4
            id="alert-matching-orders"
            className="text-[10px] font-semibold uppercase tracking-wide text-slate-500"
          >
            Matching open orders
          </h4>
          {matchingOrders.length === 0 ? (
            <p className="mt-2 text-[11px] text-slate-700">
              No ACTIVE order matches this alert&apos;s species. Remaining
              volume is UNKNOWN, not zero.
            </p>
          ) : (
            <div
              className="table-scroll mt-2"
              role="region"
              aria-label="Matching orders table"
              tabIndex={0}
            >
              <table className="w-full min-w-[560px] border-collapse text-left text-[11px]">
                <thead>
                  <tr className="border-b border-slate-200 text-[10px] uppercase tracking-wide text-slate-500">
                    <th scope="col" className="px-2 py-1.5 font-semibold">
                      Scope
                    </th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">
                      Period
                    </th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">
                      Target
                    </th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">
                      Remaining
                    </th>
                    <th scope="col" className="px-2 py-1.5 font-semibold">
                      Progress
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {matchingOrders.map((order) => {
                    const unknown = order.progress_state === 'UNKNOWN';
                    const over =
                      !unknown &&
                      order.remaining !== null &&
                      order.remaining < 0;
                    return (
                      <tr
                        key={order.demand_id}
                        className="border-b border-slate-100"
                      >
                        <td className="px-2 py-1.5">{order.scope}</td>
                        <td className="px-2 py-1.5">
                          {order.period} · {order.period_start}
                        </td>
                        <td className="px-2 py-1.5">
                          {order.target} {order.unit}
                        </td>
                        <td className="px-2 py-1.5">
                          {unknown || order.remaining === null ? (
                            <span aria-label="remaining UNKNOWN">—</span>
                          ) : (
                            <span
                              className={
                                over ? 'font-semibold text-amber-900' : ''
                              }
                            >
                              {order.remaining} {order.unit}
                              {over ? ' · OVER ORDER' : ''}
                            </span>
                          )}
                        </td>
                        <td className="px-2 py-1.5">{order.progress_state}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {detail.attribution ? (
          <p className="rounded-md border border-slate-200 bg-slate-50/70 px-3 py-2 text-[11px] text-slate-700">
            <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
              Attribution:{' '}
            </span>
            <span className="text-slate-800">{detail.attribution}</span>
          </p>
        ) : null}

        <details className="rounded-md border border-slate-200 bg-slate-50/70 px-3 py-2">
          <summary className="disclosure-summary text-[11px] font-semibold uppercase tracking-wide text-slate-600">
            <span>Technical provenance &amp; derivation details</span>
          </summary>
          <dl className="mt-2 grid gap-2 border-t border-slate-200/80 pt-2 sm:grid-cols-2">
            <div>
              <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                Classification source
              </dt>
              <dd className="mt-0.5 text-slate-800">
                {impact.classification_source} ·{' '}
                {classificationLabel(impact.classification_source)}
              </dd>
            </div>
            <div>
              <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                Source record ID
              </dt>
              <dd className="mt-0.5 font-mono text-[11px] text-slate-800">
                {detail.source_record_id ?? 'UNKNOWN'}
              </dd>
            </div>
            {detail.alert_kind === 'INTERNAL' ? (
              <div>
                <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  Threshold ID
                </dt>
                <dd className="mt-0.5 font-mono text-[11px] text-slate-800">
                  threshold {impact.threshold_id ?? 'UNKNOWN'} · v
                  {impact.threshold_version ?? 'UNKNOWN'}
                </dd>
              </div>
            ) : null}
            {weather ? (
              <div>
                <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  Weather ingestion run
                </dt>
                <dd className="mt-0.5 font-mono text-[11px] text-slate-800">
                  ingestion run {weather.ingestion_run_id ?? 'UNKNOWN'}
                </dd>
              </div>
            ) : null}
          </dl>
        </details>

        <div className="flex flex-wrap items-center gap-2 border-t border-slate-200 pt-3">
          {impact.linked_case ? (
            <Link
              to={`/r/${regionCode}/cases/${encodeURIComponent(
                impact.linked_case.id,
              )}${mode === 'REPLAY' ? '?mode=REPLAY' : ''}`}
              className="inline-flex min-h-8 items-center rounded-md bg-brand-700 px-3 text-xs font-medium text-white shadow-sm hover:bg-brand-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            >
              Open case {impact.linked_case.reference}
            </Link>
          ) : (
            <>
              <Button
                type="button"
                size="sm"
                onClick={() => setCreateOpen(true)}
                disabled={createDisabled}
                title={createDisabledTitle}
              >
                Create case
              </Button>
              {replay ? (
                <p className="text-[11px] text-slate-500">
                  REPLAY is read-only. Case creation is disabled in this mode.
                </p>
              ) : !canCreate ? (
                <p className="text-[11px] text-slate-500">
                  Create case is disabled: no CASE_OPEN permission. The server
                  would refuse it.
                </p>
              ) : null}
            </>
          )}
        </div>
      </>
    );
  };

  return (
    <>
      {embedded ? (
        state.kind === 'loading' ? (
          <section
            aria-label="Alert detail"
            className="mt-4 border-t border-slate-200 pt-4 text-xs"
          >
            <LoadingState label="alert detail" />
          </section>
        ) : state.kind === 'error' || !hasValidPayload ? (
          <section
            aria-label="Alert detail"
            className="mt-4 border-t border-slate-200 pt-4 text-xs"
          >
            <ErrorState
              title="Alert detail UNKNOWN"
              message={
                state.kind === 'error'
                  ? state.message
                  : 'The alert detail response was malformed (no alert.impact block). The detail is UNKNOWN, not an empty alert.'
              }
              requestId={state.kind === 'error' ? state.requestId : undefined}
              onRetry={reopen}
            />
          </section>
        ) : (
          <section
            aria-label="Alert detail"
            data-testid="alert-detail-body"
            className="mt-4 space-y-4 border-t border-slate-200 pt-4 text-xs"
          >
            {renderSections()}
          </section>
        )
      ) : (
        <Panel
          id="alert-detail"
          title="Alert detail"
          help={ALERT_DETAIL_HELP}
          actions={
            <div className="flex items-center gap-2">
              {detail ? (
                detail.alert_kind === 'INTERNAL' ? (
                  <InternalAlertBadge />
                ) : (
                  <OfficialWarningBadge />
                )
              ) : null}
              {onClose ? (
                <button
                  type="button"
                  onClick={onClose}
                  aria-label="Close alert detail"
                  className="rounded p-1 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                >
                  <CloseIcon />
                </button>
              ) : null}
            </div>
          }
        >
          {state.kind === 'loading' ? (
            <LoadingState label="alert detail" />
          ) : state.kind === 'error' || !hasValidPayload ? (
            <div>
              <ErrorState
                title="Alert detail UNKNOWN"
                message={
                  state.kind === 'error'
                    ? state.message
                    : 'The alert detail response was malformed (no alert.impact block). The detail is UNKNOWN, not an empty alert.'
                }
                requestId={state.kind === 'error' ? state.requestId : undefined}
                onRetry={reopen}
              />
            </div>
          ) : (
            <div className="space-y-4 text-xs" data-testid="alert-detail-body">
              {renderSections()}
            </div>
          )}
        </Panel>
      )}

      {createOpen && hasValidPayload ? (
        <CreateCaseDialog
          regionId={regionId}
          regionCode={regionCode}
          mode={mode}
          alertId={alertId}
          canCreate={canCreate}
          initialSpeciesIds={candidateOptions.map((option) => option.id)}
          speciesOptions={
            candidateOptions.length > 0 ? candidateOptions : undefined
          }
          orders={orderOptions}
          onClose={() => setCreateOpen(false)}
          onCreated={() => {
            reopen();
            onCreated?.();
          }}
        />
      ) : null}
    </>
  );
}
