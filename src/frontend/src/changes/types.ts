/**
 * Types for the read-only global change log (`GET /changes`, D-94, AC-32).
 *
 * Contract: `docs/contracts/openapi.yaml` — `ChangeRow`, `ChangeListResponse`,
 * `AuditActor` and `ChangeEntity`. `schema_version`-style unknown fields are
 * ignored by the tolerant parser in `changes/model.ts`; nothing here is
 * writable from the UI.
 */

import type { Mode } from '@/lib/api';

/** The two section footers that own a change-log trigger. */
export type ChangeSection = 'case' | 'stockpile';

/** Contract `AuditActor`: `username` is null for a SYSTEM/AI actor. */
export interface ChangeActor {
  type: string;
  id: string | null;
  username: string | null;
}

/** Contract `ChangeEntity`: the audited entity type and its id (or null). */
export interface ChangeEntity {
  type: string;
  id: string | null;
}

/** One audited domain change. One row per event; events are never merged. */
export interface ChangeRow {
  id: string;
  created_at: string;
  mode: Mode;
  actor: ChangeActor;
  action: string;
  entity: ChangeEntity;
  /**
   * Stored audit snapshot passed through verbatim. `null` means the writer
   * recorded no snapshot on that side; it is not an empty object.
   */
  before: unknown;
  after: unknown;
}

/** Contract `ChangeListResponse`: one mode-scoped page of domain changes. */
export interface ChangeListResponse {
  generated_at: string;
  mode: Mode;
  /** Rows in this page, not the total number of matching rows in the log. */
  count: number;
  next_offset: number | null;
  items: ChangeRow[];
}

/** Query for `GET /changes`; `mode` is always sent. */
export interface ChangeQuery {
  mode: Mode;
  entityType?: string;
  entityId?: string;
  action?: string;
  since?: string;
  until?: string;
  limit?: number;
  offset?: number;
}
