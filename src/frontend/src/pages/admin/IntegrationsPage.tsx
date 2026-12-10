import { useEffect, useState } from 'react';
import { Button } from '@/components/ui/Button';
import { Panel } from '@/components/ui/Panel';
import { ErrorState, LoadingState, UnknownState } from '@/components/states';
import { RefreshIcon } from '@/components/ui/icons';
import {
  getIntegrationHealth,
  type IntegrationHealth,
  type Mode,
} from '@/lib/api';
import {
  ForbiddenState,
  ModeSelect,
  NamespaceNote,
  ProviderFreshnessBadge,
  ProviderStatusBadge,
  UtcTime,
} from '@/admin/components';
import { describeError, formatCell } from '@/admin/format';

/**
 * `/admin/integrations` (P1-15, HEALTH-01).
 *
 * Read-only provider telemetry. `UNKNOWN` is neutral and dashed; `OK` is green
 * only when the backend reports it, and an empty provider list is an explicit
 * unknown state rather than an all-clear. No provider is contacted here.
 */
export function AdminIntegrationsPage() {
  const [mode, setMode] = useState<Mode>('LIVE');
  const [reloadKey, setReloadKey] = useState(0);
  const [health, setHealth] = useState<IntegrationHealth | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);

    getIntegrationHealth(mode)
      .then((payload) => {
        if (cancelled) return;
        setHealth(payload);
        setLoading(false);
      })
      .catch((failure: unknown) => {
        if (cancelled) return;
        setHealth(null);
        setError(failure);
        setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [mode, reloadKey]);

  function changeMode(next: Mode) {
    if (next === mode) return;
    // Drop the previous namespace's rows immediately (C-04): the new mode is
    // never rendered under the old data.
    setMode(next);
    setHealth(null);
    setError(null);
    setLoading(true);
  }

  function refresh() {
    setLoading(true);
    setReloadKey((key) => key + 1);
  }

  const failure = error === null ? null : describeError(error);
  const forbidden = failure?.status === 403;

  return (
    <div className="space-y-4">
      <Panel
        id="integration-health"
        title="Integrations & jobs"
        help="Provider status, last successful run, record counts and safe error codes for one data namespace."
        actions={
          <div className="flex flex-wrap items-end gap-2">
            <ModeSelect
              id="integrations-mode"
              value={mode}
              onChange={changeMode}
              label="Namespace"
            />
            <Button
              size="sm"
              variant="secondary"
              onClick={refresh}
              leadingIcon={<RefreshIcon />}
              disabled={loading}
            >
              Refresh
            </Button>
          </div>
        }
      >
        <div className="space-y-3">
          <NamespaceNote mode={mode} />

          {loading ? <LoadingState label="integration health" /> : null}

          {!loading && forbidden ? (
            <ForbiddenState
              title="Integration health is restricted"
              description="Provider telemetry is available to administrators only. Other screens continue to work with their own scoped data."
            />
          ) : null}

          {!loading && !forbidden && failure ? (
            <ErrorState
              title="Integration health not loaded"
              message={failure.message}
              requestId={failure.requestId}
              onRetry={refresh}
            />
          ) : null}

          {!loading && !failure && health ? (
            <>
              <p className="text-xs text-slate-500">
                Snapshot generated <UtcTime value={health.generated_at} /> ·{' '}
                <span className="font-mono">{health.mode}</span> namespace ·{' '}
                {health.providers.length} provider
                {health.providers.length === 1 ? '' : 's'}
              </p>

              {health.providers.length === 0 ? (
                <UnknownState
                  title="No provider telemetry reported"
                  description="The integrations endpoint returned no provider rows. No provider coverage is confirmed and none is reported healthy."
                />
              ) : (
                <div
                  className="table-scroll"
                  role="region"
                  aria-label="Integration health table"
                  tabIndex={0}
                >
                  <table className="w-full min-w-[980px] border-collapse text-left text-sm">
                    <caption className="sr-only">
                      Provider health for the {health.mode} namespace. UNKNOWN is
                      not an all-clear.
                    </caption>
                    <thead>
                      <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                        <th scope="col" className="px-2 py-2 font-semibold">Provider</th>
                        <th scope="col" className="px-2 py-2 font-semibold">Kind</th>
                        <th scope="col" className="px-2 py-2 font-semibold">Status</th>
                        <th scope="col" className="px-2 py-2 font-semibold">Freshness</th>
                        <th scope="col" className="px-2 py-2 font-semibold">Last success</th>
                        <th scope="col" className="px-2 py-2 font-semibold">Last attempt</th>
                        <th scope="col" className="px-2 py-2 font-semibold">Last error code</th>
                        <th scope="col" className="px-2 py-2 font-semibold">Records last run</th>
                        <th scope="col" className="px-2 py-2 font-semibold">Note</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {health.providers.map((provider) => (
                        <tr
                          key={`${provider.kind}:${provider.provider}`}
                          className="align-top transition-colors hover:bg-slate-50/80"
                        >
                          <th scope="row" className="px-2 py-2 text-left font-mono text-[12px] font-semibold text-slate-900">
                            {provider.provider}
                          </th>
                          <td className="px-2 py-2 text-xs text-slate-600">{provider.kind}</td>
                          <td className="px-2 py-2">
                            <ProviderStatusBadge status={provider.status} />
                          </td>
                          <td className="px-2 py-2">
                            <ProviderFreshnessBadge freshness={provider.freshness} />
                          </td>
                          <td className="px-2 py-2 text-xs text-slate-700">
                            <UtcTime value={provider.last_success_at} />
                          </td>
                          <td className="px-2 py-2 text-xs text-slate-700">
                            <UtcTime value={provider.last_attempt_at} />
                          </td>
                          <td className="px-2 py-2 font-mono text-[11px] text-slate-700">
                            {formatCell(provider.last_error_code)}
                          </td>
                          <td className="px-2 py-2 text-xs text-slate-700">
                            {provider.records_last_run === null
                              ? '—'
                              : provider.records_last_run}
                          </td>
                          <td className="max-w-md px-2 py-2 text-xs leading-relaxed text-slate-600">
                            {formatCell(provider.note)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          ) : null}
        </div>
      </Panel>
    </div>
  );
}
