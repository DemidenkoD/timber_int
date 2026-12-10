import { expect, test, type Page } from '@playwright/test';
import { StackApi, loginViaUi } from './support/stack';

/**
 * AC-06 / AC-07 / AC-09 / AC-20 — region-scoped case queue, detail and the
 * server's refusal paths.
 *
 * The default suite is read-only: no transition, evidence or compliance write
 * is applied to seeded LIVE demo data. Refusals are exercised with requests the
 * server must reject (stale version, illegal transition) and the case is
 * re-read afterwards to prove nothing changed. The deliberate success path is
 * in the `E2E_MUTATE=1` spec at the bottom and is skipped by default.
 */
interface QueuePayload {
  count: number;
  items: Array<{
    id: string;
    case_key: string;
    reference: string;
    status: string;
    version: number;
  }>;
}

type DetailPayload = QueuePayload['items'][number] & {
  region_id: string;
  mode: string;
  owner_id: string | null;
  priority_score: number;
  compliance_reviews: unknown[];
  compliance_checklist: { version: string; core: unknown[]; advisory: unknown[] };
};

async function queue(
  api: StackApi,
  regionId: string,
  query = '',
): Promise<QueuePayload> {
  const separator = query ? `&${query}` : '';
  // The page's default outcome switch is `ongoing` and it always sends the
  // group, so compare like-for-like. Without it the API also returns terminal
  // cases the default table never shows.
  const { status, body } = await api.get<QueuePayload>(
    `/regions/${regionId}/cases?mode=LIVE&sort=priority_desc&outcome_group=ongoing${separator}`,
  );
  expect(status, `case queue ${query || '(no filters)'}`).toBe(200);
  return body;
}

async function openQueue(page: Page, code: string): Promise<void> {
  await page.goto(`/r/${code}/cases`);
  await expect(page.getByRole('heading', { name: 'Case work queue', level: 1 })).toBeVisible();
}

