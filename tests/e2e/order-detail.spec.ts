import { expect, test, type Page } from '@playwright/test';
import { loginViaUi } from './support/stack';

/**
 * AC-30 — read-only order-row detail popup on both order surfaces.
 *
 * The spec only reads. It opens the popup from the GLOBAL table and from the
 * region ledger, checks the honest scope labels and the read-only statement,
 * closes with Escape and asserts that no data mutation left the browser while
 * the popup was open.
 */
const REGION_CODE = 'SAM-AMZ';

interface MutationWatch {
  /** Start recording non-GET API requests, before the row control is clicked. */
  start(): void;
  /** Stop recording and return the writes seen while the popup was open. */
  stop(): string[];
}

/**
 * Record non-GET `/api/v1` requests only between `start()` and `stop()`.
 *
 * `POST /api/v1/auth/refresh` is excluded deliberately: it is the app's session
 * refresh, fired by navigation/session maintenance, not a data mutation. It is
 * the only exclusion — any order, demand, case or overview write while the
 * popup is open (including the click that opens it) still fails the assertion.
 */
function watchDialogMutations(page: Page): MutationWatch {
  let recording = false;
  const writes: string[] = [];

  page.on('request', (request) => {
    if (!recording) return;
    const method = request.method().toUpperCase();
    if (method === 'GET' || method === 'HEAD' || method === 'OPTIONS') return;
    if (!request.url().includes('/api/v1/')) return;
    const url = new URL(request.url());
    if (url.pathname === '/api/v1/auth/refresh') return;
    writes.push(`${method} ${request.url()}`);
  });

  return {
    start: () => {
      recording = true;
    },
    stop: () => {
      recording = false;
      return [...writes];
    },
  };
}

test.describe('order row detail popup (AC-30)', () => {
  test('a GLOBAL row opens a read-only popup labelled as the permitted-region union', async ({
    page,
  }) => {
    await loginViaUi(page);
    const watch = watchDialogMutations(page);

    // The seeded GLOBAL row is a 2026 YEAR row; the page defaults to MONTH.
    await page.goto('/global/orders?period=YEAR&period_start=2026-01-01');
    const globalTable = page
      .getByRole('table', { name: 'GLOBAL order ledger' })
      .first();
    await expect(globalTable).toBeVisible();

    watch.start();
    await globalTable
      .getByRole('button', { name: /View details for/ })
      .first()
      .click();

    const dialog = page.getByRole('dialog', { name: /Order row/ });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByTestId('order-detail-scope')).toContainText(
      'GLOBAL · no region',
    );
    await expect(
      dialog.getByRole('heading', {
        name: /across the caller’s permitted regions/i,
      }),
    ).toBeVisible();
    await expect(
      dialog.getByText(/not a server-attributed list of the exact lines/i),
    ).toBeVisible();
    await expect(dialog.getByTestId('order-detail-readonly')).toContainText(
      'GET requests only',
    );
    await expect(
      dialog.getByRole('button', { name: /edit|save|create|delete/i }),
    ).toHaveCount(0);

    // Strict while the popup is open: no order/demand/case/overview write (or
    // any other non-GET except the excluded session refresh) may be issued.
    const mutations = watch.stop();
    expect(mutations, 'the popup must not mutate').toEqual([]);

    await page.keyboard.press('Escape');
    await expect(dialog).toHaveCount(0);
  });

  test('a REGIONAL row labels its own region and never uses the GLOBAL union label', async ({
    page,
  }) => {
    await loginViaUi(page);
    const watch = watchDialogMutations(page);

    await page.goto(`/r/${REGION_CODE}/demands`);
    await expect(
      page.getByRole('heading', { name: 'Regional order ledger', level: 1 }),
    ).toBeVisible();

    const regionTable = page
      .getByRole('table', {
        name: /Regional order ledger for .* in the LIVE namespace/,
      })
      .first();
    await expect(regionTable).toBeVisible();

    watch.start();
    await regionTable
      .getByRole('button', { name: /View details for/ })
      .first()
      .click();

    const dialog = page.getByRole('dialog', { name: /Order row/ });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByTestId('order-detail-scope')).toContainText(
      `REGIONAL · ${REGION_CODE}`,
    );
    await expect(
      dialog.getByRole('heading', { name: `Cases for this species in ${REGION_CODE}` }),
    ).toBeVisible();
    await expect(
      dialog.getByText(/union of the caller’s permitted regions/i),
    ).toHaveCount(0);

    const mutations = watch.stop();
    expect(mutations, 'the popup must not mutate').toEqual([]);

    await dialog.getByRole('button', { name: 'Close order row detail' }).click();
    await expect(dialog).toHaveCount(0);
  });
});
