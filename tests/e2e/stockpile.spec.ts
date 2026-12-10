import { expect, test, type Page } from '@playwright/test';

/**
 * AC-25 / D-89/D-90 — stockpile routes, table and role-visible controls.
 *
 * This spec is deterministic and does not depend on the Compose stack having
 * the v0.3 stockpile routes yet: it serves contract-shaped fixture responses
 * through the documented catch-all route technique used by `role-shell.spec.ts`.
 * It exercises the legacy redirects, the global table (including a Surplus),
 * the region projection and the ADMIN/MANAGER-only edit/movement controls. The
 * real-stack read and the mutating edit/use-stock path belong to T1-79 and are
 * gated on `E2E_MUTATE=1` there.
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
