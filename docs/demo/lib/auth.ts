import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, request, type APIRequestContext, type Page } from '@playwright/test';

export interface Credentials {
  username: string;
  password: string;
  displayName?: string;
}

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

export interface RegionRecord {
  id: string;
  code: string;
  name: string;
}

export function demoBaseUrl(): string {
  return (process.env.DEMO_BASE_URL ?? 'http://127.0.0.1:8080').replace(/\/+$/, '');
}

function usersSeedPath(): string {
  return process.env.USERS_SEED_FILE ?? resolve(__dirname, '..', '..', '..', 'users.local');
}

function readUsersFile(): UsersSeedRow[] {
  const file = usersSeedPath();
  let raw: string;
  try {
    raw = readFileSync(file, 'utf8');
  } catch {
    throw new Error(
      `users.local is required to run the demo and was not readable at ${file}. ` +
        'Create it from users.local.example or set USERS_SEED_FILE.',
    );
  }
  let parsed: UsersSeedFile;
  try {
    parsed = JSON.parse(raw) as UsersSeedFile;
  } catch {
    throw new Error(`users.local at ${file} is not valid JSON.`);
  }
  return parsed.users ?? [];
}

export function adminCredentials(): Credentials {
  const username = process.env.DEMO_ADMIN_USERNAME;
  const password = process.env.DEMO_ADMIN_PASSWORD;
  if (username && password) {
    return { username, password };
  }
  const row = readUsersFile().find((item) => (item.roles ?? []).includes('admin'));
  if (!row?.username || !row.password) {
    throw new Error('users.local has no admin account with a non-empty password.');
  }
  return {
    username: row.username,
    password: row.password,
    displayName: row.display_name,
  };
}

export function specialistCredentials(regionCode: string): Credentials | null {
  const row = readUsersFile().find(
    (item) =>
      (item.roles ?? []).includes('specialist') &&
      item.region_code === regionCode &&
      Boolean(item.username) &&
      Boolean(item.password),
  );
  if (!row?.username || !row.password) return null;
  return {
    username: row.username,
    password: row.password,
    displayName: row.display_name,
  };
}

export class DemoApi {
  private constructor(
    private readonly context: APIRequestContext,
    private readonly token: string,
  ) {}

  static async open(credentials: Credentials = adminCredentials()): Promise<DemoApi> {
    const baseURL = `${demoBaseUrl()}/api/v1/`;
    const context = await request.newContext({ baseURL });
    const response = await context.post('auth/login', {
      data: { username: credentials.username, password: credentials.password },
    });
    expect(response.status(), 'demo API login').toBe(200);
    const body = (await response.json()) as { access_token?: string };
    expect(typeof body.access_token).toBe('string');
    return new DemoApi(context, body.access_token as string);
  }

  async get<T>(pathname: string): Promise<T> {
    const response = await this.context.get(pathname.replace(/^\/+/, ''), {
      headers: { authorization: `Bearer ${this.token}` },
    });
    expect(response.status(), `GET ${pathname}`).toBe(200);
    return (await response.json()) as T;
  }

  async regions(mode: 'LIVE' | 'REPLAY' = 'LIVE'): Promise<RegionRecord[]> {
    return this.get<RegionRecord[]>(`/regions?mode=${mode}`);
  }

  async close(): Promise<void> {
    await this.context.dispose();
  }
}

export async function loginViaUi(page: Page, credentials: Credentials): Promise<void> {
  await page.goto('/login');
  await expect(page.locator('#login-username')).toBeVisible();
  await page.locator('#login-username').click();
  await page.locator('#login-username').pressSequentially(credentials.username, { delay: 28 });
  await page.locator('#login-password').fill(credentials.password);
  await page.waitForTimeout(350);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page).not.toHaveURL(/\/login$/);
}

export async function signOutViaUi(page: Page): Promise<void> {
  const userButton = page.locator('button[aria-controls="user-menu"]');
  await expect(userButton).toBeVisible();
  await userButton.click();
  const signOutItem = page.getByRole('menuitem', { name: /Sign out/i });
  await expect(signOutItem).toBeVisible();
  await page.waitForTimeout(350);
  await signOutItem.click();
  await expect(page).toHaveURL(/\/login$/);
}
