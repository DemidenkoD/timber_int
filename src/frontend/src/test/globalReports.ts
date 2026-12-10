/**
 * Fixtures and a fetch stub for the Global Cases / Contractors tests and the
 * admin Users tests (T1-38). v0.3 removed the order ledger.
 *
 * The stub serves only the same-origin endpoints the screens use and records
 * every URL plus the POST/PATCH body so a test can assert that exactly one
 * request and exactly one payload were sent.
 */

import { vi } from 'vitest';
import type { RegionRecord } from '@/lib/api';
import type {
  OverviewCaseRow,
  OverviewCasesResponse,
  OverviewContractorDetailResponse,
  OverviewContractorRegionRow,
  OverviewContractorRow,
  OverviewContractorsResponse,
  OutcomeGroup,
  Mode,
  ReportingScope,
} from '@/lib/apiGlobal';
import type {
  AdminUser,
  AdminUserListResponse,
  UserPermission,
  UserRoleValue,
} from '@/lib/apiUsers';
import {
  REGION_IDS,
  jsonResponse,
  regionRecords,
  scope,
} from '@/test/globalOverview';

export const SPECIES_IDS = {
  ipe: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
  mahogany: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
  teak: 'cccccccc-cccc-cccc-cccc-cccccccccccc',
};

export const CONTRACTOR_IDS = {
  alpha: 'dddddddd-dddd-dddd-dddd-dddddddddddd',
  beta: 'eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee',
};

export const USER_IDS = {
  admin: 'ffffffff-ffff-ffff-ffff-ffffffffffff',
  analyst: '99999999-9999-9999-9999-999999999999',
};

// ---------------------------------------------------------------------------
// Cases
// ---------------------------------------------------------------------------

/**
 * Deterministic D-81-style reference for fixtures only. Production references
 * are server-assigned; the UI never derives one.
 */
export function fixtureReference(id: string): string {
  const digest = Array.from(id).reduce(
    (value, char) => (value * 33 + char.charCodeAt(0)) % 9000,
    0,
  );
  return `AMZ-MAH-${String(1000 + digest)}`;
}

export function caseRow(
  id: string,
  overrides: Partial<OverviewCaseRow> = {},
): OverviewCaseRow {
  const number = id.toUpperCase();
  return {
    case_id: `case-${id}`,
    case_key: `CASE-${number}`,
    reference: fixtureReference(id),
    title: `Case ${number}`,
    region_id: REGION_IDS['SAM-AMZ']!,
    region_code: 'SAM-AMZ',
    status: 'IN_PROGRESS',
    outcome: 'ONGOING',
    priority_score: 7.25,
    owner_id: 'user-owner-0000',
    created_at: '2026-12-01T08:00:00Z',
    closed_at: null,
    acquired_volume_m3: null,
    awarded_contractor: null,
    species_ids: [SPECIES_IDS.ipe],
    ...overrides,
  };
}

export function casesFixture(
  options: {
    outcomeGroup?: OutcomeGroup;
    items?: OverviewCaseRow[];
    total?: number;
    page?: number;
    pageSize?: number;
    scope?: Partial<ReportingScope>;
    mode?: Mode;
  } = {},
): OverviewCasesResponse {
  const items =
    options.items ??
    [
      caseRow('1'),
      caseRow('2', {
        region_id: REGION_IDS['LAT-GULF']!,
        region_code: 'LAT-GULF',
        awarded_contractor: { id: CONTRACTOR_IDS.alpha, name: 'Alpha Salvage' },
        species_ids: [SPECIES_IDS.ipe, SPECIES_IDS.mahogany],
      }),
    ];
  return {
    generated_at: '2026-12-07T10:00:00Z',
    mode: options.mode ?? 'LIVE',
    scope: scope(options.scope),
    outcome_group: options.outcomeGroup ?? 'ongoing',
    count: items.length,
    total: options.total ?? items.length,
    page: options.page ?? 1,
    page_size: options.pageSize ?? 25,
    items,
  };
}

// ---------------------------------------------------------------------------
// Contractors
// ---------------------------------------------------------------------------

export function contractorRow(
  id: string,
  overrides: Partial<OverviewContractorRow> = {},
): OverviewContractorRow {
  return {
    contractor_id: `contractor-${id}`,
    name: `Contractor ${id}`,
    approval_status: 'APPROVED',
    coverage_regions: [
      { id: REGION_IDS['SAM-AMZ']!, code: 'SAM-AMZ', name: 'Amazon' },
    ],
    closed_cases: 3,
    successful_cases: 2,
    failed_cases: 1,
    success_rate: 2 / 3,
    acquired_volume_m3_total: 12.5,
    last_acquisition_at: '2026-12-05T09:00:00Z',
    ...overrides,
  };
}

