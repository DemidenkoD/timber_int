import { expect, request, test } from '@playwright/test';
import {
  API_BASE,
  StackApi,
  apiPath,
  adminCredentials,
  assertNoSecrets,
  loginViaUi,
} from './support/stack';

/**
 * AC-01 / AC-09 / AC-20 — authentication, session boundary and zero-AI shell.
 *
 * Real stack: the seeded operator logs in through the UI, every request goes
 * to the FastAPI process. Nothing about auth is mocked here.
 */
test.describe('authentication and session boundary', () => {
  test('anonymous deep link is refused and leaks no regional data', async ({ page }) => {
    await page.goto('/r/SAM-AMZ/cases');

    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
    await expect(page.getByRole('tablist', { name: 'Destinations' })).toHaveCount(0);
    await expect(page.getByText('Case work queue')).toHaveCount(0);
    // The signed-out page carries static marketing copy that names the five
    // fictional coverage regions; that is not operational data. Prove the
    // region name appears only inside the labelled coverage list and that no
    // region code, case row or session data leaks.
    const covered = page.getByRole('list', { name: 'Covered regions' });
    await expect(covered).toBeVisible();
    await expect(covered.getByRole('listitem')).toHaveCount(5);
    await expect(covered.getByText('Amazon', { exact: true })).toBeVisible();
    await expect(page.getByText('Amazon', { exact: true })).toHaveCount(1);
    await expect(page.getByText('SAM-AMZ')).toHaveCount(0);
    // The shell is explicit that Phase 1 is AI-free.
    await expect(page.getByText('AI OFF').first()).toBeVisible();
    await expect(page.getByText('AI ON')).toHaveCount(0);
  });

  test('a wrong password returns the generic message and creates no session', async ({
    page,
  }) => {
    const { username } = adminCredentials();
    await page.goto('/login');
    await page.locator('#login-username').fill(username);
    await page.locator('#login-password').fill('definitely-not-the-password');
    await page.getByRole('button', { name: 'Sign in', exact: true }).click();

    await expect(page.getByRole('alert')).toContainText('Username or password is incorrect.');
    await expect(page).toHaveURL(/\/login$/);
    // The shell never reveals whether the account exists: no second message.
    await expect(page.getByRole('alert')).toHaveCount(1);

    await page.goto('/r/SAM-AMZ/workspace');
    await expect(page).toHaveURL(/\/login$/);
  });

  test('the seeded operator signs in, sees their roles and region scope, and signs out', async ({
    page,
  }) => {
    const aiRequests: string[] = [];
    page.on('request', (call) => {
      if (/gemini|generativelanguage|googleapis|openai|anthropic/i.test(call.url())) {
        aiRequests.push(call.url());
      }
    });

    await loginViaUi(page);

    await expect(page).toHaveURL(/\/r\/[A-Z-]+\/workspace$/);
    // The region landing is the Workspace (D-74).
    await expect(
      page.getByRole('heading', { level: 1, name: 'Workspace' }),
    ).toBeVisible();
    await expect(page.getByText('AI OFF').first()).toBeVisible();
    await expect(page.getByText('AI ON')).toHaveCount(0);

    // Roles and scope come from the server, not a client-side selector.
    const userMenu = page.getByRole('button', { name: /User menu for/ });
    await expect(userMenu).toContainText('Admin · Manager');
    await userMenu.click();
    await expect(page.getByRole('menu', { name: 'User menu' })).toContainText('@admin');
    await expect(page.getByRole('menu', { name: 'User menu' })).toContainText('5 regions');

    const tablist = page.getByRole('tablist', { name: 'Destinations' });
    await expect(tablist.getByRole('tab')).toHaveCount(6);
    await expect(tablist.getByRole('tab').first()).toHaveAccessibleName(/Global/);
    await expect(tablist.getByRole('tab', { name: /Amazon/ })).toHaveAttribute(
      'aria-selected',
      'true',
    );

    // Access token stays in memory (NFR-03).
    const storage = await page.evaluate(() => Object.keys(window.localStorage));
    expect(storage.join(',')).not.toMatch(/token|jwt|access/i);

    // Sign out and prove the session is gone.
    await page.getByRole('menuitem', { name: /Sign out/ }).click();
    await expect(page).toHaveURL(/\/login$/);
    await page.goto('/r/SEA-ISL/alerts');
    await expect(page).toHaveURL(/\/login$/);

    expect(aiRequests, 'no AI provider request from the browser').toEqual([]);
  });

  test('unauthenticated API calls are refused and responses carry no secrets', async () => {
    const anonymous = await request.newContext({ baseURL: API_BASE });
    expect((await anonymous.get(apiPath('/regions'))).status()).toBe(401);
    expect((await anonymous.get(apiPath('/regions?mode=REPLAY'))).status()).toBe(401);
    expect((await anonymous.post(apiPath('/replay/reset'))).status()).toBe(401);

    const api = await StackApi.open();
    try {
      const me = await api.me();
      expect(me.username).toBe(adminCredentials().username);
      expect(me.roles).toEqual(expect.arrayContaining(['admin', 'manager']));
      expect(me.region_codes).toHaveLength(5);
      assertNoSecrets(me, 'GET /auth/me');

      const loginResponse = await anonymous.post(apiPath('/auth/login'), {
        data: adminCredentials(),
      });
      expect(loginResponse.status()).toBe(200);
      const loginBody = await loginResponse.json();
      assertNoSecrets(loginBody, 'POST /auth/login');
      // The password value itself must never be echoed.
      expect(JSON.stringify(loginBody)).not.toContain(adminCredentials().password);

      const regions = await anonymous
        .get(apiPath('/regions'), {
          headers: { authorization: `Bearer ${api.token}` },
        })
        .then((response) => response.json());
      assertNoSecrets(regions, 'GET /regions');
    } finally {
      await api.close();
      await anonymous.dispose();
    }
  });
});
