import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { PageHeader } from '@/components/ui/PageHeader';
import { Panel } from '@/components/ui/Panel';
import { RefreshIcon } from '@/components/ui/icons';
import { EmptyState, ErrorState, LoadingState } from '@/components/states';
import type { DataStatus } from '@/components/states/data-status';
import {
  getCaseShortlist,
  getRegionContractors,
  type CaseDetailResponse,
  type ContractorCoverageSummary,
  type Mode,
  type ShortlistResponse,
} from '@/lib/api';
import {
  setAwardedContractor,
  updateSpeciesLines,
  type SpeciesLineInput,
} from '@/lib/apiCases';
import { useActiveRegion } from '@/state/region';
import { useAuth } from '@/state/auth';
import { outcomeTone } from '@/shell/statusLabel';
import { CaseSummary } from '@/cases/CaseSummary';
import {
  CommunicationsPanel,
  type ContractorPickerOption,
} from '@/cases/CommunicationsPanel';
import { CaseNotesPanel } from '@/cases/CaseNotesPanel';
import { CompliancePanel } from '@/cases/CompliancePanel';
import { DocumentsPanel } from '@/cases/DocumentsPanel';
import { FeedbackNotice, type Feedback } from '@/cases/FeedbackNotice';
import { MetricAdjustmentPanel } from '@/cases/MetricAdjustmentPanel';
import { PriorityBreakdown } from '@/cases/PriorityBreakdown';
import { SeverityOverridePanel } from '@/cases/SeverityOverridePanel';
import { ShortlistPanel } from '@/cases/ShortlistPanel';
import { StockpileGapPanel } from '@/cases/StockpileGapPanel';
import { TransitionPanel } from '@/cases/TransitionPanel';
import {
  CASE_HELPER_CLASS,
  CASE_INPUT_CLASS,
  CASE_LABEL_CLASS,
  formatConfidence,
  formatNumber,
  optionalNumber,
  shortId,
  type LoadFailure,
} from '@/cases/format';
import { mutationFailure } from '@/cases/mutations';
import { useCaseDetail } from '@/cases/useCaseDetail';
import { useModeRegion } from '@/cases/useModeRegion';
import {
  TERMINAL_STATUSES,
  hasEvidenceRole,
  hasSpecialistOrManager,
} from '@/cases/workflow';

function modeFromParams(params: URLSearchParams): Mode {
  return params.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
}

function detailErrorCopy(
  failure: LoadFailure,
  mode: Mode,
): { title: string; message: string } {
  if (failure.status === 403) {
    if (/region|scope/i.test(failure.message)) {
      return {
        title: 'Case outside your region scope (403)',
        message: `${failure.message} The case exists, but its region is outside your assigned scope, so the API refused it. Requesting the identifier directly does not grant access, and no case data is shown.`,
      };
    }
    return {
      title: 'Case access refused (403)',
      message: `${failure.message} The API refused this case. The server message is shown verbatim; the cause may be a role, segregation-of-duties or region-scope denial, so no scope is inferred here. Requesting the identifier directly does not grant access, and no case data is shown.`,
    };
  }
  if (failure.status === 404) {
    return {
      title: `Case not found in the ${mode} namespace (404)`,
      message: `${failure.message} No case with this identifier exists in the ${mode} namespace. It may be unknown, or it may exist only in the other namespace; nothing is inferred.`,
    };
  }
  if (failure.status === 422) {
    return {
      title: 'Case identifier rejected (422)',
      message: `${failure.message} The identifier is not a valid case id, so no case is loaded.`,
    };
  }
  return {
    title: 'Case detail could not be loaded',
    message: failure.message,
  };
}

function linkedIds(ids: string[], label: string) {
  if (ids.length === 0) {
    return (
      <p className="text-xs text-slate-500">
        No linked {label} returned by the API.
      </p>
    );
  }
  return (
    <ul className="space-y-0.5 font-mono text-[11px] text-slate-700">
      {ids.map((id) => (
        <li key={id} title={id}>
          {shortId(id)}
        </li>
      ))}
    </ul>
  );
}