export function contractorsFixture(
  options: {
    items?: OverviewContractorRow[];
    total?: number;
    page?: number;
    pageSize?: number;
    scope?: Partial<ReportingScope>;
    mode?: Mode;
  } = {},
): OverviewContractorsResponse {
  const items =
    options.items ??
    [
      contractorRow('alpha', { contractor_id: CONTRACTOR_IDS.alpha, name: 'Alpha Salvage' }),
      contractorRow('beta', {
        contractor_id: CONTRACTOR_IDS.beta,
        name: 'Beta Timber',
        approval_status: 'PENDING',
        closed_cases: 0,
        successful_cases: 0,
        failed_cases: 0,
        success_rate: null,
        acquired_volume_m3_total: null,
        last_acquisition_at: null,
      }),
    ];
  return {
    generated_at: '2026-12-07T10:00:00Z',
    mode: options.mode ?? 'LIVE',
    scope: scope(options.scope),
    count: items.length,
    total: options.total ?? items.length,
    page: options.page ?? 1,
    page_size: options.pageSize ?? 25,
    items,
  };
}

export function contractorRegionRow(
  code: string,
  overrides: Partial<OverviewContractorRegionRow> = {},
): OverviewContractorRegionRow {
  return {
    region_id: REGION_IDS[code] ?? code,
    region_code: code,
    closed_cases: 2,
    successful_cases: 1,
    acquired_volume_m3_total: 8.5,
    last_acquisition_at: '2026-12-04T12:00:00Z',
    ...overrides,
  };
}

export function contractorDetailFixture(
  options: {
    contractor?: Partial<OverviewContractorRow>;
    regions?: OverviewContractorRegionRow[];
    recentCases?: OverviewCaseRow[];
    scope?: Partial<ReportingScope>;
    mode?: Mode;
  } = {},
): OverviewContractorDetailResponse {
  const recentCases =
    options.recentCases ??
    [
      caseRow('9', {
        status: 'CLOSED',
        outcome: 'SUCCESS',
        closed_at: '2026-12-04T12:00:00Z',
        acquired_volume_m3: 8.5,
        awarded_contractor: { id: CONTRACTOR_IDS.alpha, name: 'Alpha Salvage' },
      }),
    ];
  return {
    generated_at: '2026-12-07T10:00:00Z',
    mode: options.mode ?? 'LIVE',
    scope: scope(options.scope),
    contractor: contractorRow('alpha', {
      contractor_id: CONTRACTOR_IDS.alpha,
      name: 'Alpha Salvage',
      ...options.contractor,
    }),
    regions: options.regions ?? [contractorRegionRow('SAM-AMZ')],
    recent_cases: recentCases,
    count: recentCases.length,
    page: 1,
    page_size: 50,
  };
}

// ---------------------------------------------------------------------------
// Users
// ---------------------------------------------------------------------------

export function adminUser(overrides: Partial<AdminUser> = {}): AdminUser {
  return {
    id: USER_IDS.analyst,
    username: 'analyst',
    display_name: 'Demo Analyst',
    roles: ['specialist'] as UserRoleValue[],
    region_ids: [REGION_IDS['SAM-AMZ']!],
    region_codes: ['SAM-AMZ'],
    active: true,
    permissions: ['CASE_OPEN'] as UserPermission[],
    effective_permissions: ['CASE_OPEN'] as UserPermission[],
    created_at: '2026-11-01T08:00:00Z',
    updated_at: '2026-11-02T08:00:00Z',
    ...overrides,
  };
}

export function usersFixture(
  options: { items?: AdminUser[]; total?: number; page?: number; pageSize?: number } = {},
): AdminUserListResponse {
  const items =
    options.items ??
    [
      adminUser({
        id: USER_IDS.admin,
        username: 'root',
        display_name: 'Root Administrator',
        roles: ['admin'],
        region_ids: ['*'],
        region_codes: ['SAM-AMZ', 'LAT-GULF', 'IND-WGH', 'CHN-YUN', 'SEA-ISL'],
        permissions: ['CASE_OPEN'],
        effective_permissions: ['CASE_OPEN'],
      }),
      adminUser(),
    ];
  return {
    count: items.length,
    total: options.total ?? items.length,
    page: options.page ?? 1,
    page_size: options.pageSize ?? 25,
    items,
  };
}

// ---------------------------------------------------------------------------
// Fetch stub
// ---------------------------------------------------------------------------

export interface RequestCall {
  url: URL;
  method: string;
  body: unknown;
}

export type StubHandler = (
  url: URL,
  call: number,
  init: RequestInit | undefined,
) => Response | Promise<Response>;

