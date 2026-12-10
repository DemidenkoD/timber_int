import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, request, type APIRequestContext, type Page } from '@playwright/test';

/**
 * Helpers for E2E runs against the real local Compose stack.
 *
 * Credentials come from the gitignored root `users.local` (D-106), the same
 * contract the backend seed reads (`USERS_SEED_FILE`, default `users.local` at
 * the repo root; template `users.local.example`). The `admin` row is the
 * seeded operator; nothing is committed and no password is ever printed.
 * `E2E_ADMIN_USERNAME` / `E2E_ADMIN_PASSWORD` still win when *both* are set, so
 * CI can inject the operator without writing a file. Role-scoped UI behaviour
 * is exercised with the documented fixture in `role-shell.spec.ts`.
 */
const API_ORIGIN = process.env.E2E_API_ORIGIN ?? 'http://127.0.0.1:8000';

/**
 * Playwright resolves a leading "/" against the origin, not the base path, so
 * every request path is relative to `/api/v1/`.
 */
export const API_BASE = `${API_ORIGIN}/api/v1/`;

export function apiPath(pathname: string): string {
  return pathname.replace(/^\/+/, '');
}

export interface Credentials {
  username: string;
  password: string;
}

/**
 * One row of the root `users.local` contract (D-106): shared by the backend
 * seed and this harness. `users.local.example` is the committed template.
 */
interface UsersSeedRow {
  username?: string;
  display_name?: string;
  roles?: string[];
  region_code?: string | null;
  password?: string;
}

interface UsersSeedFile {
  version?: number;
  users?: UsersSeedRow[];
}

/**
 * `USERS_SEED_FILE` wins (shared with the backend seed); otherwise
 * `users.local` at the repo root, resolved from `tests/e2e/support`.
 */
export function usersSeedPath(): string {
  return process.env.USERS_SEED_FILE ?? resolve(__dirname, '..', '..', '..', 'users.local');
}

/** Reads the file on every call so `USERS_SEED_FILE` can change per run. */
function readAdminRow(): UsersSeedRow {
  const file = usersSeedPath();
  let raw: string;
  try {
    raw = readFileSync(file, 'utf8');
  } catch {
    throw new Error(
      `users.local is required for the E2E suite and was not readable at ${file}. ` +
        'Create it from users.local.example (D-106) or point USERS_SEED_FILE at it.',
    );
  }
  let parsed: UsersSeedFile;
  try {
    parsed = JSON.parse(raw) as UsersSeedFile;
  } catch {
    throw new Error(`users.local at ${file} is not valid JSON (see users.local.example).`);
  }
  const admin = (parsed.users ?? []).find((row) => (row.roles ?? []).includes('admin'));
  if (!admin || !admin.username || !admin.password) {
    throw new Error(
      `users.local at ${file} has no "admin" row with a username and non-empty password ` +
        '(copy users.local.example and fill the passwords; D-106).',
    );
  }
  return admin;
}

/**
 * The seeded operator for the real-stack specs: the `admin` row of
 * `users.local`, unless both `E2E_ADMIN_USERNAME` and `E2E_ADMIN_PASSWORD` are
 * set (explicit CI injection). Errors never include the password value.
 */
export function adminCredentials(): Credentials {
  const username = process.env.E2E_ADMIN_USERNAME;
  const password = process.env.E2E_ADMIN_PASSWORD;
  if (username && password) {
    return { username, password };
  }
  const admin = readAdminRow();
  return { username: admin.username as string, password: admin.password as string };
}

export interface Region {
  id: string;
  code: string;
  name: string;
}

export interface SessionUser {
  id: string;
  username: string;
  display_name: string;
  roles: string[];
  region_codes: string[];
}

export class StackApi {
  private constructor(
    readonly context: APIRequestContext,
    readonly token: string,
  ) {}

  static async open(credentials: Credentials = adminCredentials()): Promise<StackApi> {
    const context = await request.newContext({ baseURL: API_BASE });
    const response = await context.post(apiPath('/auth/login'), { data: credentials });
    expect(response.status(), 'seeded operator login').toBe(200);
    const body = (await response.json()) as { access_token?: string };
    expect(typeof body.access_token, 'access token present').toBe('string');
    return new StackApi(context, body.access_token as string);
  }

  private auth(): Record<string, string> {
    return { authorization: `Bearer ${this.token}` };
  }

  async get<T>(pathname: string): Promise<{ status: number; body: T }> {
    const response = await this.context.get(apiPath(pathname), { headers: this.auth() });
    let body: T;
    try {
      body = (await response.json()) as T;
    } catch {
      body = undefined as unknown as T;
    }
    return { status: response.status(), body };
  }

