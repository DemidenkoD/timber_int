import { describe, expect, it } from 'vitest';
import {
  MIN_REASON_LENGTH,
  canQuickOpen,
  canQuickOpenUser,
  isReasonValid,
  modeAllowsQuickOpen,
  prefilledReason,
} from '@/alerts/quickOpen';

describe('quick-open helpers', () => {
  it('allows exactly the roles the API accepts on POST /cases', () => {
    expect(canQuickOpen(['admin'])).toBe(true);
    expect(canQuickOpen(['specialist'])).toBe(true);
    expect(canQuickOpen(['manager'])).toBe(true);
    expect(canQuickOpen(['viewer'])).toBe(false);
    expect(canQuickOpen(['viewer', 'specialist'])).toBe(true);
    expect(canQuickOpen([])).toBe(false);
    expect(canQuickOpen(null)).toBe(false);
  });

  it('treats manual creation as LIVE only', () => {
    expect(modeAllowsQuickOpen('LIVE')).toBe(true);
    expect(modeAllowsQuickOpen('REPLAY')).toBe(false);
  });

  it('requires both an operational role and the CASE_OPEN grant', () => {
    expect(
      canQuickOpenUser({
        roles: ['specialist'],
        effective_permissions: ['CASE_OPEN'],
      }),
    ).toBe(true);
    expect(
      canQuickOpenUser({
        roles: ['specialist'],
        effective_permissions: [],
      }),
    ).toBe(false);
    expect(
      canQuickOpenUser({
        roles: ['viewer'],
        effective_permissions: ['CASE_OPEN'],
      }),
    ).toBe(false);
    expect(canQuickOpenUser(null)).toBe(false);
  });

  it('prefills the reason from the event and counts only non-blank characters', () => {
    expect(
      prefilledReason({
        alertId: 'a',
        alertType: 'Earthquake',
        headline: 'Event headline',
        regionId: null,
        globalOverlay: true,
      }),
    ).toBe('Earthquake: Event headline');

    expect(isReasonValid('short')).toBe(false);
    expect(isReasonValid('          ')).toBe(false);
    expect(isReasonValid('x'.repeat(MIN_REASON_LENGTH - 1))).toBe(false);
    expect(isReasonValid(`  ${'x'.repeat(MIN_REASON_LENGTH)}  `)).toBe(true);
  });
});
