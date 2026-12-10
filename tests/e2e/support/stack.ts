import { expect, request, type APIRequestContext, type Page } from '@playwright/test';

/**
 * Helpers for E2E runs against the real local Compose stack.
 *
 * Credentials come from the environment only (`E2E_ADMIN_USERNAME` /
 * `E2E_ADMIN_PASSWORD`), are never committed and are never printed. The
 * operator account is the D-24 seeded account; the D-47 regional demo accounts
 * are not seeded when `DEMO_PASSWORD_*` is unset, so role-scoped UI behaviour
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

export function adminCredentials(): Credentials {
  const username = process.env.E2E_ADMIN_USERNAME;
  const password = process.env.E2E_ADMIN_PASSWORD;
  if (!username || !password) {
    throw new Error(
      'E2E_ADMIN_USERNAME and E2E_ADMIN_PASSWORD must be set (seeded operator; never committed).',
    );
  }
  return { username, password };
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

/** Fails when a response carries a credential-shaped field or a provider key. */
export function assertNoSecrets(payload: unknown, label: string): void {
  const text = JSON.stringify(payload ?? '');
  for (const needle of ['api_key', 'apiKey', 'GEMINI', 'gemini', 'password', 'secret', 'Bearer ']) {
    expect(text.includes(needle), `${label} must not expose ${needle}`).toBe(false);
  }
}