export interface ReportHandlers {
  cases?: StubHandler;
  contractors?: StubHandler;
  contractorDetail?: StubHandler;
  regions?: StubHandler;
  users?: StubHandler;
  userCreate?: StubHandler;
  userUpdate?: StubHandler;
}

export interface ReportFetchStub {
  calls: {
    cases: URL[];
    contractors: URL[];
    contractorDetail: URL[];
    regions: URL[];
    users: RequestCall[];
    userCreate: RequestCall[];
    userUpdate: RequestCall[];
  };
  fetchMock: ReturnType<typeof vi.fn>;
}

function parseBody(init: RequestInit | undefined): unknown {
  if (!init || typeof init.body !== 'string') return undefined;
  try {
    return JSON.parse(init.body) as unknown;
  } catch {
    return init.body;
  }
}

function modeOf(url: URL): Mode {
  return url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
}

export function stubReportsFetch(handlers: ReportHandlers = {}): ReportFetchStub {
  const calls: ReportFetchStub['calls'] = {
    cases: [],
    contractors: [],
    contractorDetail: [],
    regions: [],
    users: [],
    userCreate: [],
    userUpdate: [],
  };

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    const method = (init?.method ?? 'GET').toUpperCase();

    if (url.pathname === '/api/v1/overview/cases') {
      calls.cases.push(url);
      if (handlers.cases) return handlers.cases(url, calls.cases.length, init);
      const page = Number.parseInt(url.searchParams.get('page') ?? '1', 10);
      const pageSize = Number.parseInt(url.searchParams.get('page_size') ?? '25', 10);
      return jsonResponse(
        casesFixture({
          mode: modeOf(url),
          outcomeGroup: (url.searchParams.get('outcome_group') ?? 'ongoing') as OutcomeGroup,
          page,
          pageSize,
        }),
      );
    }

    if (url.pathname === '/api/v1/overview/contractors') {
      calls.contractors.push(url);
      if (handlers.contractors) {
        return handlers.contractors(url, calls.contractors.length, init);
      }
      return jsonResponse(contractorsFixture({ mode: modeOf(url) }));
    }

    if (url.pathname.startsWith('/api/v1/overview/contractors/')) {
      calls.contractorDetail.push(url);
      if (handlers.contractorDetail) {
        return handlers.contractorDetail(url, calls.contractorDetail.length, init);
      }
      return jsonResponse(contractorDetailFixture({ mode: modeOf(url) }));
    }

    if (url.pathname === '/api/v1/regions') {
      calls.regions.push(url);
      if (handlers.regions) return handlers.regions(url, calls.regions.length, init);
      return jsonResponse(regionRecords(modeOf(url)));
    }

    if (url.pathname === '/api/v1/admin/users') {
      const call = { url, method, body: parseBody(init) };
      if (method === 'POST') {
        calls.userCreate.push(call);
        if (handlers.userCreate) {
          return handlers.userCreate(url, calls.userCreate.length, init);
        }
        const body = call.body as { username?: string; display_name?: string; roles?: UserRoleValue[]; region_ids?: string[]; permissions?: UserPermission[] };
        return jsonResponse(
          adminUser({
            id: 'created-user',
            username: body.username ?? 'created',
            display_name: body.display_name ?? 'Created User',
            roles: body.roles ?? ['specialist'],
            region_ids: body.region_ids ?? [],
            region_codes: [],
            permissions: body.permissions ?? [],
            effective_permissions: [],
          }),
          201,
        );
      }
      calls.users.push(call);
      if (handlers.users) return handlers.users(url, calls.users.length, init);
      const page = Number.parseInt(url.searchParams.get('page') ?? '1', 10);
      const pageSize = Number.parseInt(url.searchParams.get('page_size') ?? '25', 10);
      return jsonResponse(usersFixture({ page, pageSize }));
    }

    if (url.pathname.startsWith('/api/v1/admin/users/')) {
      const call = { url, method, body: parseBody(init) };
      calls.userUpdate.push(call);
      if (handlers.userUpdate) {
        return handlers.userUpdate(url, calls.userUpdate.length, init);
      }
      return jsonResponse(adminUser());
    }

    if (url.pathname === '/api/v1/notifications') {
      return jsonResponse({
        count: 0,
        total: 0,
        page: 1,
        page_size: 1,
        unread_total: 0,
        items: [],
      });
    }

    return jsonResponse({ code: 'not_found', message: `No stub for ${url.pathname}` }, 404);
  });

  vi.stubGlobal('fetch', fetchMock);
  return { calls, fetchMock };
}

/** A typed region directory for assertions about the create form's scope. */
export function directoryRecords(): RegionRecord[] {
  return regionRecords();
}
