import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '@/lib/api';
import {
  adminUsersPath,
  createAdminUser,
  fetchAdminUsers,
  updateAdminUser,
} from '@/lib/apiUsers';
import { REGION_IDS, errorResponse } from '@/test/globalOverview';
import { stubReportsFetch } from '@/test/globalReports';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('apiUsers', () => {
  it('builds a filtered, paged list path without a mode parameter', () => {
    const path = adminUsersPath({
      q: 'ana lyst',
      active: false,
      role: 'manager',
      page: 2,
      pageSize: 50,
    });
    const url = new URL(path, 'http://localhost');
    expect(url.pathname).toBe('/admin/users');
    expect(url.searchParams.get('q')).toBe('ana lyst');
    expect(url.searchParams.get('active')).toBe('false');
    expect(url.searchParams.get('role')).toBe('manager');
    expect(url.searchParams.get('page')).toBe('2');
    expect(url.searchParams.get('page_size')).toBe('50');
    expect(url.searchParams.has('mode')).toBe(false);
  });

  it('GETs the user list and never invents a password field', async () => {
    const stub = stubReportsFetch();
    const response = await fetchAdminUsers({ page: 1 });

    expect(stub.calls.users).toHaveLength(1);
    expect(stub.calls.users[0]?.method).toBe('GET');
    expect(response.items[0]).not.toHaveProperty('password');
    expect(response.items[0]).not.toHaveProperty('password_hash');
  });

  it('sends exactly one POST body on create', async () => {
    const stub = stubReportsFetch();
    await createAdminUser({
      username: 'newuser',
      display_name: 'New User',
      password: 'S3cret-pass',
      roles: ['specialist'],
      region_ids: [REGION_IDS['SAM-AMZ']!],
      permissions: ['CASE_OPEN'],
    });

    expect(stub.calls.userCreate).toHaveLength(1);
    expect(stub.calls.userCreate[0]?.method).toBe('POST');
    expect(stub.calls.userCreate[0]?.body).toEqual({
      username: 'newuser',
      display_name: 'New User',
      password: 'S3cret-pass',
      roles: ['specialist'],
      region_ids: [REGION_IDS['SAM-AMZ']],
      permissions: ['CASE_OPEN'],
    });
  });

  it('PATCHes only the editable fields and surfaces the server message verbatim', async () => {
    const stub = stubReportsFetch();
    await updateAdminUser('user-1', { active: false });
    expect(stub.calls.userUpdate[0]?.method).toBe('PATCH');
    expect(stub.calls.userUpdate[0]?.body).toEqual({ active: false });

    vi.unstubAllGlobals();
    stubReportsFetch({
      userUpdate: () => errorResponse(409, 'A user with that username already exists'),
    });
    await expect(updateAdminUser('user-1', { active: false })).rejects.toMatchObject({
      status: 409,
      message: 'A user with that username already exists',
    });
    await expect(updateAdminUser('user-1', { active: false })).rejects.toBeInstanceOf(
      ApiError,
    );
  });
});
