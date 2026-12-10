import { expect, test, type Page } from '@playwright/test';
import { StackApi, loginViaUi } from './support/stack';

/**
 * AC-25 / AC-32 / D-89/D-90/D-94 — stockpile routes, table, role-visible
 * controls and the global change log.
 *
 * Two blocks live here:
 *
 * 1. `stockpile surfaces (documented fixtures)` is deterministic and needs no
 *    seeded stack: it serves contract-shaped responses through the documented
 *    catch-all route technique (`role-shell.spec.ts`) and proves the legacy
 *    redirects, the global table (including a Surplus), the region projection
 *    and the ADMIN/MANAGER-only edit/movement controls.
 * 2. `stockpile (real stack)` reads the seeded LIVE rows from the API and
 *    compares them with the rendered table and region projection, asserts the
 *    Cases/Stockpile change-log footer contract for the seeded ADMIN/MANAGER
 *    operator, and holds the only mutating paths — desired edit (set → verify →
 *    restore) and use-stock (+ the exact reversal that restores the figure) —
 *    gated on `E2E_MUTATE=1`.
 *
 * The specialist read-only surface is covered by `role-shell.spec.ts`, because
 * the local stack seeds only the D-24 operator (`admin,manager`).
 */

const REGION = {
  id: 'fixture-region',
  code: 'SAM-AMZ',
  name: 'Amazon',
  parent_id: null,
  active: true,
};

const STOCKPILE_ID = 'fixture-stockpile';

const SPECIES = {
  id: 'fixture-species',
  code: 'SWI-MAC',
  scientific_name: 'Swietenia macrophylla',
  common_name: 'Big-leaf mahogany',
};

function globalsForMode(mode: 'LIVE' | 'REPLAY') {
  return {
    generated_at: '2026-12-09T10:00:00Z',
    mode,
    count: 1,
    totals: {
      species_count: 1,
      species_with_gap: 0,
      desired_m3: 0,
      in_stock_m3: 12.5,
      on_the_road_m3: 0,
      potential_m3: 0,
      to_acquire_m3: -12.5,
      unattributed_closed_cases: 0,
      unattributed_acquired_m3: 0,
    },
    items: [
      {
        id: STOCKPILE_ID,
        mode,
        species: SPECIES,
        desired_m3: 0,
        in_stock_m3: 12.5,
        on_the_road_m3: 0,
        potential_m3: 0,
        to_acquire_m3: -12.5,
        updated_at: '2026-12-09T10:00:00Z',
      },
    ],
  };
}

function regionProjection(mode: 'LIVE' | 'REPLAY') {
  return {
    generated_at: '2026-12-09T10:00:00Z',
    mode,
    region: { id: REGION.id, code: REGION.code, name: REGION.name },
    count: 1,
    items: [{ species: SPECIES, desired_m3: 0 }],
  };
}

function movementHistory(mode: 'LIVE' | 'REPLAY') {
  return {
    generated_at: '2026-12-09T10:00:00Z',
    mode,
    stockpile_id: STOCKPILE_ID,
    count: 0,
    next_offset: null,
    items: [],
  };
}

function notifications() {
  return {
    count: 0,
    total: 0,
    page: 1,
    page_size: 1,
    unread_total: 0,
    items: [],
  };
}

