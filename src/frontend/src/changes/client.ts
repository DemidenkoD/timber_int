/**
 * Read-only client for `GET /changes` (D-94, AC-32).
 *
 * Unlike `/admin/audit`, this endpoint is global, ADMIN/MANAGER-only and
 * mode-scoped. Every request carries `mode`, because LIVE and REPLAY rows are
 * separate namespaces and never mix. The module reuses the shared
 * `requestJson` wrapper; `lib/api.ts` and `lib/apiGlobal.ts` stay untouched.
 */

import { requestJson } from '@/lib/jsonRequest';
import { parseChangePage } from '@/changes/model';
import type { ChangeListResponse, ChangeQuery } from '@/changes/types';

/** Build the request path; exported so tests can assert the exact filters. */
export function changeQueryPath(query: ChangeQuery): string {
  const params = new URLSearchParams();
  params.set('mode', query.mode);
  if (query.entityType?.trim()) params.set('entity_type', query.entityType.trim());
  if (query.entityId?.trim()) params.set('entity_id', query.entityId.trim());
  if (query.action?.trim()) params.set('action', query.action.trim());
  if (query.since) params.set('since', query.since);
  if (query.until) params.set('until', query.until);
  params.set('limit', String(query.limit ?? 25));
  params.set('offset', String(query.offset ?? 0));
  return `/changes?${params.toString()}`;
}

/**
 * GET one page of the global change log. The response is parsed defensively so
 * unknown/extra fields are ignored and a malformed envelope is an error, never
 * a fabricated empty page.
 */
export async function fetchChanges(
  query: ChangeQuery,
  options: { signal?: AbortSignal } = {},
): Promise<ChangeListResponse> {
  const payload = await requestJson<unknown>(changeQueryPath(query), {
    ...(options.signal ? { signal: options.signal } : {}),
    fallbackMessage: 'The change log could not be loaded.',
  });
  return parseChangePage(payload, query.mode);
}
