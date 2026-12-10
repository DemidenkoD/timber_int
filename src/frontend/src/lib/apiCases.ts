/**
 * Typed client for the v0.2 multi-species case mutations (ADR-0019 §5, §6).
 *
 * Contract:
 *   POST /cases
 *   PUT  /cases/{id}/species-lines
 *   PUT  /cases/{id}/awarded-contractor
 *   GET  /cases/{id}/notes
 *   POST /cases/{id}/notes
 *
 * The shared `lib/api.ts` owns the `Case`, `ManualCaseRequest` and
 * `createManualCase` definitions; this module reuses them and adds the v0.2
 * `PUT` payloads and the append-only case-note surface. It uses the small
 * shared `requestJson` wrapper.
 */

import {
  createManualCase,
  type CaseOutcome,
  type CaseRecord,
  type CaseSpeciesLine,
  type ContractorRef,
  type ManualCaseRequest,
  type Mode,
  type OpportunityStatus,
  type SpeciesLineCreate,
  type SpeciesRef,
} from '@/lib/api';
import { requestJson } from '@/lib/jsonRequest';

/** Shared contract `Case`; aliased for the existing dialog import. */
export type CaseRecordDetail = CaseRecord;
/** Shared manual-case request, including the optional `species_lines[]`. */
export type ManualCaseCreate = ManualCaseRequest;
/** Shared contract `SpeciesLine`; aliased for the legacy name in this module. */
export type SpeciesLine = CaseSpeciesLine;

export type {
  CaseOutcome,
  ContractorRef,
  OpportunityStatus,
  SpeciesLineCreate,
  SpeciesRef,
};

export interface SpeciesLineInput {
  id?: string | null;
  species_id: string;
  expected_volume_m3?: number | null;
  acquired_volume_m3?: number | null;
}

export interface SpeciesLinesUpdate {
  /** The case version token (D-48); a stale value is 409 STALE_VERSION. */
  version: number;
  lines: SpeciesLineInput[];
}

export interface AwardedContractorUpdate {
  contractor_id: string | null;
  version?: number;
}

/** POST /cases — one manual investigation, optionally multi-species. */
export function createCase(body: ManualCaseCreate): Promise<CaseRecord> {
  return createManualCase(body);
}

/** PUT /cases/{id}/species-lines — atomic full replacement (D-63). */
export function updateSpeciesLines(
  caseId: string,
  body: SpeciesLinesUpdate,
  mode: Mode = 'LIVE',
): Promise<CaseRecord> {
  return requestJson<CaseRecord>(
    `/cases/${encodeURIComponent(caseId)}/species-lines?mode=${encodeURIComponent(
      mode,
    )}`,
    {
      method: 'PUT',
      body,
      fallbackMessage: 'The species lines could not be saved.',
    },
  );
}

/** PUT /cases/{id}/awarded-contractor — audited field action (D-64). */
export function setAwardedContractor(
  caseId: string,
  body: AwardedContractorUpdate,
  mode: Mode = 'LIVE',
): Promise<CaseRecord> {
  return requestJson<CaseRecord>(
    `/cases/${encodeURIComponent(
      caseId,
    )}/awarded-contractor?mode=${encodeURIComponent(mode)}`,
    {
      method: 'PUT',
      body,
      fallbackMessage: 'The assigned contractor could not be recorded.',
    },
  );
}

/**
 * Contract `CaseNote` (D-76, AC-29): append-only internal commentary.
 *
 * A note is **not** a communication: it carries no direction, channel or
 * counterparty, makes no contact claim and is never read by a workflow guard.
 * `author_display_name` is already resolved by the server from non-secret user
 * columns, so the UI never has to touch a password or hash.
 */
export interface CaseNote {
  id: string;
  opportunity_id: string;
  body: string;
  /** Author user id; the fallback label when the display name is blank. */
  created_by: string;
  author_display_name: string;
  created_at: string;
  mode: Mode;
}

/** Contract `CaseNoteCreate`: the stripped body and the case version token. */
export interface CaseNoteCreate {
  body: string;
  version: number;
}

/**
 * The note routes are case-scoped in the contract (`/cases/{id}/notes`); the
 * server resolves the case's region and mode and answers `403`/`404` itself.
 * `regionCode` is kept in the call-site signature because every case panel is
 * addressed from one active region; an unset code is a programming error, not
 * an authorization decision.
 */
async function caseNotesPath(regionCode: string, caseId: string): Promise<string> {
  if (!regionCode.trim()) {
    throw new Error('A region code is required to address case notes.');
  }
  return `/cases/${encodeURIComponent(caseId)}/notes`;
}

/** GET /cases/{id}/notes?mode=… — oldest first; Phase 1 has no nested paging. */
export async function fetchCaseNotes(
  regionCode: string,
  caseId: string,
  mode: Mode = 'LIVE',
): Promise<CaseNote[]> {
  const path = await caseNotesPath(regionCode, caseId);
  return requestJson<CaseNote[]>(
    `${path}?mode=${encodeURIComponent(mode)}`,
    { fallbackMessage: 'The case notes could not be loaded.' },
  );
}

/**
 * POST /cases/{id}/notes — append one note in every status, including terminal.
 *
 * The write takes the case `version` and bumps it (D-48), so a stale value is
 * `409 STALE_VERSION` and nothing is inserted. The contract has no `mode`
 * parameter on the write: the server stamps the note from the case row. The
 * `mode` argument is kept on the call site so the panel and its parent pass one
 * namespace value; it is deliberately never sent as an authorization input.
 */
export async function addCaseNote(
  regionCode: string,
  caseId: string,
  body: CaseNoteCreate,
  mode: Mode = 'LIVE',
): Promise<CaseNote> {
  const path = await caseNotesPath(regionCode, caseId);
  // `mode` is the active namespace shown by the page. The server derives the
  // stored note mode from the case, never from this value.
  void mode;
  return requestJson<CaseNote>(path, {
    method: 'POST',
    body,
    fallbackMessage: 'The case note could not be added.',
  });
}