async function mockStockpileStack(
  page: Page,
  role: 'specialist' | 'manager' | 'admin',
): Promise<void> {
  const user = {
    id: `fixture-${role}`,
    username: `fixture-${role}`,
    display_name: `Fixture ${role}`,
    roles: [role],
    region_ids: [REGION.id],
    region_codes: [REGION.code],
    permissions: [],
    effective_permissions: [],
    active: true,
  };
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
    if (pathname === '/regions' && method === 'GET') {
      return route.fulfill(json([REGION]));
    }
    if (pathname === '/notifications' && method === 'GET') {
      return route.fulfill(json(notifications()));
    }
    if (pathname === `/regions/${REGION.id}/stockpiles` && method === 'GET') {
      return route.fulfill(json(regionProjection(mode)));
    }
    if (pathname === '/stockpiles' && method === 'GET') {
      return route.fulfill(json(globalsForMode(mode)));
    }
    if (
      pathname === `/stockpiles/${STOCKPILE_ID}/movements` &&
      method === 'GET'
    ) {
      return route.fulfill(json(movementHistory(mode)));
    }
    // The region shell asks for freshness endpoints; an unconfigured provider
    // is an explicit UNKNOWN/ERROR, never an empty all-clear. The stockpile
    // assertions do not depend on them.
    return route.fulfill(
      json(
        {
          code: 'E2E_FIXTURE_NOT_MOCKED',
          message: `No fixture for ${method} ${pathname}`,
          request_id: 'e2e-fixture',
        },
        404,
      ),
    );
  });
}

test.describe('stockpile surfaces (documented fixtures)', () => {
  test('legacy /global/orders redirects to the global stockpile and keeps REPLAY', async ({
    page,
  }) => {
    await mockStockpileStack(page, 'manager');
    await page.goto('/global/orders?mode=REPLAY');

    await expect(page).toHaveURL(/\/global\/stockpile\?mode=REPLAY$/);
    await expect(
      page.getByRole('heading', { level: 1, name: 'Global stockpile' }),
    ).toBeVisible();
    await expect(page.getByLabel('Data namespace')).toHaveValue('REPLAY');

    const table = page.getByRole('table', { name: 'Global stockpile' });
    await expect(table).toBeVisible();
    for (const column of ['Desired', 'In stock', 'On the road', 'Potential', 'To acquire']) {
      await expect(table.getByRole('columnheader', { name: column })).toBeVisible();
    }
    await expect(table.getByText('Big-leaf mahogany · SWI-MAC')).toBeVisible();
    // A negative to_acquire is a surplus, never a clamped zero.
    await expect(
      table
        .getByTestId(`stockpile-row-${STOCKPILE_ID}`)
        .getByText('Surplus 12.5 m³'),
    ).toBeVisible();
  });

  test('legacy region demands redirect keeps REPLAY and shows the global projection', async ({
    page,
  }) => {
    await mockStockpileStack(page, 'specialist');
    await page.goto(`/r/${REGION.code}/demands?mode=REPLAY`);

    await expect(page).toHaveURL(
      new RegExp(`/r/${REGION.code}/stockpile\\?mode=REPLAY$`),
    );
    await expect(
      page.getByRole('heading', { level: 1, name: 'Stockpile' }),
    ).toBeVisible();
    await expect(page.getByLabel('Data namespace')).toHaveValue('REPLAY');
    await expect(page.getByText(/The stockpile plan is global/)).toBeVisible();
    await expect(page.getByText(/no stock quantity is attributed to Amazon/)).toBeVisible();

    const table = page.getByRole('table', { name: 'Amazon stock targets' });
    await expect(table).toBeVisible();
    await expect(table.getByRole('columnheader', { name: 'Desired' })).toBeVisible();
    await expect(table.getByRole('columnheader', { name: 'In stock' })).toHaveCount(0);
    await expect(table.getByText('Swietenia macrophylla')).toBeVisible();
  });

  test('a manager is offered the row edit and movement controls', async ({ page }) => {
    await mockStockpileStack(page, 'manager');
    await page.goto('/global/stockpile');

    await expect(
      page.getByRole('button', {
        name: 'Edit desired target for Swietenia macrophylla',
      }),
    ).toBeVisible();
    await page
      .getByRole('button', { name: 'Open stock details for Swietenia macrophylla' })
      .click();

    const dialog = page.getByRole('dialog');
    await expect(dialog.getByRole('heading', { name: 'Use stock' })).toBeVisible();
    await expect(dialog.getByRole('heading', { name: 'Movement history' })).toBeVisible();
    await expect(dialog.getByText('Desired')).toBeVisible();
  });

  test('a specialist sees the rows read-only and never the movement history', async ({
    page,
  }) => {
    await mockStockpileStack(page, 'specialist');
    await page.goto('/global/stockpile');

    await expect(page.getByRole('table', { name: 'Global stockpile' })).toBeVisible();
    await expect(
      page.getByRole('button', {
        name: 'Edit desired target for Swietenia macrophylla',
      }),
    ).toHaveCount(0);

    await page
      .getByRole('button', { name: 'Open stock details for Swietenia macrophylla' })
      .click();
    const dialog = page.getByRole('dialog');
    await expect(dialog.getByText('Desired')).toBeVisible();
    await expect(dialog.getByRole('heading', { name: 'Use stock' })).toHaveCount(0);
    await expect(dialog.getByRole('heading', { name: 'Movement history' })).toHaveCount(0);
  });
});

