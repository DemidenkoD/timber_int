/**
 * Pure helpers for the read-only change-log panels (D-94, AC-32).
 *
 * The panel renders the stored audit payload verbatim. It never reconstructs a
 * change from current state and never merges two events. Unknown response
 * fields are ignored; malformed rows are dropped rather than invented, and a
 * count/rows difference is surfaced by the panel as PARTIAL.
 */

import {
  formatUtcInstant,
  shortId,
  type LoadFailure,
} from '@/cases/format';
import type { Mode } from '@/lib/api';
import type {
  ChangeActor,
  ChangeEntity,
  ChangeListResponse,
  ChangeRow,
  ChangeSection,
} from '@/changes/types';

/** `entity_type` sent for each section unless the panel is widened. */
export const SECTION_ENTITY_TYPE: Record<ChangeSection, string> = {
  case: 'case',
  stockpile: 'stockpile',
};

/** ADMIN/MANAGER only (D-94). UI visibility is convenience, not authorization. */
export function hasChangeLogRole(roles: readonly string[] | undefined): boolean {
  if (!roles) return false;
  return roles.some((role) => {
    const normalized = role.toLowerCase();
    return normalized === 'admin' || normalized === 'manager';
  });
}

export function sectionLabel(section: ChangeSection): string {
  return section === 'case' ? 'Case' : 'Stockpile';
}

/**
 * The contract's `username`, or the honest actor type when it is null:
 * `SYSTEM`, `AI`, or `UNKNOWN`. A USER with a null username is `UNKNOWN`,
 * never a fabricated login.
 */
export function actorLabel(actor: ChangeActor | null | undefined): string {
  const username = actor?.username?.trim();
  if (username) return username;
  const type = actor?.type ?? 'UNKNOWN';
  if (type === 'SYSTEM' || type === 'AI') return type;
  return 'UNKNOWN';
}

/** `type · short-id`, with an explicit `—` when the id is null. */
export function entityLabel(entity: ChangeEntity | null | undefined): string {
  const type = entity?.type?.trim() || 'UNKNOWN';
  return `${type} · ${shortId(entity?.id ?? null)}`;
}

/** UTC plus a clearly labelled browser-local rendering of the same instant. */
export function formatUtcAndLocal(value: string | null | undefined): {
  utc: string;
  local: string;
} {
  return { utc: formatUtcInstant(value), local: formatLocalInstant(value) };
}

function formatLocalInstant(value: string | null | undefined): string {
  if (!value) return 'UNKNOWN';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return 'UNKNOWN';
  try {
    return new Intl.DateTimeFormat(undefined, {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      timeZoneName: 'short',
    }).format(parsed);
  } catch {
    return parsed.toLocaleString();
  }
}

/** Error copy for the panel; 403 and 422 are rendered as their own states. */
export function changeFailureCopy(
  failure: LoadFailure,
  mode: Mode,
): { title: string; message: string } {
  if (failure.status === 403) {
    return {
      title: 'Change log access refused (403)',
      message: failure.message,
    };
  }
  if (failure.status === 422) {
    return {
      title: 'Filters rejected by the server (422)',
      message: `${failure.message} The log is unchanged; adjust or clear the action and time-range filters.`,
    };
  }
  return {
    title: 'Change log could not be loaded',
    message: `${failure.message} No rows are shown. The log is UNKNOWN, not empty, in the ${mode} namespace.`,
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function readString(value: unknown): string | null {
  return typeof value === 'string' ? value : null;
}

function parseActor(raw: unknown): ChangeActor {
  const record = isRecord(raw) ? raw : {};
  return {
    type: readString(record.type)?.trim() || 'UNKNOWN',
    id: readString(record.id),
    username: readString(record.username),
  };
}

function parseEntity(raw: unknown): ChangeEntity {
  const record = isRecord(raw) ? raw : {};
  return {
    type: readString(record.type)?.trim() || 'UNKNOWN',
    id: readString(record.id),
  };
}

function parseRow(
  raw: unknown,
  requestedMode: Mode,
  index: number,
): ChangeRow | null {
  if (!isRecord(raw)) return null;
  const id = readString(raw.id) || `unknown-${index}`;
  const mode =
    raw.mode === 'REPLAY' || raw.mode === 'LIVE' ? raw.mode : requestedMode;
  return {
    id,
    created_at: readString(raw.created_at) ?? '',
    mode,
    actor: parseActor(raw.actor),
    action: readString(raw.action) ?? 'UNKNOWN',
    entity: parseEntity(raw.entity),
    // Extra fields on the row are ignored; a missing snapshot is null.
    before: raw.before === undefined ? null : raw.before,
    after: raw.after === undefined ? null : raw.after,
  };
}

/**
 * Tolerant parser for `ChangeListResponse`. Extra/unknown fields are ignored.
 * A payload without an `items` array is a contract failure, not an empty log,
 * so it throws and the panel shows an error rather than a false empty state.
 */
export function parseChangePage(
  payload: unknown,
  requestedMode: Mode,
): ChangeListResponse {
  if (!isRecord(payload)) {
    throw new Error('The change log response was not a JSON object.');
  }
  if (!Array.isArray(payload.items)) {
    throw new Error('The change log response did not include an items array.');
  }

  const parsedRows = payload.items.map((raw, index) =>
    parseRow(raw, requestedMode, index),
  );
  const items = parsedRows.filter((row): row is ChangeRow => row !== null);
  const count =
    typeof payload.count === 'number' &&
    Number.isFinite(payload.count) &&
    payload.count >= 0
      ? payload.count
      : items.length;
  // `next_offset` is the only paging cursor. A missing/invalid value is a
  // contract failure: it must not be rendered as a false "end of the log".
  let nextOffset: number | null;
  if (payload.next_offset === null) {
    nextOffset = null;
  } else if (
    typeof payload.next_offset === 'number' &&
    Number.isInteger(payload.next_offset) &&
    payload.next_offset >= 0
  ) {
    nextOffset = payload.next_offset;
  } else {
    throw new Error('The change log response had an invalid next_offset.');
  }
  const mode =
    payload.mode === 'REPLAY' || payload.mode === 'LIVE'
      ? payload.mode
      : requestedMode;

  return {
    generated_at: readString(payload.generated_at) ?? '',
    mode,
    count,
    next_offset: nextOffset,
    items,
  };
}
