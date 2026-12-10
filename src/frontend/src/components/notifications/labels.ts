import type {
  NotificationCategory,
  NotificationRecord,
  NotificationType,
} from '@/lib/api';

/** Fixed, human-readable labels from the closed notification vocabulary. */
export const NOTIFICATION_TYPE_LABELS: Record<NotificationType, string> = {
  ALERT_NEW: 'New official warning',
  ALERT_UPDATED: 'Official warning updated',
  CASE_ASSIGNED: 'Case assigned to you',
  APPROVAL_REQUEST: 'Case awaiting approval',
  STALE_DATA: 'Data feed is stale',
  DEADLINE: 'Deadline approaching',
};

export const NOTIFICATION_CATEGORY_LABELS: Record<NotificationCategory, string> = {
  ALERTS: 'Alerts',
  CASES: 'Cases',
  APPROVALS: 'Approvals',
  DATA_HEALTH: 'Data health',
  DEADLINES: 'Deadlines',
};

export function notificationLabel(type: NotificationType): string {
  return NOTIFICATION_TYPE_LABELS[type] ?? 'Notification';
}

export function notificationCategoryLabel(category: NotificationCategory): string {
  return NOTIFICATION_CATEGORY_LABELS[category] ?? 'Other';
}

/**
 * Deep link derived from `entity_type`/`entity_id` (D-36: notifications carry
 * no region id). Regional routes resolve against the active region tabs.
 *
 * Unknown or legacy entity types resolve to the app root so the panel renders
 * text rather than a dangling route; the panel never invents a region.
 */
export function notificationHref(
  notification: Pick<NotificationRecord, 'entity_type' | 'entity_id'>,
  activeRegionCode: string | undefined,
): string {
  const base = activeRegionCode ? `/r/${activeRegionCode}` : '';
  switch (notification.entity_type) {
    case 'WEATHER_ALERT':
      return `${base}/alerts?alert=${encodeURIComponent(notification.entity_id)}`;
    case 'ACQUISITION_OPPORTUNITY':
      return `${base}/cases/${encodeURIComponent(notification.entity_id)}`;
    case 'STOCKPILE':
      // The stockpile is global; it is never attributed to the active region.
      return '/global/stockpile';
    case 'REGION':
      return base ? `${base}/workspace` : '/';
    default:
      return '/';
  }
}

export function notificationEntityLabel(entityType: string): string {
  switch (entityType) {
    case 'WEATHER_ALERT':
      return 'Weather alert';
    case 'ACQUISITION_OPPORTUNITY':
      return 'Case';
    case 'STOCKPILE':
      return 'Global stockpile';
    case 'REGION':
      return 'Region';
    default:
      return 'Entity';
  }
}

export function formatNotificationTime(value: string | null): string {
  if (!value) return 'Time UNKNOWN';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Time UNKNOWN';
  return `${date.toISOString().slice(0, 16).replace('T', ' ')} UTC`;
}
