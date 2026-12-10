import { readFileSync } from 'node:fs';
import path from 'node:path';
import { expect, test, type Page } from '@playwright/test';

/**
 * AC-07 / AC-20 / AC-32 — role-visible UI gating for SPECIALIST vs MANAGER,
 * and the ADMIN/MANAGER-only change-log footer.
 *
 * This is the one spec that does **not** run against the live API, and it says
 * so: it serves the contract-shaped fixture `fixtures/role-shell.json` through a
 * documented catch-all route. It exists because the role split is easier to
 * exercise against a fixed contract shape than against seeded rows: `admin`
 * carries `admin` + `manager`, while a `specialist` row from `users.local`
 * (D-106) is region-scoped. Server-side
 * enforcement for these roles is covered by `tests/backend/workflow` and the
 * real-stack 401/409 checks in `cases.spec.ts`; this spec proves the client does
 * not present a manager-only decision as available to a specialist, and that a
 * specialist is offered neither the change-log trigger nor a `/changes` read.
 *
 * The fixture case is `IN_PROGRESS` with a PENDING review: the only
 * SPECIALIST-visible edge is `FAILED`, and `IN_TRANSPORT` is the MANAGER edge
 * that carries the D-98 confirmation pair.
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
const regionId = String(region.id);

interface Harness {
  changes: URL[];
  caseQueueReads: URL[];
}

const EMPTY_QUEUE = (mode: 'LIVE' | 'REPLAY' = 'LIVE') => ({
  generated_at: '2026-12-10T10:00:00Z',
  mode,
  region: { id: regionId, code: regionCode, name: region.name },
  count: 0,
  items: [],
});

const EMPTY_STOCKPILES = (mode: 'LIVE' | 'REPLAY' = 'LIVE') => ({
  generated_at: '2026-12-10T10:00:00Z',
  mode,
  count: 0,
  totals: {
    species_count: 0,
    species_with_gap: 0,
    desired_m3: 0,
    in_stock_m3: 0,
    on_the_road_m3: 0,
    potential_m3: 0,
    to_acquire_m3: 0,
    unattributed_closed_cases: 0,
    unattributed_acquired_m3: 0,
  },
  items: [],
});

const EMPTY_REGION_STOCKPILES = (mode: 'LIVE' | 'REPLAY' = 'LIVE') => ({
  generated_at: '2026-12-10T10:00:00Z',
  mode,
  region: { id: regionId, code: regionCode, name: region.name },
  count: 0,
  items: [],
});

const EMPTY_CHANGES = () => ({
  generated_at: '2026-12-10T10:00:00Z',
  mode: 'LIVE',
  count: 0,
  next_offset: null,
  items: [],
});

async function mockStack(
  page: Page,
  role: 'specialist' | 'manager',
): Promise<Harness> {
  const user = fixture.users[role]!;
  const harness: Harness = { changes: [], caseQueueReads: [] };
  const json = (body: unknown, status = 200) => ({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  });

  await page.route('**/api/v1/**', async (route) => {
    const url = new URL(route.request().url());
    const pathname = url.pathname.replace(/^\/api\/v1/, '');
    const method = route.request().method();
    const mode = url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';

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
    if (pathname === `/regions/${regionId}/cases` && method === 'GET') {
      harness.caseQueueReads.push(url);
      return route.fulfill(json(EMPTY_QUEUE(mode)));
    }
    if (pathname === `/regions/${regionId}/stockpiles` && method === 'GET') {
      return route.fulfill(json(EMPTY_REGION_STOCKPILES(mode)));
    }
    if (pathname === '/stockpiles' && method === 'GET') {
      return route.fulfill(json(EMPTY_STOCKPILES(mode)));
    }
    if (pathname === '/changes' && method === 'GET') {
      harness.changes.push(url);
      return route.fulfill(json(EMPTY_CHANGES()));
    }
    return route.fulfill(
      json(
        { code: 'E2E_FIXTURE_NOT_MOCKED', message: `No fixture for ${method} ${pathname}` },
        404,
      ),
    );
  });

  return harness;
}

/** Select IN_TRANSPORT and fill the two D-98 confirmation inputs. */
async function chooseTransportEdge(page: Page): Promise<void> {
  const transition = page.getByRole('form', { name: 'Case transition' });
  await transition.locator('select').first().selectOption('IN_TRANSPORT');
  await transition.locator('#transition-reason').fill('E2E fixture: transport reason');
  await transition.getByLabel('Confirmation reference (required)').fill('E2E-PO-FIXTURE');
  await transition.getByLabel('Confirmed on (required)').fill('2026-12-10');
}