/** The five server-published quantities, verbatim (D-89/D-90). */
interface LiveStockRow {
  id: string;
  mode: 'LIVE' | 'REPLAY';
  species: {
    id: string;
    code: string;
    scientific_name: string;
    common_name: string | null;
  };
  desired_m3: number;
  in_stock_m3: number;
  on_the_road_m3: number;
  potential_m3: number;
  to_acquire_m3: number;
  updated_at: string;
}

interface LiveStockList {
  generated_at: string;
  mode: 'LIVE' | 'REPLAY';
  count: number;
  totals: {
    species_count: number;
    species_with_gap: number;
    desired_m3: number;
    in_stock_m3: number;
    on_the_road_m3: number;
    potential_m3: number;
    to_acquire_m3: number;
    unattributed_closed_cases: number;
    unattributed_acquired_m3: number;
  };
  items: LiveStockRow[];
}

interface LiveRegionStockpile {
  generated_at: string;
  mode: 'LIVE' | 'REPLAY';
  region: { id: string; code: string; name: string };
  count: number;
  items: Array<{
    species: LiveStockRow['species'];
    desired_m3: number;
  }>;
}

interface LiveMovement {
  id: string;
  quantity_m3: number;
  kind: 'PRODUCTION_USE' | 'CORRECTION';
  reason: string;
  note: string | null;
  reversal_of_id: string | null;
  created_at: string;
}

interface LiveMovementPage {
  stockpile_id: string;
  count: number;
  next_offset: number | null;
  items: LiveMovement[];
}

function speciesLabel(row: Pick<LiveStockRow, 'species'>): string {
  return row.species.common_name
    ? `${row.species.scientific_name} (${row.species.common_name})`
    : row.species.scientific_name;
}

function roundM3(value: number): number {
  return Math.round(value * 1000) / 1000;
}

