import { useEffect, useState } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Panel } from '@/components/ui/Panel';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  UnknownState,
} from '@/components/states';
import { RefreshIcon } from '@/components/ui/icons';
import {
  getPriorityWeights,
  getRegions,
  getThresholds,
  type Mode,
  type PriorityWeights,
  type PriorityWeightsState,
  type RegionRecord,
  type ThresholdListOut,
  type ThresholdOut,
} from '@/lib/api';
import {
  CoverageBanner,
  ForbiddenState,
  ModeSelect,
  NamespaceNote,
  UtcTime,
} from '@/admin/components';
import {
  ADMIN_INPUT_CLASS,
  ADMIN_LABEL_CLASS,
  describeError,
  formatCell,
  formatList,
  formatQuantity,
} from '@/admin/format';

function WeightValues({ weights }: { weights: PriorityWeights }) {
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-5">
      {(
        [
          ['severity', weights.severity],
          ['urgency', weights.urgency],
          ['stock_gap', weights.stock_gap],
          ['freshness', weights.freshness],
          ['sum', weights.sum],
        ] as const
      ).map(([key, value]) => (
        <div key={key}>
          <dt className="font-mono text-[10px] uppercase tracking-wide text-slate-500">
            {key}
          </dt>
          <dd className="font-mono text-slate-900">{formatQuantity(value, 3)}</dd>
        </div>
      ))}
    </dl>
  );
}

function ThresholdRow({ row }: { row: ThresholdOut }) {
  return (
    <tr className="align-top transition-colors hover:bg-slate-50/80">
      <th scope="row" className="px-2 py-2 text-left font-mono text-[11px] font-semibold text-slate-900">
        {row.rule_id}
      </th>
      <td className="px-2 py-2 font-mono text-[11px] text-slate-700">{row.metric}</td>
      <td className="px-2 py-2 text-xs text-slate-700">
        {formatCell(row.comparator)}
      </td>
      <td className="px-2 py-2 text-xs text-slate-800">
        {row.threshold_value === null
          ? '—'
          : formatQuantity(row.threshold_value, 3)}
      </td>
      <td className="px-2 py-2 text-xs text-slate-700">{row.window_hours} h</td>
      <td className="px-2 py-2 font-mono text-[11px] text-slate-700">
        {formatList(row.weather_codes)}
      </td>
      <td className="px-2 py-2 font-mono text-[11px] text-slate-700">
        {formatList(row.all_of_rule_ids)}
      </td>
      <td className="px-2 py-2 text-xs font-medium text-slate-800">{row.severity}</td>
      <td className="px-2 py-2">
        <Badge tone={row.enabled ? 'success' : 'neutral'}>
          {row.enabled ? 'ENABLED' : 'DISABLED'}
        </Badge>
      </td>
      <td className="px-2 py-2 text-xs text-slate-700">v{row.version}</td>
      <td className="px-2 py-2 text-xs text-slate-700">
        <UtcTime value={row.effective_from} />
      </td>
      <td className="px-2 py-2 text-xs text-slate-600">{formatCell(row.note)}</td>
    </tr>
  );
}