test.describe('role-visible shell (documented fixture, not live API)', () => {
  test('a specialist sees one permitted region and no manager-only decision', async ({
    page,
  }) => {
    // A field missing from this documented fixture surfaces as a render crash;
    // fail on the real exception instead of a later empty locator.
    page.on('pageerror', (error) => {
      throw error;
    });
    const harness = await mockStack(page, 'specialist');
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
    await expect(
      page.getByRole('heading', { name: String(caseDetail.reference), level: 1 }),
    ).toBeVisible();

    // The case is IN_PROGRESS with a PENDING review; the transport edge is
    // presented as a manager decision, not as an available action.
    const compliance = page.locator('#case-compliance');
    // Target the decision badge itself: the checklist `?` popover repeats PENDING
    // when opened, so match the badge's exact text rather than a substring.
    await expect(
      compliance.getByText('PENDING · will not approve', { exact: true }).first(),
    ).toBeVisible();
    await expect(
      compliance.getByText(/PENDING will not pass the core gate\./),
    ).toBeVisible();
    await expect(compliance.getByText('ORIGIN_TRACEABILITY', { exact: true }).first()).toBeVisible();

    // The matrix offers only IN_TRANSPORT (MANAGER) and FAILED.
    const transition = page.getByRole('form', { name: 'Case transition' });
    const options = await transition
      .locator('select')
      .first()
      .locator('option')
      .evaluateAll((nodes) => nodes.map((node) => (node as HTMLOptionElement).value));
    expect(options).toEqual(['IN_TRANSPORT', 'FAILED']);

    await chooseTransportEdge(page);
    await expect(
      transition.getByText(/Only a MANAGER may perform this transition\./),
    ).toBeVisible();
    const submit = transition.getByRole('button', { name: 'Apply transition' });
    await expect(submit).toBeDisabled();

    // The change-log footer is ADMIN/MANAGER only in the UI, and a specialist
    // never issues a `/changes` read: hiding the button is convenience, the
    // server is the authorization (the 403 path is in the panel's tests).
    await page.goto(`/r/${regionCode}/cases`);
    await expect(
      page.getByRole('heading', { name: 'Case work queue', level: 1 }),
    ).toBeVisible();
    await expect(page.getByTestId('section-change-log-case')).toHaveCount(0);

    await page.goto('/global/stockpile');
    await expect(
      page.getByRole('heading', { name: 'Global stockpile', level: 1 }),
    ).toBeVisible();
    await expect(page.getByTestId('section-change-log-stockpile')).toHaveCount(0);

    expect(harness.caseQueueReads.length, 'the region queue was read').toBeGreaterThan(0);
    expect(harness.changes, 'a specialist must never request the change log').toEqual([]);
  });

  test('a manager sees the same case with the decision enabled and the change log', async ({
    page,
  }) => {
    page.on('pageerror', (error) => {
      throw error;
    });
    const harness = await mockStack(page, 'manager');
    await page.goto(`/r/${regionCode}/cases/${caseId}`);

    await expect(page.getByRole('button', { name: /User menu for/ })).toContainText(
      'Manager',
    );

    // No role refusal for a manager; the reason and the D-98 confirmation pair
    // are still mandatory, so the control only enables once they are supplied.
    const transition = page.getByRole('form', { name: 'Case transition' });
    await transition.locator('select').first().selectOption('IN_TRANSPORT');
    await expect(
      transition.getByText(/Only a MANAGER may perform this transition\./),
    ).toHaveCount(0);
    const submit = transition.getByRole('button', { name: 'Apply transition' });
    await expect(submit).toBeDisabled();
    await expect(transition.getByText('Sending version 4')).toBeVisible();
    await chooseTransportEdge(page);
    await expect(submit).toBeEnabled();

    // The Cases footer has a real trigger and the panel reads the global log.
    await page.goto(`/r/${regionCode}/cases`);
    const casesFooter = page.getByTestId('section-change-log-case');
    await expect(casesFooter).toBeVisible();
    await expect(
      casesFooter.getByRole('heading', { name: 'Case change log' }),
    ).toBeVisible();
    await casesFooter.getByRole('button', { name: 'Change log', exact: true }).click();
    const panel = page.getByTestId('change-log-panel');
    await expect(panel).toBeVisible();
    await expect(
      panel.getByText('Read-only audit stream · ADMIN / MANAGER · global scope'),
    ).toBeVisible();
    await expect(
      panel.getByText('Section filter: case entities', { exact: true }),
    ).toBeVisible();
    // An empty page is not an all-clear.
    await expect(panel.getByText('No changes recorded')).toBeVisible();
    await panel.getByRole('button', { name: 'Close change log' }).click();
    await expect(panel).toHaveCount(0);

    // The Stockpile footer is the second section trigger, and it is global too.
    await page.goto('/global/stockpile');
    const stockpileFooter = page.getByTestId('section-change-log-stockpile');
    await expect(stockpileFooter).toBeVisible();
    await stockpileFooter.getByRole('button', { name: 'Change log', exact: true }).click();
    const stockPanel = page.getByTestId('change-log-panel');
    await expect(
      stockPanel.getByText('Section filter: stockpile entities', { exact: true }),
    ).toBeVisible();

    await expect.poll(() => harness.changes.length).toBeGreaterThanOrEqual(2);
    for (const change of harness.changes) {
      expect(change.searchParams.get('mode')).toBe('LIVE');
      expect(change.search).not.toContain('region');
    }
    expect(
      harness.changes.map((change) => change.searchParams.get('entity_type')),
    ).toEqual(expect.arrayContaining(['case', 'stockpile']));
  });
});
