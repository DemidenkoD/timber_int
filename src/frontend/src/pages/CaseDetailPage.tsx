import { useCallback, useEffect, useMemo, useState } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { Panel } from '@/components/ui/Panel';
import { ErrorState, LoadingState } from '@/components/states';
import type { DataStatus } from '@/components/states/data-status';
import {
  getCaseShortlist,
  getRegionContractors,
  type ContractorCoverageSummary,
  type ShortlistResponse,
} from '@/lib/api';
import { useActiveRegion } from '@/state/region';
import { useAuth } from '@/state/auth';
import { CaseSummary } from '@/cases/CaseSummary';
import {
  CommunicationsPanel,
  type ContractorPickerOption,
} from '@/cases/CommunicationsPanel';
import { CaseNotesPanel } from '@/cases/CaseNotesPanel';
import { CompliancePanel } from '@/cases/CompliancePanel';
import { DocumentsPanel } from '@/cases/DocumentsPanel';
import { MetricAdjustmentPanel } from '@/cases/MetricAdjustmentPanel';
import { PriorityBreakdown } from '@/cases/PriorityBreakdown';
import { SeverityOverridePanel } from '@/cases/SeverityOverridePanel';
import { ShortlistPanel } from '@/cases/ShortlistPanel';
import { StockpileGapPanel } from '@/cases/StockpileGapPanel';
import { TransitionPanel } from '@/cases/TransitionPanel';
import { shortId } from '@/cases/format';
import { useCaseDetail } from '@/cases/useCaseDetail';
import { useModeRegion } from '@/cases/useModeRegion';
import {
  TERMINAL_STATUSES,
  hasEvidenceRole,
  hasSpecialistOrManager,
} from '@/cases/workflow';
import { AwardPanel } from '@/cases/detail/AwardPanel';
import { CaseDetailHeader } from '@/cases/detail/CaseDetailHeader';
import {
  CaseBackLink,
  CaseDetailStateScreen,
} from '@/cases/detail/CaseDetailStates';
import { LinkedRecordsPanel } from '@/cases/detail/LinkedRecordsPanel';
import { OutcomeAndAwardSummary } from '@/cases/detail/OutcomeAndAwardSummary';
import { SpeciesLinesPanel } from '@/cases/detail/SpeciesLinesPanel';
import { TerminalReadOnlyNote } from '@/cases/detail/TerminalReadOnlyNote';
import { detailErrorCopy, modeFromParams } from '@/cases/detail/detailCopy';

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

  const backLink = <CaseBackLink regionCode={region.code} mode={mode} />;

  if (!caseId) {
    return (
      <CaseDetailStateScreen
        eyebrow="Case · UNKNOWN ID"
        description="The route did not provide a case identifier."
        region={region}
        status="ERROR"
        mode={mode}
        backLink={backLink}
      >
        <ErrorState
          title="Missing case identifier"
          message="The URL does not contain a case id. No case is loaded and no status is inferred."
        />
      </CaseDetailStateScreen>
    );
  }

  if (regionState.kind === 'loading') {
    return (
      <CaseDetailStateScreen
        eyebrow={`Case · ${shortId(caseId)}`}
        description="Resolving the region scope for the selected namespace."
        region={region}
        status="LOADING"
        mode={mode}
      >
        <LoadingState label="region scope" />
      </CaseDetailStateScreen>
    );
  }

  if (regionState.kind === 'error') {
    return (
      <CaseDetailStateScreen
        eyebrow={`Case · ${shortId(caseId)}`}
        description="The region could not be resolved, so no case data is requested."
        region={region}
        status="ERROR"
        mode={mode}
        backLink={backLink}
      >
        <ErrorState
          title="Region scope could not be resolved"
          message={regionState.failure.message}
          requestId={regionState.failure.requestId}
          onRetry={retry}
        />
      </CaseDetailStateScreen>
    );
  }

  if (regionState.kind === 'not-found') {
    return (
      <CaseDetailStateScreen
        eyebrow={`Case · ${shortId(caseId)}`}
        description="The active region has no visible record to your account in this namespace."
        region={region}
        status="ERROR"
        mode={mode}
        backLink={backLink}
      >
        <ErrorState
          title={`Region record not visible in the ${mode} namespace (404)`}
          message={`No region record for ${regionState.code} is visible to your account in this namespace. It may not exist, or it may be outside your scope. The case cannot be scoped, so no case data is shown.`}
          onRetry={retry}
        />
      </CaseDetailStateScreen>
    );
  }

  if (state.kind === 'loading' || state.kind === 'idle') {
    return (
      <CaseDetailStateScreen
        eyebrow={`Case · ${shortId(caseId)}`}
        description="Loading the case, its evidence and its compliance history."
        region={region}
        status="LOADING"
        mode={mode}
      >
        <LoadingState label="case detail" />
      </CaseDetailStateScreen>
    );
  }

  if (state.kind === 'error') {
    const copy = detailErrorCopy(state.failure, mode);
    return (
      <CaseDetailStateScreen
        eyebrow={`Case · ${shortId(caseId)}`}
        description="No case was rendered."
        region={region}
        status="ERROR"
        mode={mode}
        backLink={backLink}
      >
        <ErrorState
          title={copy.title}
          message={copy.message}
          requestId={state.failure.requestId}
          onRetry={retry}
        />
      </CaseDetailStateScreen>
    );
  }

  const detail = state.data;

  if (detail.region_id !== regionId) {
    return (
      <CaseDetailStateScreen
        eyebrow={`Case · ${detail.reference}`}
        description="The returned case does not belong to the active region tab."
        region={region}
        status="ERROR"
        mode={mode}
        backLink={backLink}
      >
        <ErrorState
          title="Case belongs to another region"
          message={`The active region is ${region.code}, but the API returned a case in region ${detail.region_id}. The case is not rendered, so one region's data can never appear under another region's tab.`}
          onRetry={retry}
        />
      </CaseDetailStateScreen>
    );
  }

  if (detail.mode !== mode) {
    return (
      <CaseDetailStateScreen
        eyebrow={`Case · ${detail.reference}`}
        description="The response namespace does not match the applied namespace."
        region={region}
        status="ERROR"
        mode={mode}
        backLink={backLink}
      >
        <ErrorState
          title="Namespace mismatch"
          message={`The request asked for the ${mode} namespace, but the case reports ${detail.mode}. LIVE and REPLAY data are never mixed, so the case is not rendered.`}
          onRetry={retry}
        />
      </CaseDetailStateScreen>
    );
  }

  const isTerminal = TERMINAL_STATUSES.has(detail.status);
  const canAward = hasSpecialistOrManager(auth.user) && !isTerminal;

  return (
    <>
      <div className="mb-3">{backLink}</div>

      <CaseDetailHeader
        detail={detail}
        region={region}
        status={headerStatus}
        refreshing={refreshing}
        onRefresh={refresh}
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
              title="Assigned contractor"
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

            <LinkedRecordsPanel
              detail={detail}
              regionCode={region.code}
              contractorNameById={contractorNameById}
            />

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
