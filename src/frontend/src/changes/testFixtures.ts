/**
 * Contract-shaped fixtures for the change-log tests. They are not imported by
 * the application; each test file wires its own fetch stub around them.
 */

import type { ChangeListResponse, ChangeRow } from '@/changes/types';

export const CHANGE_ID = '33333333-3333-3333-3333-333333333333';
export const CHANGE_ENTITY_ID = '22222222-2222-2222-2222-222222222222';

export function changeRow(overrides: Partial<ChangeRow> = {}): ChangeRow {
  return {
    id: CHANGE_ID,
    created_at: '2026-12-09T10:00:00Z',
    mode: 'LIVE',
    actor: { type: 'USER', id: 'user-1', username: 'ops.manager' },
    action: 'case.transitioned',
    entity: { type: 'case', id: CHANGE_ENTITY_ID },
    before: { status: 'OPEN' },
    after: { status: 'IN_PROGRESS' },
    ...overrides,
  };
}

export function changePage(
  overrides: Partial<ChangeListResponse> = {},
): ChangeListResponse {
  const items = overrides.items ?? [changeRow()];
  return {
    generated_at: '2026-12-09T10:05:00Z',
    mode: 'LIVE',
    count: items.length,
    next_offset: null,
    items,
    ...overrides,
  };
}