function ThresholdTable({
  rows,
  caption,
}: {
  rows: ThresholdOut[];
  caption: string;
}) {
  return (
    <div
      className="table-scroll"
      role="region"
      aria-label={caption}
      tabIndex={0}
    >
      <table className="w-full min-w-[1120px] border-collapse text-left text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
            <th scope="col" className="px-2 py-2 font-semibold">Rule ID</th>
            <th scope="col" className="px-2 py-2 font-semibold">Metric</th>
            <th scope="col" className="px-2 py-2 font-semibold">Comparator</th>
            <th scope="col" className="px-2 py-2 font-semibold">Threshold</th>
            <th scope="col" className="px-2 py-2 font-semibold">Window</th>
            <th scope="col" className="px-2 py-2 font-semibold">Weather codes</th>
            <th scope="col" className="px-2 py-2 font-semibold">All-of rules</th>
            <th scope="col" className="px-2 py-2 font-semibold">Severity</th>
            <th scope="col" className="px-2 py-2 font-semibold">Enabled</th>
            <th scope="col" className="px-2 py-2 font-semibold">Version</th>
            <th scope="col" className="px-2 py-2 font-semibold">Effective from</th>
            <th scope="col" className="px-2 py-2 font-semibold">Note</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.map((row) => (
            <ThresholdRow key={row.id} row={row} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * `/admin/thresholds` (P1-15, ADR-0010).
 *
 * Read-only in T1-17b: effective thresholds, rule coverage and optional
 * version history. No PUT control exists on this page. The priority-weights
 * block is read-only for the same reason.
 */
export function AdminThresholdsPage() {
  const [mode, setMode] = useState<Mode>('LIVE');
  const [regions, setRegions] = useState<RegionRecord[]>([]);
  const [regionId, setRegionId] = useState('');
  const [includeHistory, setIncludeHistory] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  const [regionsLoading, setRegionsLoading] = useState(true);
  const [regionsError, setRegionsError] = useState<unknown>(null);
  const [regionsMode, setRegionsMode] = useState<Mode | null>(null);

  const [thresholds, setThresholds] = useState<ThresholdListOut | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const [weights, setWeights] = useState<PriorityWeightsState | null>(null);
  const [weightsLoading, setWeightsLoading] = useState(true);
  const [weightsError, setWeightsError] = useState<unknown>(null);

  useEffect(() => {
    let cancelled = false;
    setRegionsLoading(true);
    setRegionsError(null);

    getRegions(mode)
      .then((payload) => {
        if (cancelled) return;
        setRegions(payload);
        setRegionId((current) => {
          if (payload.some((region) => region.id === current)) return current;
          return payload[0]?.id ?? '';
        });
        setRegionsMode(mode);
        setRegionsLoading(false);
      })
      .catch((failure: unknown) => {
        if (cancelled) return;
        setRegions([]);
        setRegionId('');
        setRegionsMode(mode);
        setRegionsError(failure);
        setRegionsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [mode, reloadKey]);

  useEffect(() => {
    // Wait until the region list belongs to the selected namespace: a region
    // id from the previous mode must never be paired with the new mode (C-04).
    if (!regionId || regionsMode !== mode) {
      setThresholds(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    setThresholds(null);

    getThresholds({
      region_id: regionId,
      mode,
      include_history: includeHistory,
    })
      .then((payload) => {
        if (cancelled) return;
        setThresholds(payload);
        setLoading(false);
      })
      .catch((failure: unknown) => {
        if (cancelled) return;
        setError(failure);
        setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [regionId, regionsMode, mode, includeHistory, reloadKey]);

  useEffect(() => {
    let cancelled = false;
    setWeightsLoading(true);
    setWeightsError(null);
    setWeights(null);

    getPriorityWeights(mode)
      .then((payload) => {
        if (cancelled) return;
        setWeights(payload);
        setWeightsLoading(false);
      })
      .catch((failure: unknown) => {
        if (cancelled) return;
        setWeightsError(failure);
        setWeightsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [mode, reloadKey]);

  function changeMode(next: Mode) {
    if (next === mode) return;
    // Drop everything that belongs to the old namespace before the new region
    // list arrives; the threshold effect is also gated on `regionsMode`.
    setMode(next);
    setRegions([]);
    setRegionId('');
    setRegionsMode(null);
    setRegionsLoading(true);
    setThresholds(null);
    setWeights(null);
    setError(null);
    setWeightsError(null);
  }

  function refresh() {
    setReloadKey((key) => key + 1);
  }

  const regionsFailure = regionsError === null ? null : describeError(regionsError);
  const failure = error === null ? null : describeError(error);
  const weightsFailure =
    weightsError === null ? null : describeError(weightsError);

  return (
    <div className="space-y-4">
      <Panel
        id="threshold-controls"
        title="Threshold scope"
        description="The values below are read-only in this build; there is no edit control."
        help="Thresholds are per region and per namespace."
        actions={
          <Button
            size="sm"
            variant="secondary"
            onClick={refresh}
            leadingIcon={<RefreshIcon />}
            disabled={loading}
          >
            Refresh
          </Button>
        }
      >
        <div className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <label htmlFor="threshold-region" className={ADMIN_LABEL_CLASS}>
              Region
              <select
                id="threshold-region"
                className={ADMIN_INPUT_CLASS}
                value={regionId}
                onChange={(event) => setRegionId(event.target.value)}
                disabled={regionsLoading || regions.length === 0}
              >
                {regions.length === 0 ? (
                  <option value="">No region available</option>
                ) : null}
                {regions.map((region) => (
                  <option key={region.id} value={region.id}>
                    {region.code} — {region.name}
                  </option>
                ))}
              </select>
            </label>

            <ModeSelect
              id="threshold-mode"
              value={mode}
              onChange={changeMode}
              label="Mode"
            />

            <label className="flex items-center gap-2 pt-5 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                checked={includeHistory}
                onChange={(event) => setIncludeHistory(event.target.checked)}
              />
              Include version history
            </label>
          </div>

          <NamespaceNote mode={mode} />

          {regionsLoading ? <LoadingState label="regions" /> : null}

          {!regionsLoading && regionsFailure ? (
            <ErrorState
              title="Regions not loaded"
              message={regionsFailure.message}
              requestId={regionsFailure.requestId}
              onRetry={refresh}
            />
          ) : null}

          {!regionsLoading && !regionsFailure && regions.length === 0 ? (
            <EmptyState
              title="No regions in your scope"
              description="The API returned no region you may inspect. This is an explicit empty scope, not a confirmation that no regions exist."
            />
          ) : null}
        </div>
      </Panel>

      {regionId && !regionsFailure ? (
        <Panel
          id="threshold-effective"
          title="Effective thresholds"
          help="The enabled threshold version in force per rule at the requested instant, plus the coverage state reported by the server."
        >
          <div className="space-y-3">
            {loading ? <LoadingState label="thresholds" /> : null}

            {!loading && thresholds ? (
              <>
                <CoverageBanner coverage={thresholds.coverage} />
                <p className="text-xs text-slate-500">
                  Resolved as of <UtcTime value={thresholds.as_of} /> ·{' '}
                  <span className="font-mono">{thresholds.mode}</span> namespace ·{' '}
                  {thresholds.effective.length} effective rule
                  {thresholds.effective.length === 1 ? '' : 's'}
                </p>

                {thresholds.effective.length === 0 ? (
                  <EmptyState
                    title="No effective threshold in force"
                    description="No enabled threshold version resolved for this region and instant. Rule alerts cannot be produced from thresholds that are not in force."
                  />
                ) : (
                  <ThresholdTable
                    rows={thresholds.effective}
                    caption={
                      'Effective thresholds for the selected region and namespace.'
                    }
                  />
                )}
              </>
            ) : null}

            {failure?.status === 403 ? (
              <ForbiddenState
                title="Thresholds are outside your region scope"
                description="The thresholds read is available to administrators and managers for their assigned regions only."
              />
            ) : null}

            {failure && failure.status !== 403 ? (
              <ErrorState
                title="Thresholds not loaded"
                message={failure.message}
                requestId={failure.requestId}
                onRetry={refresh}
              />
            ) : null}
          </div>
        </Panel>
      ) : null}

      {includeHistory && regionId && !regionsFailure && !failure ? (
        <Panel
          id="threshold-history"
          title="Version history"
          description="Append-only versions for the selected region and namespace, including future and disabled rows."
        >
          {loading ? <LoadingState label="threshold history" /> : null}

          {!loading && thresholds && thresholds.history !== null ? (
            thresholds.history.length === 0 ? (
              <UnknownState
                title="No threshold versions returned"
                description="The history was requested and the server returned an empty list. This is not a claim that thresholds never existed."
              />
            ) : (
              <ThresholdTable
                rows={thresholds.history}
                caption="Every threshold version for the selected region and namespace."
              />
            )
          ) : null}

          {!loading && thresholds && thresholds.history === null ? (
            <UnknownState
              title="Threshold history not included"
              description="History was requested but the response did not include it. Nothing is inferred from the effective list."
            />
          ) : null}
        </Panel>
      ) : null}

      <Panel
        id="priority-weights"
        title="Priority weights"
        description="Read-only here: publishing a new version is not part of T1-17b."
        help="Deterministic scoring weights."
      >
        <div className="space-y-3">
          {weightsLoading ? <LoadingState label="priority weights" /> : null}

          {!weightsLoading && weightsFailure?.status === 403 ? (
            <ForbiddenState
              title="Priority weights are restricted"
              description="The priority-weights read is available to administrators only."
            />
          ) : null}

          {!weightsLoading &&
          weightsFailure &&
          weightsFailure.status !== 403 ? (
            <ErrorState
              title="Priority weights not loaded"
              message={weightsFailure.message}
              requestId={weightsFailure.requestId}
              onRetry={refresh}
            />
          ) : null}

          {!weightsLoading && !weightsFailure && weights ? (
            <>
              <section aria-label="Active priority weights">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Active version
                </h3>
                {weights.active ? (
                  <div className="mt-1 space-y-1">
                    <p className="text-sm text-slate-900">
                      Version <span className="font-mono">v{weights.active.version}</span>
                      {' · '}
                      effective <UtcTime value={weights.active.effective_from} />
                      {' · '}
                      <Badge tone="success">ACTIVE</Badge>
                    </p>
                    <WeightValues weights={weights.active.weights} />
                    <p className="text-xs text-slate-600">
                      {formatCell(weights.active.note)}
                    </p>
                  </div>
                ) : (
                  <p className="mt-1 text-sm text-slate-700">
                    No published version is in force. Scoring uses the in-code
                    default weights with <span className="font-mono">weights_version = 0</span>.
                  </p>
                )}
              </section>

              <section aria-label="Default priority weights">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Default weights (DEFAULT_CONSTANT)
                </h3>
                <div className="mt-1">
                  <WeightValues weights={weights.default_weights} />
                </div>
              </section>

              <section aria-label="Priority weight versions">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Published versions
                </h3>
                {weights.versions.length === 0 ? (
                  <p className="mt-1 text-xs text-slate-600">
                    No published version exists for this namespace.
                  </p>
                ) : (
                  <div className="mt-1 overflow-x-auto">
                    <table className="w-full min-w-[720px] border-collapse text-left text-sm">
                      <caption className="sr-only">
                        Published priority weight versions for the selected namespace.
                      </caption>
                      <thead>
                        <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                          <th scope="col" className="px-2 py-2 font-semibold">Version</th>
                          <th scope="col" className="px-2 py-2 font-semibold">Active</th>
                          <th scope="col" className="px-2 py-2 font-semibold">Effective from</th>
                          <th scope="col" className="px-2 py-2 font-semibold">Severity</th>
                          <th scope="col" className="px-2 py-2 font-semibold">Urgency</th>
                          <th scope="col" className="px-2 py-2 font-semibold">Stock gap</th>
                          <th scope="col" className="px-2 py-2 font-semibold">Freshness</th>
                          <th scope="col" className="px-2 py-2 font-semibold">Sum</th>
                          <th scope="col" className="px-2 py-2 font-semibold">Note</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {weights.versions.map((version) => (
                          <tr key={version.id} className="align-top">
                            <th scope="row" className="px-2 py-2 text-left font-mono text-[11px] font-semibold text-slate-900">
                              v{version.version}
                            </th>
                            <td className="px-2 py-2">
                              {version.active ? (
                                <Badge tone="success">YES</Badge>
                              ) : (
                                <span className="text-xs text-slate-500">—</span>
                              )}
                            </td>
                            <td className="px-2 py-2 text-xs text-slate-700">
                              <UtcTime value={version.effective_from} />
                            </td>
                            <td className="px-2 py-2 font-mono text-xs">{formatQuantity(version.weights.severity, 3)}</td>
                            <td className="px-2 py-2 font-mono text-xs">{formatQuantity(version.weights.urgency, 3)}</td>
                            <td className="px-2 py-2 font-mono text-xs">{formatQuantity(version.weights.stock_gap, 3)}</td>
                            <td className="px-2 py-2 font-mono text-xs">{formatQuantity(version.weights.freshness, 3)}</td>
                            <td className="px-2 py-2 font-mono text-xs">{formatQuantity(version.weights.sum, 3)}</td>
                            <td className="px-2 py-2 text-xs text-slate-600">
                              {formatCell(version.note)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </>
          ) : null}
        </div>
      </Panel>
    </div>
  );
}