/** Header-level outcome and award. The outcome is rendered, never re-derived. */
function OutcomeAndAwardSummary({
  detail,
  regionCode,
  regionName,
}: {
  detail: CaseDetailResponse;
  regionCode: string;
  regionName: string;
}) {
  return (
    <dl
      className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4"
      aria-label="Outcome and awarded contractor"
    >
      <div className="rounded-md border border-slate-200/70 bg-slate-50/50 px-3 py-2">
        <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
          Outcome
        </dt>
        <dd className="mt-0.5 text-sm text-slate-800" data-testid="case-outcome-summary">
          <Badge
            tone={outcomeTone(detail.outcome)}
            title="Derived by the server on every read; never re-derived from status"
          >
            {detail.outcome}
          </Badge>
          <span className="mt-1 block text-[11px] text-slate-500">
            Server-derived read-model group (D-91).
          </span>
        </dd>
      </div>
      <div className="rounded-md border border-slate-200/70 bg-slate-50/50 px-3 py-2">
        <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
          Awarded contractor
        </dt>
        <dd className="mt-0.5 text-sm text-slate-800" data-testid="case-award-summary">
          {detail.awarded_contractor ? (
            <>
              <span className="font-medium">{detail.awarded_contractor.name}</span>
              <span
                className="mt-0.5 block font-mono text-[11px] text-slate-500"
                title={detail.awarded_contractor.id}
              >
                {shortId(detail.awarded_contractor.id)}
              </span>
            </>
          ) : (
            <>
              <span className="font-medium">UNKNOWN</span>
              <span className="mt-0.5 block text-[11px] text-slate-500">
                No contractor is recorded as awarded. That is not “no contractor
                needed”.
              </span>
            </>
          )}
        </dd>
      </div>
      <div className="rounded-md border border-slate-200/70 bg-slate-50/50 px-3 py-2">
        <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
          Region
        </dt>
        <dd className="mt-0.5 text-sm text-slate-800">
          {regionName} <span className="font-mono text-[11px]">({regionCode})</span>
        </dd>
      </div>
      <div className="rounded-md border border-slate-200/70 bg-slate-50/50 px-3 py-2">
        <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
          Confidence
        </dt>
        <dd className="mt-0.5 text-sm text-slate-800">
          {detail.priority_components === null ||
          detail.priority_components.score_state === 'UNKNOWN'
            ? 'UNKNOWN'
            : formatConfidence(detail.confidence)}
          <span className="mt-0.5 block text-[11px] text-slate-500">
            From the stored deterministic priority explanation.
          </span>
        </dd>
      </div>
    </dl>
  );
}

function TerminalReadOnlyNote({ status }: { status: string }) {
  return (
    <EmptyState
      title="Terminal case — read-only"
      description={`This case is ${status}. Transitions, the awarded contractor, species lines and evidence actions are closed once a case ends: the API returns 409 for those writes. The checklist, communications, notes and evidence history remain readable.`}
    />
  );
}

interface EditableSpeciesLine {
  key: string;
  id: string | null;
  speciesId: string;
  expected: string;
  acquired: string;
}

function initialEditableLines(detail: CaseDetailResponse): EditableSpeciesLine[] {
  return detail.species_lines.map((line) => ({
    key: line.id,
    id: line.id,
    speciesId: line.species.id,
    expected:
      line.expected_volume_m3 === null ? '' : String(line.expected_volume_m3),
    acquired:
      line.acquired_volume_m3 === null ? '' : String(line.acquired_volume_m3),
  }));
}

/**
 * Multi-species itemisation (D-63, D-89). A save replaces the whole set with
 * one `PUT` and the case `version`; a 409 re-reads the case and says the version
 * moved. There is no per-line order link and no over-order warning. A line's
 * acquired volume is the case's stock contribution.
 */
