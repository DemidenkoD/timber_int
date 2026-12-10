import { readFileSync } from 'node:fs';
import path from 'node:path';
import { expect, test, type Page } from '@playwright/test';

/**
 * AC-07 / AC-20 — role-visible UI gating for SPECIALIST vs MANAGER.
 *
 * This is the one spec that does **not** run against the live API, and it says
 * so: it serves the contract-shaped fixture `fixtures/role-shell.json` through a
 * documented catch-all route. It exists because the local `.env` seeds only the
 * D-24 operator (`admin,manager`) — the D-47 regional demo accounts need
 * `DEMO_PASSWORD_*`, which are unset in this environment. Server-side
 * enforcement for these roles is covered by `tests/backend/workflow` and the
 * real-stack 401/409 checks in `cases.spec.ts`; this spec proves the client
 * does not present a manager-only action as available to a specialist.
 */
interface Fixture {
  case: Record<string, unknown>;
  region: Record<string, unknown>;
  users: Record<string, Record<string, unknown>>;
}

const fixture = JSON.parse(
  readFileSync(path.join(__dirname, 'fixtures/role-shell.json'), 'utf8'),
) as Fixture;
const caseDetail = fixture.case;
const caseId = String(caseDetail.id);
const region = fixture.region;
const regionCode = String(region.code);

async function mockStack(page: Page, role: 'specialist' | 'manager'): Promise<void> {
  const user = fixture.users[role]!;
  const json = (body: unknown, status = 200) => ({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  });

  await page.route('**/api/v1/**', async (route) => {
    const url = new URL(route.request().url());
    const pathname = url.pathname.replace(/^\/api\/v1/, '');
    const method = route.request().method();

    if (pathname === '/auth/refresh' && method === 'POST') {
      return route.fulfill(
        json({ access_token: 'fixture-token', token_type: 'bearer', expires_in: 900, user }),
      );
    }
    if (pathname === '/auth/me') return route.fulfill(json(user));
    if (pathname === '/regions') return route.fulfill(json([region]));
    if (pathname === `/cases/${caseId}`) return route.fulfill(json(caseDetail));
    if (pathname === '/notifications') {
      return route.fulfill(
        json({ count: 0, total: 0, page: 1, page_size: 1, unread_total: 0, items: [] }),
      );
    }
    return route.fulfill(
      json(
        { code: 'E2E_FIXTURE_NOT_MOCKED', message: `No fixture for ${method} ${pathname}` },
        404,
      ),
    );
  });
}

test.describe('role-visible shell (documented fixture, not live API)', () => {
  test('a specialist sees one permitted region and no manager-only decision', async ({
    page,
  }) => {
    // A v0.2 field missing from this documented fixture surfaces as a render
    // crash; fail on the real exception instead of a later empty locator.
    page.on('pageerror', (error) => {
      throw error;
    });
    await mockStack(page, 'specialist');
    await page.goto(`/r/CHN-YUN/cases/${caseId}`);

    // A non-permitted region is not rendered: RegionLayout sends the request to
    // the first permitted region and no CHN-YUN case data is requested.
    await expect(page).toHaveURL(new RegExp(`/r/${regionCode}/workspace$`));
    await expect(page.getByRole('heading', { name: 'Case detail' })).toHaveCount(0);
    const tabs = page.getByRole('tablist', { name: 'Destinations' });
    // Global plus the one permitted region.
    await expect(tabs.getByRole('tab')).toHaveCount(2);
    await expect(tabs.getByRole('tab', { name: /Global/ })).toHaveAttribute(
      'aria-selected',
      'false',
    );
    await expect(
      tabs.getByRole('tab', { name: /China|Amazon|India|Gulf|SE Asia/ }),
    ).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByRole('button', { name: /User menu for/ })).toContainText(
      'Specialist',
    );

    await page.goto(`/r/${regionCode}/cases/${caseId}`);

    // The case is in COMPLIANCE_REVIEW with a PENDING review; approval is
    // presented as a manager decision, not as an available action.
    const compliance = page.locator('#case-compliance');
    // Target the decision badge itself: the checklist `?` popover repeats PENDING
    // when opened, so match the badge's exact text rather than a substring.
    await expect(
      compliance.getByText('PENDING · will not approve', { exact: true }).first(),
    ).toBeVisible();
    await expect(
      compliance.getByText(/PENDING will not approve the case\./),
    ).toBeVisible();
    await expect(compliance.getByText('ORIGIN_TRACEABILITY', { exact: true }).first()).toBeVisible();

    const transition = page.getByRole('form', { name: 'Case transition' });
    await transition.locator('select').first().selectOption('APPROVED');
    await expect(
      transition.getByText(/Only a MANAGER may perform this transition\./),
    ).toBeVisible();
    // Fill the reason as well: the button is also disabled for a manager until
    // a reason is entered, so this isolates the role gate from input validation.
    await transition.locator('#transition-reason').fill('E2E fixture: specialist reason');
    await expect(transition.getByRole('button', { name: 'Apply transition' })).toBeDisabled();
  });

  test('a manager sees the same case with the decision enabled', async ({ page }) => {
    page.on('pageerror', (error) => {
      throw error;
    });
    await mockStack(page, 'manager');
    await page.goto(`/r/${regionCode}/cases/${caseId}`);

    await expect(page.getByRole('button', { name: /User menu for/ })).toContainText(
      'Manager',
    );

    const transition = page.getByRole('form', { name: 'Case transition' });
    await transition.locator('select').first().selectOption('APPROVED');
    // No role refusal for a manager; the reason is still mandatory.
    await expect(
      transition.getByText(/Only a MANAGER may perform this transition\./),
    ).toHaveCount(0);
    const submit = transition.getByRole('button', { name: 'Apply transition' });
    await expect(submit).toBeDisabled();
    await transition.locator('#transition-reason').fill('E2E fixture: manager decision');
    await expect(submit).toBeEnabled();
    await expect(transition.getByText('Sending version 4')).toBeVisible();
  });
});