  async post<T>(
    pathname: string,
    data?: unknown,
  ): Promise<{ status: number; body: T }> {
    const response = await this.context.post(apiPath(pathname), {
      headers: this.auth(),
      data,
    });
    let body: T;
    try {
      body = (await response.json()) as T;
    } catch {
      body = undefined as unknown as T;
    }
    return { status: response.status(), body };
  }

  async regions(mode: 'LIVE' | 'REPLAY' = 'LIVE'): Promise<Region[]> {
    const { status, body } = await this.get<Region[]>(`/regions?mode=${mode}`);
    expect(status, `GET /regions?mode=${mode}`).toBe(200);
    return body;
  }

  async region(code: string, mode: 'LIVE' | 'REPLAY' = 'LIVE'): Promise<Region> {
    const regions = await this.regions(mode);
    const match = regions.find((region) => region.code === code);
    expect(match, `region ${code} exists in ${mode}`).toBeTruthy();
    return match as Region;
  }

  async me(): Promise<SessionUser> {
    const { status, body } = await this.get<SessionUser>('/auth/me');
    expect(status).toBe(200);
    return body;
  }

  async close(): Promise<void> {
    await this.context.dispose();
  }
}

export async function loginViaUi(page: Page, credentials: Credentials = adminCredentials()): Promise<void> {
  await page.goto('/login');
  await page.locator('#login-username').fill(credentials.username);
  await page.locator('#login-password').fill(credentials.password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page).not.toHaveURL(/\/login$/);
}

/**
 * Provider/feed vocabulary, mirrored from the product so the specs can derive
 * the expected label instead of hardcoding a provider state:
 * `src/frontend/src/shell/feedStatus.ts` (normalisation) and
 * `src/frontend/src/components/layout/freshness.ts` (`worstFeedState`,
 * `conservativeWarningsState`). A provider corpus is empty until the ingestion
 * cycle repopulates it, so a spec must never require a specific provider state.
 */
export type FeedLabel = 'FRESH' | 'STALE' | 'PARTIAL' | 'FAILED' | 'UNKNOWN';

/** `normalizeFeedState`: map a provider-like state onto the UI vocabulary. */
export function feedLabel(raw: string | null | undefined): FeedLabel {
  switch ((raw ?? '').toUpperCase()) {
    case 'OK':
    case 'FRESH':
    case 'SUCCESS':
    case 'HEALTHY':
      return 'FRESH';
    case 'STALE':
      return 'STALE';
    case 'PARTIAL':
    case 'DEGRADED':
    case 'WARN':
    case 'WARNING':
      return 'PARTIAL';
    case 'FAILED':
    case 'FAILURE':
    case 'ERROR':
    case 'DOWN':
      return 'FAILED';
    default:
      return 'UNKNOWN';
  }
}

/** `FEED_ORDER`: UNKNOWN is the worst state, FRESH the best. */
const FEED_ORDER: Record<FeedLabel, number> = {
  FRESH: 0,
  PARTIAL: 1,
  STALE: 2,
  FAILED: 3,
  UNKNOWN: 4,
};

export interface WarningsCoveragePayload {
  coverage_state: string;
  coverage: Array<{
    provider: string;
    status: string;
    national?: boolean;
    reason?: string | null;
    last_success_at?: string | null;
  }>;
  gaps: Array<{
    country: string;
    status: string;
    provider?: string | null;
    reason?: string | null;
    banner?: string | null;
  }>;
}

/**
 * The legend's official-warnings state (`MapPage.layerStatuses`): the declared
 * coverage state, never FRESH when the same response declares gaps.
 */
export function warningsCoverageState(payload: WarningsCoveragePayload): FeedLabel {
  const declared = feedLabel(payload.coverage_state);
  return declared === 'FRESH' && payload.gaps.length > 0 ? 'PARTIAL' : declared;
}

/**
 * The integration-health strip's warnings row state (`freshness.ts`): the worst
 * of the declared coverage state and every national provider status, then the
 * same gap conservatism. With no per-provider coverage row the row is UNKNOWN.
 */
export function warningsStripState(payload: WarningsCoveragePayload): FeedLabel {
  if (payload.coverage.length === 0) return 'UNKNOWN';
  let worst = feedLabel(payload.coverage_state);
  for (const entry of payload.coverage) {
    if (!entry.national) continue;
    const state = feedLabel(entry.status);
    if (FEED_ORDER[state] > FEED_ORDER[worst]) worst = state;
  }
  return worst === 'FRESH' && payload.gaps.length > 0 ? 'PARTIAL' : worst;
}

/** Fails when a response carries a credential-shaped field or a provider key. */export function assertNoSecrets(payload: unknown, label: string): void {
  const text = JSON.stringify(payload ?? '');
  for (const needle of ['api_key', 'apiKey', 'GEMINI', 'gemini', 'password', 'secret', 'Bearer ']) {
    expect(text.includes(needle), `${label} must not expose ${needle}`).toBe(false);
  }
}
