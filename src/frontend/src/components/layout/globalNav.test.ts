import { describe, expect, it } from 'vitest';
import {
  GLOBAL_SECTIONS,
  globalNavLinks,
  isAdminRole,
} from '@/components/layout/globalNav';

describe('global navigation vocabulary', () => {
  it('keeps the five global destinations and appends Users for an admin only', () => {
    const specialist = globalNavLinks('LIVE', ['specialist']);
    expect(specialist.map((link) => link.id)).toEqual(
      GLOBAL_SECTIONS.map((section) => section.id),
    );
    expect(specialist.some((link) => link.id === 'users')).toBe(false);

    const admin = globalNavLinks('REPLAY', ['manager', 'ADMIN']);
    const users = admin.find((link) => link.id === 'users');
    expect(users).toMatchObject({
      label: 'Users',
      href: '/admin/users',
      adminOnly: true,
    });
    // The mode is carried to the global destinations, never guessed.
    expect(admin.find((link) => link.id === 'stockpile')?.href).toBe(
      '/global/stockpile?mode=REPLAY',
    );
  });

  it('matches the admin role case-insensitively and fails closed without roles', () => {
    expect(isAdminRole(['ADMIN'])).toBe(true);
    expect(isAdminRole(['specialist', 'admin'])).toBe(true);
    expect(isAdminRole(['manager'])).toBe(false);
    expect(isAdminRole([])).toBe(false);
    expect(isAdminRole(undefined)).toBe(false);
  });
});
