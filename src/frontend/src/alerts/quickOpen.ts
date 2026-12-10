import type { Mode, OfficialWarning, User } from '@/lib/api';
import type { MapFeature } from '@/map/features';

/**
 * Helpers for the manual quick-open action (ADR-0018 §6.3, §9.3).
 *
 * The action reuses `POST /cases`; nothing here infers a relationship, a
 * priority, an eligibility, a compliance decision or an owner.
 */

/** The same role set the API allows on `POST /cases` (`WriteUser`). */
export const QUICK_OPEN_ROLES = ['admin', 'specialist', 'manager'] as const;

/** Server minimum for `ManualCaseCreate.reason`. */
export const MIN_REASON_LENGTH = 10;

export interface QuickOpenEvent {
  /** Weather-alert id sent as `alert_id`. */
  alertId: string;
  alertType: string;
  headline: string;
  /** Stored assignment. `null` means unassigned: the human must choose a region. */
  regionId: string | null;
  /** True only for an unassigned global overlay row (context, not a trigger). */
  globalOverlay: boolean;
}

export function canQuickOpen(roles: readonly string[] | null | undefined): boolean {
  if (!Array.isArray(roles)) return false;
  return roles.some((role) =>
    (QUICK_OPEN_ROLES as readonly string[]).includes(role),
  );
}

/**
 * Effective manual-case creation: an operational role **and** the per-user
 * `CASE_OPEN` grant (D-65). This is cosmetic; the server re-checks both.
 */
export function canQuickOpenUser(
  user: Pick<User, 'roles' | 'effective_permissions'> | null | undefined,
): boolean {
  if (!canQuickOpen(user?.roles)) return false;
  return user?.effective_permissions?.includes('CASE_OPEN') ?? false;
}

/** Manual creation is LIVE only (`create_manual_case` writes the LIVE namespace). */
export function modeAllowsQuickOpen(mode: Mode): boolean {
  return mode === 'LIVE';
}

export function eventFromWarning(
  warning: Pick<OfficialWarning, 'id' | 'alert_type' | 'headline' | 'region_id' | 'category'>,
): QuickOpenEvent {
  return {
    alertId: warning.id,
    alertType: warning.alert_type,
    headline: warning.headline,
    regionId: warning.region_id ?? null,
    globalOverlay: warning.category === 'DISASTER_OVERLAY',
  };
}

/** Build the event from the shared feature list so map and table agree. */
export function eventFromFeature(feature: MapFeature): QuickOpenEvent | null {
  if (!feature.alertId) return null;
  return {
    alertId: feature.alertId,
    alertType: feature.alertType ?? feature.kind,
    headline: feature.name,
    regionId: feature.alertRegionId ?? null,
    globalOverlay: feature.isGlobalOverlay === true,
  };
}

/** `"{alert_type}: {headline}"` — prefilled for the user to edit. */
export function prefilledReason(event: QuickOpenEvent): string {
  return `${event.alertType}: ${event.headline}`;
}

export function isReasonValid(reason: string): boolean {
  return reason.trim().length >= MIN_REASON_LENGTH;
}