test.describe('stockpile and change log (real stack)', () => {
  let api: StackApi;

  async function stockpiles(): Promise<LiveStockList> {
    const { status, body } = await api.get<LiveStockList>('/stockpiles?mode=LIVE');
    expect(status, 'GET /stockpiles?mode=LIVE').toBe(200);
    return body;
  }

  async function movements(stockpileId: string): Promise<LiveMovementPage> {
    const { status, body } = await api.get<LiveMovementPage>(
      `/stockpiles/${stockpileId}/movements?mode=LIVE&limit=100`,
    );
    expect(status, `movements of ${stockpileId}`).toBe(200);
    return body;
  }

  test.beforeAll(async () => {
    api = await StackApi.open();
  });

  test.afterAll(async () => {
    await api.close();
  });

  test('the global table is the server read: one row per species, surplus unclamped', async ({
    page,
  }) => {
    const data = await stockpiles();
    expect(data.items.length, 'the v0.3 seed creates global stockpile rows').toBeGreaterThan(0);
    expect(
      new Set(data.items.map((row) => row.species.id)).size,
      'one global row per (mode, species)',
    ).toBe(data.items.length);
    expect(data.count).toBe(data.items.length);

    await loginViaUi(page);
    await page.goto('/global/stockpile');
    await expect(
      page.getByRole('heading', { level: 1, name: 'Global stockpile' }),
    ).toBeVisible();

    const table = page.getByRole('table', { name: 'Global stockpile' });
    await expect(table).toBeVisible();
    for (const column of ['Desired', 'In stock', 'On the road', 'Potential', 'To acquire']) {
      await expect(table.getByRole('columnheader', { name: column })).toBeVisible();
    }
    await expect(table.locator('tbody tr')).toHaveCount(data.items.length);
    await expect(
      table.getByRole('rowheader', { name: new RegExp(`Totals · ${data.totals.species_count} species`) }),
    ).toBeVisible();

    const surplus = data.items.find((row) => row.to_acquire_m3 < 0);
    for (const row of data.items) {
      const rendered = table.getByTestId(`stockpile-row-${row.id}`);
      await expect(rendered).toContainText(row.species.scientific_name);
      await expect(rendered).toContainText(`· ${row.species.code}`);
    }
    if (surplus) {
      // A negative to acquire is a surplus, never a clamped zero.
      await expect(
        table.getByTestId(`stockpile-row-${surplus.id}`).getByText(/^Surplus /),
      ).toBeVisible();
    }

    // The unattributed acquisition disclosure is shown only when the server
    // reports it; it is never guessed into a row.
    if (
      data.totals.unattributed_closed_cases > 0 ||
      data.totals.unattributed_acquired_m3 > 0
    ) {
      await expect(page.getByTestId('unattributed-disclosure')).toContainText(
        'Unattributed acquisitions:',
      );
    } else {
      await expect(page.getByTestId('unattributed-disclosure')).toHaveCount(0);
    }
  });

  test('the region page is the desired-only projection and never claims region stock', async ({
    page,
  }) => {
    // The region projection mirrors the global species list with desired only;
    // pick a region whose projection actually carries rows.
    let region = (await api.regions('LIVE'))[0]!;
    let projection: LiveRegionStockpile | null = null;
    for (const candidate of await api.regions('LIVE')) {
      const { status, body } = await api.get<LiveRegionStockpile>(
        `/regions/${candidate.id}/stockpiles?mode=LIVE`,
      );
      expect(status, `GET /regions/${candidate.id}/stockpiles`).toBe(200);
      if (body.items.length > 0) {
        region = candidate;
        projection = body;
        break;
      }
    }
    expect(
      projection,
      'the v0.3 seed must expose the species list to region readers (T1-72)',
    ).not.toBeNull();
    const body = projection!;

    await loginViaUi(page);
    await page.goto(`/r/${region.code}/stockpile`);
    await expect(page.getByRole('heading', { level: 1, name: 'Stockpile' })).toBeVisible();
    await expect(page.getByText(/The stockpile plan is global/)).toBeVisible();
    await expect(
      page.getByText(`no stock quantity is attributed to ${region.name}`),
    ).toBeVisible();

    const table = page.getByRole('table', { name: `${region.name} stock targets` });
    await expect(table).toBeVisible();
    await expect(table.getByRole('columnheader', { name: 'Desired' })).toBeVisible();
    await expect(table.getByRole('columnheader', { name: 'In stock' })).toHaveCount(0);
    for (const row of body.items) {
      await expect(
        table.getByText(row.species.scientific_name, { exact: true }),
      ).toBeVisible();
    }
    // The region page is read-only for every role: no edit or movement control.
    await expect(page.getByRole('button', { name: /^Edit desired target for/ })).toHaveCount(0);
    await expect(page.getByRole('button', { name: /^Open stock details for/ })).toHaveCount(0);
  });

  test('the Stockpile footer exposes the global change log to ADMIN/MANAGER', async ({
    page,
  }) => {
    const changeRequests: URL[] = [];
    page.on('request', (call) => {
      const url = new URL(call.url());
      if (url.pathname.endsWith('/api/v1/changes')) changeRequests.push(url);
    });

    await loginViaUi(page);
    await page.goto('/global/stockpile');

    const footer = page.getByTestId('section-change-log-stockpile');
    await expect(footer).toBeVisible();
    await expect(
      footer.getByRole('heading', { name: 'Stockpile change log' }),
    ).toBeVisible();
    await expect(
      footer.getByText(/ADMIN and MANAGER only and\s+global scope/),
    ).toBeVisible();

    const trigger = footer.getByRole('button', { name: 'Change log', exact: true });
    await trigger.click();
    const panel = page.getByTestId('change-log-panel');
    await expect(panel).toBeVisible();
    await expect(
      panel.getByText('Read-only audit stream · ADMIN / MANAGER · global scope'),
    ).toBeVisible();
    await expect(
      panel.getByText('Section filter: stockpile entities', { exact: true }),
    ).toBeVisible();
    await expect(
      panel.getByText('One row per audited stockpile change', { exact: false }),
    ).toBeVisible();

    // Global scope: a section filter, never a region or entity filter.
    await expect.poll(() => changeRequests.length).toBeGreaterThan(0);
    const change = changeRequests[0]!;
    expect(change.searchParams.get('mode')).toBe('LIVE');
    expect(change.searchParams.get('entity_type')).toBe('stockpile');
    expect(change.search).not.toContain('region');

    await panel.getByRole('button', { name: 'Close change log' }).click();
    await expect(panel).toHaveCount(0);
    await expect(trigger).toBeFocused();
  });

  /**
   * Deliberately mutating: desired target set → verified → restored, so the
   * seeded plan is left exactly as it was found. Gated on E2E_MUTATE=1.
   */
  test('a manager edits a desired target and the server re-derives the row', async ({
    page,
  }) => {
    test.skip(
      process.env.E2E_MUTATE !== '1',
      'Mutating stockpile path: set E2E_MUTATE=1 to run (edits one LIVE stock row).',
    );
    const data = await stockpiles();
    const row = data.items[0]!;
    const before = row.desired_m3;
    const next = roundM3(before + 1.5);
    const label = speciesLabel(row);

    await loginViaUi(page);
    await page.goto('/global/stockpile');
    const table = page.getByRole('table', { name: 'Global stockpile' });
    const rendered = table.getByTestId(`stockpile-row-${row.id}`);

    await rendered
      .getByRole('button', { name: `Edit desired target for ${row.species.scientific_name}` })
      .click();
    const form = page.getByRole('form', {
      name: `Edit desired target for ${row.species.scientific_name}`,
    });
    await form.locator('input[type="number"]').fill(String(next));
    await form.getByRole('button', { name: 'Save' }).click();

    await expect(
      page.getByText(`Desired target saved for ${label}. The server re-derived the four quantities.`),
    ).toBeVisible();

    const afterWrite = await stockpiles();
    const written = afterWrite.items.find((item) => item.id === row.id)!;
    expect(written.desired_m3).toBe(next);
    // The server derives to_acquire = desired − in stock − on the road; the
    // browser never supplies it.
    expect(written.to_acquire_m3).toBe(
      roundM3(next - written.in_stock_m3 - written.on_the_road_m3),
    );
    expect(written.in_stock_m3).toBe(row.in_stock_m3);

    // Restore the seeded figure through the same audited UI path.
    await rendered
      .getByRole('button', { name: `Edit desired target for ${row.species.scientific_name}` })
      .click();
    const restore = page.getByRole('form', {
      name: `Edit desired target for ${row.species.scientific_name}`,
    });
    await restore.locator('input[type="number"]').fill(String(before));
    await restore.getByRole('button', { name: 'Save' }).click();
    await expect
      .poll(async () => (await stockpiles()).items.find((item) => item.id === row.id)?.desired_m3)
      .toBe(before);

    test.info().annotations.push({
      type: 'mutation',
      description: `stockpile ${label} (${row.id}) desired ${before} -> ${next} -> ${before} m3`,
    });
  });

  /**
   * Deliberately mutating: one production-use movement, then its exact reversal
   * (BR-12: a correction is a new opposite movement, never an edit), so the
   * seeded in-stock figure is restored. Gated on E2E_MUTATE=1.
   */
  test('use-stock records a movement and a correction restores the in-stock figure', async ({
    page,
  }) => {
    test.skip(
      process.env.E2E_MUTATE !== '1',
      'Mutating stockpile path: set E2E_MUTATE=1 to run (records one LIVE stock movement).',
    );
    const data = await stockpiles();
    const row = data.items.find((item) => item.in_stock_m3 >= 1);
    test.skip(
      row === undefined,
      'No LIVE stock row holds at least 1 m³; the seed must close a case with acquired volume (T1-72).',
    );
    const target = row!;
    const before = target.in_stock_m3;
    const amount = 0.5;

    await loginViaUi(page);
    await page.goto('/global/stockpile');
    await page
      .getByRole('button', {
        name: `Open stock details for ${target.species.scientific_name}`,
      })
      .click();

    const dialog = page.getByRole('dialog');
    await expect(dialog.getByRole('heading', { name: 'Use stock' })).toBeVisible();
    const form = dialog.getByRole('form', {
      name: `Use stock for ${target.species.scientific_name}`,
    });
    await form.getByLabel(/Quantity to use/).fill(String(amount));
    await form.getByLabel(/Reason \(3/).fill('E2E T1-79 production use');
    await form.getByRole('button', { name: 'Confirm use' }).click();

    await expect(
      form.getByText(/Recorded .* of production use\. The server re-derived in stock\./),
    ).toBeVisible();

    const used = (await movements(target.id)).items.find(
      (movement) =>
        movement.kind === 'PRODUCTION_USE' &&
        movement.reason === 'E2E T1-79 production use',
    );
    expect(used, 'the server stored the production-use movement').toBeTruthy();
    expect(used!.quantity_m3).toBe(-amount);
    await expect(dialog.getByTestId(`movement-${used!.id}`)).toContainText(
      'E2E T1-79 production use',
    );

    const afterUse = (await stockpiles()).items.find((item) => item.id === target.id)!;
    expect(afterUse.in_stock_m3).toBe(roundM3(before - amount));

    // Reversal: +0.5 linked to the movement, never an edit.
    await dialog
      .getByRole('button', { name: `Correct movement ${used!.id}` })
      .click();
    const correction = dialog.getByRole('form', {
      name: `Correction for movement ${used!.id}`,
    });
    await correction
      .getByLabel(/Correction reason \(3/)
      .fill('E2E T1-79 reversal of production use');
    await correction.getByRole('button', { name: 'Confirm correction' }).click();
    await expect(
      dialog.getByText(`Correction recorded for movement ${used!.id}.`),
    ).toBeVisible();

    const afterReverse = (await stockpiles()).items.find(
      (item) => item.id === target.id,
    )!;
    expect(afterReverse.in_stock_m3).toBe(before);
    const reversal = (await movements(target.id)).items.find(
      (movement) => movement.reversal_of_id === used!.id,
    );
    expect(reversal, 'the reversal links back to the movement').toBeTruthy();
    expect(reversal!.kind).toBe('CORRECTION');
    expect(reversal!.quantity_m3).toBe(amount);

    await dialog.getByRole('button', { name: 'Close stock detail' }).click();
    await expect(dialog).toHaveCount(0);

    test.info().annotations.push({
      type: 'mutation',
      description: `stockpile ${speciesLabel(target)} (${target.id}) production use ${amount} m3 + reversal; in stock ${before} -> ${afterUse.in_stock_m3} -> ${afterReverse.in_stock_m3}`,
    });
  });
});