function SpeciesLinesPanel({
  detail,
  terminal,
  refreshing,
  onRefresh,
}: {
  detail: CaseDetailResponse;
  terminal: boolean;
  refreshing: boolean;
  onRefresh: () => void;
}) {
  const [rows, setRows] = useState<EditableSpeciesLine[]>(() =>
    initialEditableLines(detail),
  );
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [nextKey, setNextKey] = useState(0);

  useEffect(() => {
    setRows(initialEditableLines(detail));
  }, [detail]);

  function changeRow(key: string, patch: Partial<EditableSpeciesLine>) {
    setRows((current) =>
      current.map((row) => (row.key === key ? { ...row, ...patch } : row)),
    );
  }

  function addRow() {
    setNextKey((value) => value + 1);
    setRows((current) => [
      ...current,
      {
        key: `new-${nextKey}`,
        id: null,
        speciesId: '',
        expected: '',
        acquired: '',
      },
    ]);
  }

  function removeRow(key: string) {
    setRows((current) => current.filter((row) => row.key !== key));
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (terminal || pending) return;
    const missing = rows.some((row) => row.speciesId.trim().length === 0);
    if (missing) {
      setFeedback({
        tone: 'error',
        message:
          'Every species line needs a species id. No request was sent, so nothing was written.',
        code: 'CLIENT_VALIDATION',
      });
      return;
    }
    const lines: SpeciesLineInput[] = rows.map((row) => ({
      ...(row.id ? { id: row.id } : {}),
      species_id: row.speciesId.trim(),
      expected_volume_m3: optionalNumber(row.expected) ?? null,
      acquired_volume_m3: optionalNumber(row.acquired) ?? null,
    }));

    setPending(true);
    setFeedback(null);
    try {
      const updated = await updateSpeciesLines(
        detail.id,
        { version: detail.version, lines },
        detail.mode,
      );
      setFeedback({
        tone: 'success',
        message: `The server replaced the species line set at version ${updated.version}. A line's acquired volume is its stock contribution; the case version was bumped.`,
      });
      onRefresh();
    } catch (error) {
      const failure = mutationFailure(error, detail.version, 'species-lines write');
      setFeedback(failure.feedback);
      if (failure.stale) onRefresh();
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-4">
      <FeedbackNotice feedback={feedback} />

      {detail.species_lines.length === 0 ? (
        <p className="rounded-md border border-slate-200 bg-slate-50/70 px-3 py-2 text-xs text-slate-700">
          No species line is recorded for this case. An empty itemisation is
          explicit and is not an all-clear.
        </p>
      ) : (
        <div className="table-scroll" role="region" aria-label="Case species lines table" tabIndex={0}>
          <table className="w-full min-w-[640px] border-collapse text-left text-sm" aria-label="Case species lines">
            <caption className="sr-only">
              Species lines for this case. There is no order link; expected and
              acquired volumes are null when not stated, never zero. The line's
              acquired volume is the case's stock contribution.
            </caption>
            <thead>
              <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                <th scope="col" className="px-2 py-2 font-semibold">Species</th>
                <th scope="col" className="px-2 py-2 text-right font-semibold">Expected</th>
                <th scope="col" className="px-2 py-2 text-right font-semibold">Acquired</th>
              </tr>
            </thead>
            <tbody>
              {detail.species_lines.map((line) => (
                <tr
                  key={line.id}
                  data-testid={`species-line-${line.id}`}
                  className="border-b border-slate-100 align-top last:border-0"
                >
                  <th scope="row" className="px-2 py-2 text-left font-medium">
                    <span className="italic text-slate-900">
                      {line.species.scientific_name}
                    </span>
                    {line.species.common_names?.[0] ? (
                      <span className="mt-0.5 block text-xs font-normal text-slate-600">
                        {line.species.common_names[0]}
                      </span>
                    ) : null}
                  </th>
                  <td className="px-2 py-2 text-right font-mono text-sm">
                    {line.expected_volume_m3 === null
                      ? 'Not stated'
                      : `${formatNumber(line.expected_volume_m3)} ${line.unit}`}
                  </td>
                  <td className="px-2 py-2 text-right font-mono text-sm">
                    {line.acquired_volume_m3 === null
                      ? 'Not recorded'
                      : `${formatNumber(line.acquired_volume_m3)} ${line.unit}`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {terminal ? (
        <p className="rounded-md border border-dashed border-slate-300 bg-white px-3 py-2 text-xs leading-relaxed text-slate-600">
          This case is {detail.status}: species lines are immutable history. A
          line write returns 409 CASE_TERMINAL, so no editor is shown.
        </p>
      ) : (
        <form className="space-y-3" onSubmit={save} aria-label="Replace species lines">
          <p className="text-[11px] leading-relaxed text-slate-500">
            The whole set is replaced atomically with the case version{' '}
            <span className="font-mono">{detail.version}</span>. A stale version
            is refused with 409 and nothing is written; the server&apos;s 422
            message (including SPECIES_NOT_PRESENT_IN_REGION) is shown verbatim.
            There is no per-line order target and no over-order warning.
          </p>
          <div className="table-scroll" role="region" aria-label="Species line editor table" tabIndex={0}>
            <table className="w-full min-w-[560px] border-collapse text-left text-sm" aria-label="Edit species lines">
              <caption className="sr-only">
                Editable species line set. Saving replaces every line of the
                case. Species ids are UUIDs.
              </caption>
              <thead>
                <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                  <th scope="col" className="px-2 py-2 font-semibold">Species id</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Expected m³</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Acquired m³</th>
                  <th scope="col" className="px-2 py-2 text-right font-semibold">
                    <span className="sr-only">Remove</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row, index) => (
                  <tr key={row.key} className="border-b border-slate-100 align-top last:border-0">
                    <td className="px-2 py-2">
                      <label className="sr-only" htmlFor={`species-${row.key}`}>
                        Line {index + 1} species id
                      </label>
                      <input
                        id={`species-${row.key}`}
                        className={`${CASE_INPUT_CLASS} mt-0 font-mono text-xs`}
                        value={row.speciesId}
                        disabled={pending || refreshing}
                        autoComplete="off"
                        onChange={(event) =>
                          changeRow(row.key, { speciesId: event.target.value })
                        }
                      />
                    </td>
                    <td className="px-2 py-2">
                      <label className="sr-only" htmlFor={`expected-${row.key}`}>
                        Line {index + 1} expected volume
                      </label>
                      <input
                        id={`expected-${row.key}`}
                        type="number"
                        inputMode="decimal"
                        min={0}
                        step="0.001"
                        className={`${CASE_INPUT_CLASS} mt-0`}
                        value={row.expected}
                        disabled={pending || refreshing}
                        onChange={(event) =>
                          changeRow(row.key, { expected: event.target.value })
                        }
                      />
                    </td>
                    <td className="px-2 py-2">
                      <label className="sr-only" htmlFor={`acquired-${row.key}`}>
                        Line {index + 1} acquired volume
                      </label>
                      <input
                        id={`acquired-${row.key}`}
                        type="number"
                        inputMode="decimal"
                        min={0}
                        step="0.001"
                        className={`${CASE_INPUT_CLASS} mt-0`}
                        value={row.acquired}
                        disabled={pending || refreshing}
                        onChange={(event) =>
                          changeRow(row.key, { acquired: event.target.value })
                        }
                      />
                    </td>
                    <td className="px-2 py-2 text-right">
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        disabled={pending || refreshing}
                        onClick={() => removeRow(row.key)}
                      >
                        Remove
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" size="sm" variant="secondary" onClick={addRow} disabled={pending || refreshing}>
              Add species line
            </Button>
            <Button type="submit" size="sm" disabled={pending || refreshing} isLoading={pending}>
              Save species lines
            </Button>
            <span className="font-mono text-[11px] text-slate-500">
              version {detail.version}
            </span>
          </div>
        </form>
      )}
    </div>
  );
}

/**
 * Audited award field action (D-64). Not a transition: it changes no status,
 * priority, compliance or rank. The returned `Case` is rendered; no local guess
 * is shown. A terminal case is read-only.
 */
function AwardPanel({
  detail,
  contractors,
  terminal,
  canAward,
  refreshing,
  onRefresh,
}: {
  detail: CaseDetailResponse;
  contractors: ContractorPickerOption[];
  terminal: boolean;
  canAward: boolean;
  refreshing: boolean;
  onRefresh: () => void;
}) {
  const [selected, setSelected] = useState(detail.awarded_contractor?.id ?? '');
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [returned, setReturned] = useState<string | null>(null);

  useEffect(() => {
    setSelected(detail.awarded_contractor?.id ?? '');
  }, [detail]);

  const options = useMemo(() => {
    const map = new Map(contractors.map((item) => [item.id, item]));
    if (detail.awarded_contractor && !map.has(detail.awarded_contractor.id)) {
      map.set(detail.awarded_contractor.id, {
        id: detail.awarded_contractor.id,
        name: detail.awarded_contractor.name,
        status: 'AWARDED',
      });
    }
    return Array.from(map.values());
  }, [contractors, detail.awarded_contractor]);

  async function write(contractorId: string | null) {
    if (terminal || pending) return;
    setPending(true);
    setFeedback(null);
    setReturned(null);
    try {
      const updated = await setAwardedContractor(
        detail.id,
        { contractor_id: contractorId, version: detail.version },
        detail.mode,
      );
      const name = updated.awarded_contractor?.name ?? 'UNKNOWN';
      setReturned(name);
      setFeedback({
        tone: 'success',
        message:
          contractorId === null
            ? `The server cleared the awarded contractor at version ${updated.version}.`
            : `The server recorded ${name} as the awarded contractor at version ${updated.version}.`,
      });
      onRefresh();
    } catch (error) {
      const failure = mutationFailure(error, detail.version, 'award change');
      setFeedback(failure.feedback);
      if (failure.stale) onRefresh();
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-3">
      <FeedbackNotice feedback={feedback} />
      <p className="text-sm text-slate-800">
        Current award:{' '}
        {detail.awarded_contractor ? (
          <span className="font-medium">{detail.awarded_contractor.name}</span>
        ) : (
          <span className="font-semibold">UNKNOWN</span>
        )}
      </p>
      {returned ? (
        <p role="status" className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-950">
          Server returned:{' '}
          <span className="font-semibold" data-testid="award-returned">
            {returned}
          </span>
        </p>
      ) : null}

      {terminal ? (
        <p className="rounded-md border border-dashed border-slate-300 bg-white px-3 py-2 text-xs leading-relaxed text-slate-600">
          Terminal case: the award is immutable. Setting or clearing it returns
          409, so no control is offered. An UNKNOWN here is not “no contractor
          needed”.
        </p>
      ) : (
        <>
          {!canAward ? (
            <p className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs leading-relaxed text-amber-950">
              Only a SPECIALIST or MANAGER with access to the case region may set
              or clear the award. ADMIN alone is refused by the server (403).
            </p>
          ) : null}
          <label className={CASE_LABEL_CLASS} htmlFor="awarded-contractor">
            Awarded contractor
          </label>
          <select
            id="awarded-contractor"
            className={CASE_INPUT_CLASS}
            value={selected}
            disabled={pending || refreshing}
            onChange={(event) => setSelected(event.target.value)}
          >
            <option value="">No contractor selected</option>
            {options.map((option) => (
              <option key={option.id} value={option.id}>
                {option.name} · {option.status}
              </option>
            ))}
          </select>
          <p className={CASE_HELPER_CLASS}>
            The award records what happened; it does not authorise a purchase and
            does not change approval, eligibility or shortlist rank.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              disabled={!canAward || !selected || pending || refreshing}
              isLoading={pending}
              onClick={() => write(selected)}
            >
              Set award
            </Button>
            <Button
              size="sm"
              variant="secondary"
              disabled={
                !canAward || !detail.awarded_contractor || pending || refreshing
              }
              onClick={() => write(null)}
            >
              Clear award
            </Button>
            <span className="font-mono text-[11px] text-slate-500">
              version {detail.version}
            </span>
          </div>
        </>
      )}
    </div>
  );
}

export function CaseDetailPage() {
  const { region } = useActiveRegion();
  const auth = useAuth();
  const { caseId } = useParams();
  const [searchParams] = useSearchParams();
  const mode = modeFromParams(searchParams);

  const { state: regionState, reload: reloadRegion } = useModeRegion(
    region.code,
    mode,
  );
  const regionId = regionState.kind === 'ready' ? regionState.record.id : null;
  const { state, refreshing, refreshFailure, refresh } = useCaseDetail(
    caseId,
    mode,
    regionId,
  );

  const [shortlistState, setShortlistState] = useState<{
    status: 'idle' | 'loading' | 'loaded' | 'error';
    data: ShortlistResponse | null;
    errorMessage?: string;
  }>({ status: 'idle', data: null });
  const [regionContractors, setRegionContractors] = useState<
    ContractorCoverageSummary[]
  >([]);
  const [prefillContractorId, setPrefillContractorId] = useState<string | null>(
    null,
  );

  const activeDetailId = state.kind === 'loaded' ? state.data.id : null;
  const activeDetailMode = state.kind === 'loaded' ? state.data.mode : mode;

  useEffect(() => {
    if (!regionId || !activeDetailId) {
      setShortlistState({ status: 'idle', data: null });
      return undefined;
    }
    let cancelled = false;
    setShortlistState({ status: 'loading', data: null });
    getCaseShortlist(regionId, activeDetailId, activeDetailMode)
      .then((data) => {
        if (!cancelled) setShortlistState({ status: 'loaded', data });
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setShortlistState({
            status: 'error',
            data: null,
            errorMessage:
              error instanceof Error ? error.message : 'Request failed',
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [regionId, activeDetailId, activeDetailMode]);

  useEffect(() => {
    if (!regionId) {
      setRegionContractors([]);
      return undefined;
    }
    let cancelled = false;
    getRegionContractors(regionId, mode)
      .then((res) => {
        if (!cancelled) setRegionContractors(res.items);
      })
      .catch(() => {
        if (!cancelled) setRegionContractors([]);
      });
    return () => {
      cancelled = true;
    };
  }, [regionId, mode]);

  const contractorOptions = useMemo<ContractorPickerOption[]>(() => {
    const map = new Map<string, ContractorPickerOption>();
    if (shortlistState.status === 'loaded' && shortlistState.data) {
      for (const entry of shortlistState.data.eligible) {
        map.set(entry.contractor_id, {
          id: entry.contractor_id,
          name: `#${entry.rank} ${entry.name}`,
          status: entry.approval_status,
        });
      }
    }
    for (const item of regionContractors) {
      if (!map.has(item.id)) {
        map.set(item.id, {
          id: item.id,
          name: item.name,
          status: item.approval_status,
        });
      }
    }
    return Array.from(map.values());
  }, [shortlistState, regionContractors]);

  const contractorNameById = useMemo(() => {
    const map = new Map<string, string>();
    for (const item of regionContractors) map.set(item.id, item.name);
    if (shortlistState.status === 'loaded' && shortlistState.data) {
      for (const entry of shortlistState.data.eligible) {
        map.set(entry.contractor_id, entry.name);
      }
      for (const entry of shortlistState.data.excluded) {
        map.set(entry.contractor_id, entry.name);
      }
    }
    return map;
  }, [regionContractors, shortlistState]);

  const handleLogOutreach = useCallback((contractorId: string) => {
    setPrefillContractorId(contractorId);
    const panel = document.getElementById('case-communications');
    if (panel && typeof panel.scrollIntoView === 'function') {
      panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, []);

  const clearPrefill = useCallback(() => setPrefillContractorId(null), []);

  function retry() {
    if (regionState.kind === 'error' || regionState.kind === 'not-found') {
      reloadRegion();
    }
    refresh();
  }

  let headerStatus: DataStatus = 'LOADING';
  if (state.kind === 'error') headerStatus = 'ERROR';
  else if (state.kind === 'loaded') {
    headerStatus = refreshFailure ? 'STALE' : refreshing ? 'LOADING' : 'FRESH';
  }

  const backLink = (
    <Link
      to={`/r/${region.code}/cases${mode === 'REPLAY' ? '?mode=REPLAY' : ''}`}
      className="inline-flex items-center text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-2"
    >
      ← Back to case queue
    </Link>
  );

  if (!caseId) {
    return (
      <>
        <PageHeader
          eyebrow="Case · UNKNOWN ID"
          title="Case detail"
          description="The route did not provide a case identifier."
          region={region}
          status="ERROR"
          mode={mode}
        />
        <ErrorState
          title="Missing case identifier"
          message="The URL does not contain a case id. No case is loaded and no status is inferred."
        />
        <p className="mt-4">{backLink}</p>
      </>
    );
  }

  if (regionState.kind === 'loading') {
    return (
      <>
        <PageHeader
          eyebrow={`Case · ${shortId(caseId)}`}
          title="Case detail"
          description="Resolving the region scope for the selected namespace."
          region={region}
          status="LOADING"
          mode={mode}
        />
        <LoadingState label="region scope" />
      </>
    );
  }

  if (regionState.kind === 'error') {
    return (
      <>
        <PageHeader
          eyebrow={`Case · ${shortId(caseId)}`}
          title="Case detail"
          description="The region could not be resolved, so no case data is requested."
          region={region}
          status="ERROR"
          mode={mode}
        />
        <ErrorState
          title="Region scope could not be resolved"
          message={regionState.failure.message}
          requestId={regionState.failure.requestId}
          onRetry={retry}
        />
        <p className="mt-4">{backLink}</p>
      </>
    );
  }

  if (regionState.kind === 'not-found') {
    return (
      <>
        <PageHeader
          eyebrow={`Case · ${shortId(caseId)}`}
          title="Case detail"
          description="The active region has no visible record to your account in this namespace."
          region={region}
          status="ERROR"
          mode={mode}
        />
        <ErrorState
          title={`Region record not visible in the ${mode} namespace (404)`}
          message={`No region record for ${regionState.code} is visible to your account in this namespace. It may not exist, or it may be outside your scope. The case cannot be scoped, so no case data is shown.`}
          onRetry={retry}
        />
        <p className="mt-4">{backLink}</p>
      </>
    );
  }

  if (state.kind === 'loading' || state.kind === 'idle') {
    return (
      <>
        <PageHeader
          eyebrow={`Case · ${shortId(caseId)}`}
          title="Case detail"
          description="Loading the case, its evidence and its compliance history."
          region={region}
          status="LOADING"
          mode={mode}
        />
        <LoadingState label="case detail" />
      </>
    );
  }

  if (state.kind === 'error') {
    const copy = detailErrorCopy(state.failure, mode);
    return (
      <>
        <PageHeader
          eyebrow={`Case · ${shortId(caseId)}`}
          title="Case detail"
          description="No case was rendered."
          region={region}
          status="ERROR"
          mode={mode}
        />
        <ErrorState
          title={copy.title}
          message={copy.message}
          requestId={state.failure.requestId}
          onRetry={retry}
        />
        <p className="mt-4">{backLink}</p>
      </>
    );
  }

  const detail = state.data;

  if (detail.region_id !== regionId) {
    return (
      <>
        <PageHeader
          eyebrow={`Case · ${detail.reference}`}
          title="Case detail"
          description="The returned case does not belong to the active region tab."
          region={region}
          status="ERROR"
          mode={mode}
        />
        <ErrorState
          title="Case belongs to another region"
          message={`The active region is ${region.code}, but the API returned a case in region ${detail.region_id}. The case is not rendered, so one region's data can never appear under another region's tab.`}
          onRetry={retry}
        />
        <p className="mt-4">{backLink}</p>
      </>
    );
  }

  if (detail.mode !== mode) {
    return (
      <>
        <PageHeader
          eyebrow={`Case · ${detail.reference}`}
          title="Case detail"
          description="The response namespace does not match the applied namespace."
          region={region}
          status="ERROR"
          mode={mode}
        />
        <ErrorState
          title="Namespace mismatch"
          message={`The request asked for the ${mode} namespace, but the case reports ${detail.mode}. LIVE and REPLAY data are never mixed, so the case is not rendered.`}
          onRetry={retry}
        />
        <p className="mt-4">{backLink}</p>
      </>
    );
  }

  const title = detail.reference;
  const isTerminal = TERMINAL_STATUSES.has(detail.status);
  const canAward = hasSpecialistOrManager(auth.user) && !isTerminal;

  return (
    <>
      <div className="mb-3">{backLink}</div>

      <PageHeader
        eyebrow={`Case · ${shortId(detail.id)}`}
        title={title}
        description={`Version ${detail.version}.`}
        help="Every mutation is re-checked by the server; evidence writes must present this version token. The five-state lifecycle has four edges and FAILED/CLOSED are terminal."
        region={region}
        status={headerStatus}
        mode={detail.mode}
        actions={
          <Button
            size="sm"
            variant="secondary"
            onClick={refresh}
            isLoading={refreshing}
            disabled={refreshing}
            leadingIcon={<RefreshIcon />}
          >
            Refresh
          </Button>
        }
      />

      <div className="space-y-4">
        {refreshing ? (
          <p role="status" className="text-xs text-slate-500">
            Re-reading the case and its evidence…
          </p>
        ) : null}

        {refreshFailure ? (
          <ErrorState
            title="Refresh failed — the version shown may be stale"
            message={`${refreshFailure.message} Do not retry a write against version ${detail.version} until the case is re-read, because another change may have advanced it.`}
            requestId={refreshFailure.requestId}
            onRetry={refresh}
          />
        ) : null}

        <Panel
          id="case-summary"
          title="Case header and evaluation"
          help="Identity, status, priority, ownership, point, namespace and concurrency token exactly as returned by the API."
        >
          <div className="space-y-4">
            <CaseSummary detail={detail} />
            <OutcomeAndAwardSummary
              detail={detail}
              regionCode={region.code}
              regionName={region.name}
            />
            <PriorityBreakdown components={detail.priority_components} />
          </div>
        </Panel>

        <div className="grid gap-5 xl:grid-cols-[1.5fr_1fr]">
          <div className="space-y-5">
            <Panel
              id="case-species-lines"
              title="Species lines"
              description={isTerminal ? 'Terminal case — read-only.' : undefined}
              help="The case's multi-species itemisation. A save replaces the whole set with the case version; a line's acquired volume is its stock contribution. There is no order link."
            >
              <SpeciesLinesPanel
                detail={detail}
                terminal={isTerminal}
                refreshing={refreshing}
                onRefresh={refresh}
              />
            </Panel>

            <Panel
              id="case-stockpile-gap"
              title="Stockpile gap context (global)"
              help="The stockpile is global. This panel shows the global row for each species line; it never attributes a quantity to this case or region."
            >
              <StockpileGapPanel detail={detail} mode={detail.mode} />
            </Panel>

            <Panel
              id="case-transition"
              title="Workflow transition"
              help={
                isTerminal
                  ? 'A terminal case has no outgoing transition; the server refuses any write here.'
                  : 'One matrix transition at a time. Assignment, confirmation and close inputs appear only for the edge that requires them.'
              }
            >
              {isTerminal ? (
                <TerminalReadOnlyNote status={detail.status} />
              ) : (
                <TransitionPanel
                  detail={detail}
                  user={auth.user}
                  refreshing={refreshing}
                  onRefresh={refresh}
                />
              )}
            </Panel>

            <Panel
              id="case-shortlist"
              title="Contractor shortlist & eligibility"
              help="Deterministic matching evaluated for this case. Hard gates cannot be bypassed; directory presence is coverage, not availability."
            >
              <ShortlistPanel
                status={shortlistState.status}
                data={shortlistState.data}
                errorMessage={shortlistState.errorMessage}
                regionCode={region.code}
                canWrite={hasEvidenceRole(auth.user)}
                onLogOutreach={handleLogOutreach}
              />
            </Panel>

            <Panel
              id="case-communications"
              title="Communication timeline"
              help="Manual contact log only. No automatic outbound message is ever sent."
            >
              <CommunicationsPanel
                detail={detail}
                user={auth.user}
                refreshing={refreshing}
                onRefresh={refresh}
                contractorOptions={contractorOptions}
                prefillContractorId={prefillContractorId}
                onPrefillConsumed={clearPrefill}
              />
            </Panel>

            <Panel
              id="case-notes"
              title="Case notes"
              help="Append-only internal commentary. A note is not a communication, is never sent, and never satisfies a workflow guard."
            >
              <CaseNotesPanel
                regionCode={region.code}
                caseId={detail.id}
                caseVersion={detail.version}
                mode={detail.mode}
                terminal={isTerminal}
                user={auth.user}
                refreshing={refreshing}
                onRefresh={refresh}
              />
            </Panel>

            <Panel
              id="case-documents"
              title="Evidence documents"
              help="Private storage metadata. No download route exists in Phase 1. Evidence actions close on a terminal case."
            >
              <DocumentsPanel
                detail={detail}
                user={auth.user}
                refreshing={refreshing}
                terminal={isTerminal}
                onRefresh={refresh}
              />
            </Panel>
          </div>

          <div className="space-y-5">
            <Panel
              id="case-compliance"
              title="Compliance checklist and review"
              help="Hard gate: the server computes PASSED or PENDING from the submitted core items; advisory items never block. Evidence submission is open only in OPEN and IN_PROGRESS."
            >
              <CompliancePanel
                detail={detail}
                user={auth.user}
                refreshing={refreshing}
                onRefresh={refresh}
              />
            </Panel>

            <Panel
              id="case-award"
              title="Awarded contractor"
              help="Audited field action (D-64), not a transition. It changes no status, priority, compliance or shortlist rank; every write is audited server-side."
            >
              <AwardPanel
                detail={detail}
                contractors={contractorOptions}
                terminal={isTerminal}
                canAward={canAward}
                refreshing={refreshing}
                onRefresh={refresh}
              />
            </Panel>

            <Panel
              id="case-severity"
              title="Human severity override"
              help="Audited display/triage override. Never an input to the priority score."
            >
              <SeverityOverridePanel
                detail={detail}
                user={auth.user}
                refreshing={refreshing}
                onRefresh={refresh}
              />
            </Panel>

            <Panel
              id="case-metrics"
              title="Evaluation metrics"
              description="Write-once on close; corrections are audited metric adjustments."
            >
              <MetricAdjustmentPanel
                detail={detail}
                user={auth.user}
                refreshing={refreshing}
                onRefresh={refresh}
              />
            </Panel>

            <Panel
              id="case-links"
              title="Linked records"
              description="Identifiers and alert summaries returned by the API. Empty lists are explicit, never an all-clear."
            >
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-1">
                <div>
                  <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                    Trigger &amp; context alerts
                  </h3>
                  <div className="mt-1.5">
                    {detail.linked_alerts && detail.linked_alerts.length > 0 ? (
                      <ul className="space-y-2 text-xs">
                        {detail.linked_alerts.map((linked) => (
                          <li
                            key={linked.id}
                            className="rounded border border-slate-200 bg-slate-50/70 px-2.5 py-2"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-1.5">
                              <span className="font-medium text-slate-900">
                                {linked.headline}
                              </span>
                              <Badge tone="neutral">{linked.relationship}</Badge>
                            </div>
                            <p className="mt-0.5 text-[11px] text-slate-600">
                              {linked.alert_type} · {linked.provider}
                              {linked.source_record_id
                                ? ` · ${linked.source_record_id}`
                                : ''}
                            </p>
                            <div className="mt-1">
                              <Link
                                to={`/r/${region.code}/alerts?alert=${encodeURIComponent(
                                  linked.id,
                                )}`}
                                className="text-[11px] font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                              >
                                View in alerts
                              </Link>
                            </div>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      linkedIds(detail.trigger_alert_ids, 'trigger alerts')
                    )}
                  </div>
                </div>
                <div>
                  <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                    Contractors
                  </h3>
                  <div className="mt-1">
                    {detail.contractor_ids.length === 0 ? (
                      linkedIds(detail.contractor_ids, 'contractors')
                    ) : (
                      <ul className="space-y-1 text-xs">
                        {detail.contractor_ids.map((id) => {
                          const name = contractorNameById.get(id);
                          return (
                            <li key={id} className="flex items-center justify-between gap-2">
                              <span className="text-slate-800" title={id}>
                                {name ? (
                                  <span className="font-medium">{name}</span>
                                ) : (
                                  <span className="font-mono text-[11px] text-slate-700">
                                    {shortId(id)}
                                  </span>
                                )}
                              </span>
                              <Link
                                to={`/r/${region.code}/contractors`}
                                className="text-[11px] font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900"
                              >
                                Directory
                              </Link>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>
                </div>
              </div>
              <div className="mt-4 space-y-2 border-t border-slate-200 pt-3">
                <p className="text-[11px] leading-relaxed text-slate-500">
                  Linked alerts do not rewrite deterministic shortlist
                  eligibility. Shortlist evaluation is displayed in its own
                  panel above. The case point or its UNKNOWN fallback never
                  invents a coordinate.
                </p>
                <Badge tone="neutral" className="border-dashed">
                  Unknowns stay UNKNOWN
                </Badge>
              </div>
            </Panel>

            <div className="rounded-md border border-dashed border-slate-300 bg-white px-4 py-3 text-xs leading-relaxed text-slate-600">
              <p className="font-semibold text-slate-800">Deterministic Phase 1</p>
              <p className="mt-1">
                This screen has no AI-generated text, suggestion or approval
                path. Every value above is stored data returned by the API.
              </p>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
