import {
  useCallback,
  useEffect,
  useId,
  useState,
  type FormEvent,
} from 'react';
import { useSearchParams } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { PageHeader } from '@/components/ui/PageHeader';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PartialState,
} from '@/components/states';
import type { DataStatus } from '@/components/states/data-status';
import { formatDateTime } from '@/lib/format';
import type { Mode } from '@/lib/api';
import type { StockpileListResponse, StockpileRow } from '@/lib/apiStockpile';
import {
  fetchStockpiles,
  updateStockpileDesired,
} from '@/lib/apiStockpile';
import {
  hasStockpileWriteRole,
  modeFromSearch,
} from '@/components/layout/globalNav';
import { useAuth } from '@/state/auth';
import { SectionChangeLog } from '@/changes/SectionChangeLog';
import { ModeSelect } from '@/pages/stockpile/ModeSelect';
import { StockRowDetail } from '@/pages/stockpile/StockRowDetail';
import {
  formatM3,
  formatToAcquire,
  hasUnattributedDisclosure,
  isAbort,
  parseDesiredM3,
  speciesLabel,
  toAcquireTitle,
  toStockFailure,
  type StockFailure,
} from '@/pages/stockpile/model';

type PageState =
  | { kind: 'loading'; mode: Mode }
  | { kind: 'loaded'; mode: Mode; data: StockpileListResponse }
  | { kind: 'error'; mode: Mode; failure: StockFailure };

function stockpileStatus(state: PageState, mode: Mode): DataStatus {
  if (state.kind === 'loading' || state.mode !== mode) return 'LOADING';
  if (state.kind === 'error') return 'ERROR';
  return state.data.items.length === 0 ? 'UNKNOWN' : 'FRESH';
}

function editableM3(value: number): string {
  return Number.isFinite(value) ? String(Math.round(value * 1000) / 1000) : '';
}

/**
 * Global stockpile (specs/08 §4.8, P1-09, D-89/D-90).
 *
 * One table, one row per `(mode, species)`, with the server's desired and four
 * derived quantities. The stock is a global plan: there is no region, period,
 * priority or row status. `to_acquire_m3 < 0` renders as **Surplus** and is
 * never clamped; `potential` is never added to in stock. Desired edits and
 * movements are ADMIN/MANAGER only, explicit, and re-read the server row.
 */
