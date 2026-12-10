/**
 * Notification list and read-state mutations (own rows only).
 *
 * Split out of the former `lib/api.ts` monolith (T1-83); re-exported unchanged
 * from `lib/api.ts`.
 */

import type { Mode } from './contract';
import { request } from './http';

/* ----------------------------- notifications ----------------------------- */

export type NotificationType =
  | 'ALERT_NEW'
  | 'ALERT_UPDATED'
  | 'CASE_ASSIGNED'
  | 'APPROVAL_REQUEST'
  | 'STALE_DATA'
  | 'DEADLINE';

export type NotificationCategory =
  | 'ALERTS'
  | 'CASES'
  | 'APPROVALS'
  | 'DATA_HEALTH'
  | 'DEADLINES';

export type NotificationEntityType =
  | 'WEATHER_ALERT'
  | 'ACQUISITION_OPPORTUNITY'
  | 'REGION'
  /**
   * Accepted defensively for a legacy/forward row. v0.3 stockpile edits emit no
   * notification, so the server enum omits it; the UI resolves it to the global
   * stockpile rather than rendering a broken link.
   */
  | 'STOCKPILE';

export interface NotificationRecord {
  id: string;
  type: NotificationType;
  category: NotificationCategory;
  entity_type: NotificationEntityType;
  entity_id: string;
  read_at: string | null;
  created_at: string;
  mode: Mode;
  unread: boolean;
}

export interface NotificationList {
  count: number;
  total: number;
  page: number;
  page_size: number;
  unread_total: number;
  items: NotificationRecord[];
}

export interface NotificationReadAll {
  updated: number;
  unread_total: number;
  read_at: string;
}

export function getNotifications(
  options: {
    unreadOnly?: boolean;
    page?: number;
    pageSize?: number;
    mode?: Mode;
  } = {},
): Promise<NotificationList> {
  const params = new URLSearchParams();
  params.set('mode', options.mode ?? 'LIVE');
  if (options.unreadOnly) params.set('unread_only', 'true');
  if (options.page !== undefined) params.set('page', String(options.page));
  if (options.pageSize !== undefined) {
    params.set('page_size', String(options.pageSize));
  }
  return request<NotificationList>(`/notifications?${params.toString()}`);
}

/** POST /notifications/{notification_id}/read — own rows only. */
export function markNotificationRead(
  notificationId: string,
  mode: Mode = 'LIVE',
): Promise<NotificationRecord> {
  return request<NotificationRecord>(
    `/notifications/${encodeURIComponent(notificationId)}/read?mode=${mode}`,
    { method: 'POST' },
  );
}

/** POST /notifications/read-all — marks every unread own row in the mode. */
export function markAllNotificationsRead(
  mode: Mode = 'LIVE',
): Promise<NotificationReadAll> {
  return request<NotificationReadAll>(`/notifications/read-all?mode=${mode}`, {
    method: 'POST',
  });
}
