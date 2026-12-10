/**
 * Audit read for the admin screens.
 *
 * Shapes mirror `app/audit/schemas.py`. One page, one namespace: `mode` has no
 * "both" value (C-04, D-35). Split out of the former `lib/api.ts` monolith
 * (T1-83); re-exported unchanged from `lib/api.ts`.
 */

import type { Mode } from './contract';
import { appendQueryValue, request } from './http';

export type ActorType = 'USER' | 'SYSTEM' | 'AI';

export interface AuditRow {
  id: string;
  created_at: string;
  actor_type: ActorType;
  actor_id: string | null;
  actor_username: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  before: unknown | null;
  after: unknown | null;
  request_id: string;
  mode: Mode;
  region_id: string | null;
}

/**
 * `count` is the number of rows in *this page* (`items.length`), not the total
 * number of matching rows. `next_offset` is the only paging cursor.
 */
export interface AuditPage {
  generated_at: string;
  count: number;
  next_offset: number | null;
  items: AuditRow[];
}

export interface AuditQuery {
  action?: string;
  actor_type?: ActorType;
  actor_id?: string;
  entity_type?: string;
  entity_id?: string;
  mode?: Mode;
  since?: string;
  until?: string;
  region_id?: string;
  limit?: number;
  offset?: number;
}

/**
 * GET /admin/audit — one namespace-scoped page. `mode` defaults to LIVE and
 * there is no "both namespaces" value (C-04, D-35).
 */
export function getAudit(query: AuditQuery = {}): Promise<AuditPage> {
  const params = new URLSearchParams();
  params.set('mode', query.mode ?? 'LIVE');
  appendQueryValue(params, 'action', query.action);
  appendQueryValue(params, 'actor_type', query.actor_type);
  appendQueryValue(params, 'actor_id', query.actor_id);
  appendQueryValue(params, 'entity_type', query.entity_type);
  appendQueryValue(params, 'entity_id', query.entity_id);
  appendQueryValue(params, 'since', query.since);
  appendQueryValue(params, 'until', query.until);
  appendQueryValue(params, 'region_id', query.region_id);
  appendQueryValue(params, 'limit', query.limit);
  appendQueryValue(params, 'offset', query.offset);
  return request<AuditPage>(`/admin/audit?${params.toString()}`);
}