export function GlobalStockpilePage() {
  const auth = useAuth();
  const canWrite = hasStockpileWriteRole(auth.user?.roles);
  const [searchParams, setSearchParams] = useSearchParams();
  const mode = modeFromSearch(searchParams.toString());

  const [state, setState] = useState<PageState>({ kind: 'loading', mode });
  const [reloadKey, setReloadKey] = useState(0);
  const [refreshFailure, setRefreshFailure] = useState<StockFailure | null>(null);
  const [notice, setNotice] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [editAttempted, setEditAttempted] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveFailure, setSaveFailure] = useState<StockFailure | null>(null);

  const draftId = useId();

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    setState({ kind: 'loading', mode });
    setRefreshFailure(null);

    fetchStockpiles(mode, { signal: controller.signal })
      .then((data) => {
        if (!cancelled) setState({ kind: 'loaded', mode, data });
      })
      .catch((error: unknown) => {
        if (cancelled || isAbort(error)) return;
        setState({ kind: 'error', mode, failure: toStockFailure(error) });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [mode, reloadKey]);

  useEffect(() => {
    setSelectedId(null);
    setEditingId(null);
    setSaveFailure(null);
    setNotice('');
  }, [mode]);

  const data =
    state.kind === 'loaded' && state.mode === mode ? state.data : null;
  const loading = state.kind === 'loading' || state.mode !== mode;
  const selectedRow =
    data && selectedId !== null
      ? data.items.find((row) => row.id === selectedId) ?? null
      : null;

  /** Quietly re-read the list and return one row; never throws. */
  const refreshRow = useCallback(
    async (rowId: string): Promise<StockpileRow | null> => {
      try {
        const fresh = await fetchStockpiles(mode);
        setState({ kind: 'loaded', mode, data: fresh });
        setRefreshFailure(null);
        return fresh.items.find((row) => row.id === rowId) ?? null;
      } catch (error: unknown) {
        setRefreshFailure(toStockFailure(error));
        return null;
      }
    },
    [mode],
  );

  const changeMode = (next: Mode) => {
    const nextParams = new URLSearchParams(searchParams);
    if (next === 'REPLAY') nextParams.set('mode', 'REPLAY');
    else nextParams.delete('mode');
    setSearchParams(nextParams);
  };

  const startEdit = (row: StockpileRow) => {
    setEditingId(row.id);
    setDraft(editableM3(row.desired_m3));
    setEditAttempted(false);
    setSaveFailure(null);
    setNotice('');
  };

  const cancelEdit = () => {
    setEditingId(null);
    setEditAttempted(false);
    setSaveFailure(null);
  };

  const saveDesired = async (event: FormEvent<HTMLFormElement>, row: StockpileRow) => {
    event.preventDefault();
    setEditAttempted(true);
    setSaveFailure(null);
    setNotice('');
    const parsed = parseDesiredM3(draft);
    if (!parsed.ok) return;

    setSaving(true);
    try {
      let updated: StockpileRow;
      try {
        updated = await updateStockpileDesired(row.id, parsed.value, mode);
      } catch (error: unknown) {
        setSaveFailure(toStockFailure(error));
        return;
      }

      // Show the server's recomputed row immediately, then re-read the full
      // list so the footer totals also come from the server.
      setState((previous) =>
        previous.kind !== 'loaded'
          ? previous
          : {
              kind: 'loaded',
              mode: previous.mode,
              data: {
                ...previous.data,
                items: previous.data.items.map((item) =>
                  item.id === updated.id ? updated : item,
                ),
              },
            },
      );
      setEditingId(null);
      setEditAttempted(false);
      setNotice(
        `Desired target saved for ${speciesLabel(updated)}. The server re-derived the four quantities.`,
      );

      try {
        const fresh = await fetchStockpiles(mode);
        setState({ kind: 'loaded', mode, data: fresh });
        setRefreshFailure(null);
      } catch (error: unknown) {
        setRefreshFailure(toStockFailure(error));
      }
    } finally {
      setSaving(false);
    }
  };

  const reRead = () => {
    setReloadKey((value) => value + 1);
    setEditingId(null);
    setSaveFailure(null);
  };

  const draftProblem = editAttempted ? parseDesiredM3(draft) : null;

  return (
    <div data-testid="global-stockpile-page">
      <PageHeader
        eyebrow="Global planning · stock is not regional"
        title="Global stockpile"
        description="One global row per species in m³. Stock is a global plan: no region, period, priority or row status is attached, and no stock quantity is attributed to a region."
        help={
          <>
            In stock = acquired volume on CLOSED cases minus movements. On the
            road = expected volume on IN_TRANSPORT cases. Potential = expected
            volume on OPEN + IN_PROGRESS and is deliberately not subtracted. To
            acquire = desired − in stock − on the road; a negative value is a
            surplus shown as computed and never clamped. Desired is the only
            editable field and only ADMIN/MANAGER may write it.
          </>
        }
        status={stockpileStatus(state, mode)}
        mode={data?.mode ?? mode}
        actions={<ModeSelect mode={mode} onChange={changeMode} />}
      />

      {loading ? (
        <LoadingState label="global stockpile" />
      ) : state.kind === 'error' ? (
        <ErrorState
          title="Global stockpile could not be loaded"
          message={state.failure.message}
          requestId={state.failure.requestId}
          onRetry={() => setReloadKey((value) => value + 1)}
        />
      ) : data ? (
        <div className="space-y-3.5">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-slate-600">
            <span>
              Stock read generated {formatDateTime(data.generated_at)} ·{' '}
              {data.mode} namespace
            </span>
            <Badge tone="neutral">
              {data.totals.species_count} species · {data.totals.species_with_gap}{' '}
              with a gap
            </Badge>
            <span>
              Point-in-time current state, not period-filtered. Derived by the
              server at read time.
            </span>
          </div>

          {data.count !== data.items.length ? (
            <PartialState
              title="Stock rows are partial"
              description={`The response envelope reports ${data.count} rows but carries ${data.items.length}. The totals are still the server's published roll-up; missing rows are not zero.`}
            />
          ) : null}

          {refreshFailure ? (
            <div
              role="alert"
              className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2.5 text-xs text-amber-950"
            >
              <p className="font-semibold">
                The last write succeeded but the follow-up stock read failed.
              </p>
              <p className="mt-0.5">{refreshFailure.message}</p>
              {refreshFailure.requestId ? (
                <p className="mt-0.5 text-[11px] text-slate-600">
                  Request ID: <code>{refreshFailure.requestId}</code>
                </p>
              ) : null}
              <Button
                className="mt-2"
                size="sm"
                variant="secondary"
                onClick={() => setReloadKey((value) => value + 1)}
              >
                Re-read stock
              </Button>
            </div>
          ) : null}

          <p role="status" aria-live="polite" className="text-xs font-medium text-emerald-900">
            {notice}
          </p>

          {data.items.length === 0 ? (
            <EmptyState
              title="No stockpile rows in this namespace"
              description="The server returned zero global stock targets. This is an empty list, not an all-clear, and it is not rendered as zero demand."
            />
          ) : (
            <div className="rounded-lg border border-slate-200/90 bg-white shadow-panel">
              <div
                className="table-scroll focus-visible:outline-none"
                tabIndex={0}
                role="region"
                aria-label="Global stockpile table, scrollable"
              >
                <table
                  aria-label="Global stockpile"
                  className="w-full border-collapse text-sm"
                >
                  <caption className="sr-only">
                    One global row per species in cubic metres. Desired is the
                    only editable field. In stock, on the road, potential and to
                    acquire are derived by the server. Potential is never added
                    to in stock. A negative to acquire is a surplus and is never
                    clamped. No row is attributed to a region.
                  </caption>
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50 text-xs text-slate-700">
                      <th scope="col" className="px-3 py-2 text-left font-semibold">
                        Species
                      </th>
                      <th scope="col" className="px-3 py-2 text-right font-semibold">
                        Desired
                      </th>
                      <th scope="col" className="px-3 py-2 text-right font-semibold">
                        In stock
                      </th>
                      <th scope="col" className="px-3 py-2 text-right font-semibold">
                        On the road
                      </th>
                      <th scope="col" className="px-3 py-2 text-right font-semibold">
                        Potential
                      </th>
                      <th scope="col" className="px-3 py-2 text-right font-semibold">
                        To acquire
                      </th>
                      <th scope="col" className="px-3 py-2 text-right font-semibold">
                        <span className="sr-only">Row action</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((row) => {
                      const editing = editingId === row.id;
                      const label = speciesLabel(row);
                      const rowProblem =
                        editing && draftProblem && !draftProblem.ok
                          ? draftProblem.message
                          : null;
                      return (
                        <tr
                          key={row.id}
                          data-testid={`stockpile-row-${row.id}`}
                          className="border-b border-slate-100 last:border-b-0"
                        >
                          <th scope="row" className="max-w-[18rem] px-3 py-2.5 text-left align-top">
                            <span className="block font-medium italic text-slate-900">
                              {row.species.scientific_name}
                            </span>
                            <span className="mt-0.5 block text-[11px] text-slate-500">
                              {row.species.common_name ?? 'No common name'} ·{' '}
                              {row.species.code}
                            </span>
                          </th>
                          <td className="px-3 py-2.5 text-right align-top">
                            {editing ? (
                              <form
                                aria-label={`Edit desired target for ${row.species.scientific_name}`}
                                className="min-w-[17rem] text-left"
                                onSubmit={(event) => void saveDesired(event, row)}
                                noValidate
                              >
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <label htmlFor={`${draftId}-${row.id}`} className="sr-only">
                                    Desired volume for {label} in cubic metres
                                  </label>
                                  <input
                                    id={`${draftId}-${row.id}`}
                                    type="number"
                                    inputMode="decimal"
                                    min="0"
                                    step="0.001"
                                    value={draft}
                                    disabled={saving}
                                    onChange={(event) => {
                                      setDraft(event.target.value);
                                      setSaveFailure(null);
                                    }}
                                    aria-invalid={Boolean(rowProblem)}
                                    aria-describedby={
                                      rowProblem ? `${draftId}-${row.id}-error` : undefined
                                    }
                                    className="w-28 rounded-md border border-slate-300 bg-white px-2 py-1.5 text-right text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                                  />
                                  <span className="text-xs text-slate-500">m³</span>
                                  <Button type="submit" size="sm" isLoading={saving}>
                                    Save
                                  </Button>
                                  <Button
                                    type="button"
                                    size="sm"
                                    variant="ghost"
                                    onClick={cancelEdit}
                                    disabled={saving}
                                  >
                                    Cancel
                                  </Button>
                                </div>
                                <p className="mt-0.5 text-[10px] text-slate-500">
                                  0.001 m³ precision; last write wins.
                                </p>
                                {rowProblem ? (
                                  <p
                                    id={`${draftId}-${row.id}-error`}
                                    role="alert"
                                    className="mt-1 text-[11px] font-medium text-red-800"
                                  >
                                    {rowProblem}
                                  </p>
                                ) : null}
                                {saveFailure ? (
                                  <div
                                    role="alert"
                                    className="mt-1 rounded border border-red-200 bg-red-50/70 p-1.5 text-[11px] text-red-900"
                                  >
                                    <p className="font-medium">{saveFailure.message}</p>
                                    {saveFailure.requestId ? (
                                      <p className="text-slate-600">
                                        Request ID: <code>{saveFailure.requestId}</code>
                                      </p>
                                    ) : null}
                                    <Button
                                      className="mt-1"
                                      size="sm"
                                      variant="secondary"
                                      onClick={reRead}
                                    >
                                      Re-read stock
                                    </Button>
                                  </div>
                                ) : null}
                              </form>
                            ) : (
                              <div className="inline-flex items-center gap-2">
                                <span className="font-mono text-slate-900">
                                  {formatM3(row.desired_m3)}
                                </span>
                                {canWrite ? (
                                  <button
                                    type="button"
                                    aria-label={`Edit desired target for ${row.species.scientific_name}`}
                                    onClick={() => startEdit(row)}
                                    className="rounded text-[11px] font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                                  >
                                    Edit
                                  </button>
                                ) : null}
                              </div>
                            )}
                          </td>
                          <td className="px-3 py-2.5 text-right font-mono align-top text-slate-800">
                            {formatM3(row.in_stock_m3)}
                          </td>
                          <td className="px-3 py-2.5 text-right font-mono align-top text-slate-800">
                            {formatM3(row.on_the_road_m3)}
                          </td>
                          <td className="px-3 py-2.5 text-right font-mono align-top text-slate-800">
                            {formatM3(row.potential_m3)}
                          </td>
                          <td
                            className="px-3 py-2.5 text-right font-mono align-top text-slate-900"
                            title={toAcquireTitle(row.to_acquire_m3)}
                          >
                            {formatToAcquire(row.to_acquire_m3)}
                          </td>
                          <td className="px-3 py-2.5 text-right align-top">
                            <Button
                              size="sm"
                              variant="secondary"
                              aria-label={`Open stock details for ${row.species.scientific_name}`}
                              onClick={() => setSelectedId(row.id)}
                            >
                              Details
                            </Button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                  <tfoot>
                    <tr className="border-t-2 border-slate-200 bg-slate-50 text-xs font-semibold text-slate-900">
                      <th scope="row" className="px-3 py-2.5 text-left">
                        Totals · {data.totals.species_count} species
                      </th>
                      <td className="px-3 py-2.5 text-right font-mono">
                        {formatM3(data.totals.desired_m3)}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono">
                        {formatM3(data.totals.in_stock_m3)}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono">
                        {formatM3(data.totals.on_the_road_m3)}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono">
                        {formatM3(data.totals.potential_m3)}
                      </td>
                      <td
                        className="px-3 py-2.5 text-right font-mono"
                        title={toAcquireTitle(data.totals.to_acquire_m3)}
                      >
                        {formatToAcquire(data.totals.to_acquire_m3)}
                      </td>
                      <td />
                    </tr>
                  </tfoot>
                </table>
              </div>
            </div>
          )}

          {hasUnattributedDisclosure(data.totals) ? (
            <p
              data-testid="unattributed-disclosure"
              className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2.5 text-xs leading-relaxed text-amber-950"
            >
              <strong>Unattributed acquisitions:</strong>{' '}
              {data.totals.unattributed_closed_cases} CLOSED{' '}
              {data.totals.unattributed_closed_cases === 1 ? 'case' : 'cases'}{' '}
              carrying {formatM3(data.totals.unattributed_acquired_m3)} could not
              be attributed to a species line. That volume is disclosed here and
              is not guessed into any row or total above.
            </p>
          ) : null}

          <p className="text-[11px] leading-relaxed text-slate-500">
            In stock never includes potential. Rows are never deleted and there
            is no create or delete row action. A correction is a new opposite
            movement, never an edit.
          </p>
        </div>
      ) : null}

      <SectionChangeLog section="stockpile" mode={mode} />

      {selectedRow ? (
        <StockRowDetail
          row={selectedRow}
          mode={mode}
          canWrite={canWrite}
          onClose={() => setSelectedId(null)}
          onChanged={() => refreshRow(selectedRow.id)}
        />
      ) : null}
    </div>
  );
}