test.describe('case queue and detail', () => {
  let api: StackApi;

  test.beforeAll(async () => {
    api = await StackApi.open();
  });

  test.afterAll(async () => {
    await api.close();
  });

  test('the queue count and filters come from the server', async ({ page }) => {
    const region = await api.region('CHN-YUN');
    const everything = await queue(api, region.id);
    expect(everything.count).toBeGreaterThan(0);

    await loginViaUi(page);
    await openQueue(page, 'CHN-YUN');

    await expect(page.getByTestId('case-queue-count')).toContainText(
      `${everything.count} case`,
    );
    await expect(page.getByRole('region', { name: 'Case queue table' })).toBeVisible();
    await expect(page.locator('table tbody tr')).toHaveCount(everything.items.length);

    // Status filter: applied by the API, reflected in the row count.
    const form = page.getByRole('form', { name: 'Case queue filters' });
    await form.getByLabel('Status').selectOption('DETECTED');
    await form.getByRole('button', { name: 'Apply filters' }).click();
    const detected = await queue(api, region.id, 'status=DETECTED');
    await expect(page.getByTestId('case-queue-count')).toContainText(
      `${detected.count} case`,
    );
    await expect(page.locator('table tbody tr')).toHaveCount(detected.items.length);
    await expect(page.getByText('Status: DETECTED', { exact: true })).toBeVisible();

    // Priority filter narrows to a strict subset; the count must match the API.
    const narrowed = await queue(api, region.id, 'status=DETECTED&priority_min=55');
    expect(narrowed.count).toBeLessThan(detected.count);
    await form.getByLabel('Priority min').fill('55');
    await form.getByRole('button', { name: 'Apply filters' }).click();
    await expect(page.getByTestId('case-queue-count')).toContainText(
      `${narrowed.count} case`,
    );
    await expect(page.locator('table tbody tr')).toHaveCount(narrowed.items.length);
    await expect(page.getByText('Priority: ≥ 55', { exact: true })).toBeVisible();

    // "Only my cases" sends the caller's id; this operator owns none.
    await form.getByRole('button', { name: 'Only my cases' }).click();
    await expect(page.getByText(/No cases match the applied filters/)).toBeVisible();
    await expect(
      page.getByText(/This does not mean no cases exist in the region/),
    ).toBeVisible();

    // Reset returns the whole region queue.
    await form.getByRole('button', { name: 'Reset' }).click();
    await expect(page.getByTestId('case-queue-count')).toContainText(
      `${everything.count} case`,
    );
    await expect(page.locator('table tbody tr')).toHaveCount(everything.items.length);
  });

  test('a filter that excludes every case is explicit, not a compliance all-clear', async ({
    page,
  }) => {
    const me = await api.me();

    // Every seeded region now has cases. Pick one row-set where the operator
    // owns nothing, so the zero rows come from a real server filter rather than
    // from an empty region (and without mutating anything).
    const matches: Array<{ code: string; regionId: string; count: number }> = [];
    for (const code of ['SAM-AMZ', 'LAT-GULF', 'IND-WGH', 'CHN-YUN', 'SEA-ISL']) {
      const candidate = await api.region(code);
      const all = await queue(api, candidate.id);
      const mine = await queue(api, candidate.id, `owner_id=${me.id}`);
      if (all.count > 0 && mine.count === 0) {
        matches.push({ code, regionId: candidate.id, count: all.count });
      }
    }
    expect(matches.length, 'a region with cases and none owned by the operator').toBeGreaterThan(0);
    const target = matches[0]!;
    const queuePath = `/regions/${target.regionId}/cases`;

    const requested: string[] = [];
    page.on('request', (call) => {
      const url = new URL(call.url());
      if (url.pathname.endsWith(queuePath)) requested.push(url.search);
    });

    await loginViaUi(page);
    await openQueue(page, target.code);
    await expect(page.getByTestId('case-queue-count')).toContainText(`${target.count} case`);

    // "Only my cases" sends the caller id; this operator owns none of the
    // automatic cases, so the API returns zero rows for an applied filter.
    await page
      .getByRole('form', { name: 'Case queue filters' })
      .getByRole('button', { name: 'Only my cases' })
      .click();

    await expect
      .poll(() => requested.some((search) => search.includes(`owner_id=${me.id}`)))
      .toBe(true);

    await expect(page.getByTestId('case-queue-count')).toContainText('0 cases');
    await expect(page.getByText('No cases match the applied filters')).toBeVisible();
    await expect(
      page.getByText(/This does not mean no cases exist in the region/),
    ).toBeVisible();
    await expect(page.getByText(`Owner: ${me.id}`, { exact: true })).toBeVisible();
  });

  test('case detail renders stored fields and the server refuses stale or illegal writes', async ({
    page,
  }) => {
    const region = await api.region('SEA-ISL');
    const items = await queue(api, region.id);
    expect(items.items.length).toBeGreaterThan(0);
    const target = items.items.find((item) => item.status === 'DETECTED') ?? items.items[0]!;

    await loginViaUi(page);
    await page.goto(`/r/SEA-ISL/cases/${target.id}`);
    await expect(page.getByRole('heading', { name: target.reference, level: 1 })).toBeVisible();

    // Header values are the API's, including the concurrency token.
    const summary = page.locator('#case-summary');
    await expect(summary.getByText(`version ${target.version}`, { exact: true })).toBeVisible();
    await expect(summary.getByText('Namespace', { exact: true })).toBeVisible();
    await expect(summary.getByText('LIVE', { exact: true }).first()).toBeVisible();
    await expect(summary.getByText(target.reference, { exact: true })).toBeVisible();

    // Transition control offers only matrix rows for DETECTED.
    const transition = page.getByRole('form', { name: 'Case transition' });
    if (target.status === 'DETECTED') {
      const options = transition.locator('select').first();
      await expect(options.locator('option')).toHaveCount(2);
      await expect(options.locator('option', { hasText: 'UNDER_REVIEW' })).toHaveCount(1);
      await expect(options.locator('option', { hasText: 'DISMISSED' })).toHaveCount(1);
      await expect(options.locator('option', { hasText: 'APPROVED' })).toHaveCount(0);
    }

    // Approval is blocked while the compliance gate is not passed.
    const compliance = page.locator('#case-compliance');
    await expect(compliance.getByText('No compliance review submitted')).toBeVisible();
    await expect(
      compliance.getByText(/Compliance state is UNKNOWN, not passed; the server blocks approval until a PASSED review exists\./),
    ).toBeVisible();

    // Direct API writes that must be refused, with the verbatim codes.
    const stale = await api.post<{ code: string }>(`/cases/${target.id}/transition`, {
      to: 'UNDER_REVIEW',
      version: target.version + 7,
    });
    expect(stale.status).toBe(409);
    expect(stale.body.code).toBe('STALE_VERSION');

    const illegal = await api.post<{ code: string }>(`/cases/${target.id}/transition`, {
      to: 'APPROVED',
      version: target.version,
      reason: 'E2E: approval without a compliance review must be refused',
    });
    expect(illegal.status).toBe(409);
    expect(illegal.body.code).toBe('ILLEGAL_TRANSITION');

    // Nothing changed: same status, same version, same owner.
    const after = await api.get<DetailPayload>(`/cases/${target.id}?mode=LIVE`);
    expect(after.body.status).toBe(target.status);
    expect(after.body.version).toBe(target.version);
  });

  /**
   * Deliberately mutating path (DETECTED -> UNDER_REVIEW through the UI).
   * Disabled by default because browser runs must not mutate seeded LIVE demo
   * data; run with E2E_MUTATE=1 and record the case id/version change.
   */
  test('a manager can assign and move a DETECTED case to UNDER_REVIEW through the UI', async ({
    page,
  }) => {
    test.skip(
      process.env.E2E_MUTATE !== '1',
      'Mutating workflow path: set E2E_MUTATE=1 to run (changes one LIVE demo case).',
    );
    const me = await api.me();
    const region = await api.region('SEA-ISL');
    const items = await queue(api, region.id, 'status=DETECTED');
    test.skip(items.items.length === 0, 'No DETECTED case left in SEA-ISL.');
    const target = items.items[0]!;

    await loginViaUi(page);
    await page.goto(`/r/SEA-ISL/cases/${target.id}`);

    const transition = page.getByRole('form', { name: 'Case transition' });
    await transition.locator('select').first().selectOption('UNDER_REVIEW');
    await transition.locator('#transition-owner').fill(me.id);
    const submit = transition.getByRole('button', { name: 'Apply transition' });
    await expect(submit).toBeEnabled();
    await submit.click();

    await expect(
      transition.getByText(`The server accepted DETECTED → UNDER_REVIEW at version ${target.version + 1}`),
    ).toBeVisible();
    await expect(
      page.locator('#case-summary').getByText(`version ${target.version + 1}`, { exact: true }),
    ).toBeVisible();
  });
});
