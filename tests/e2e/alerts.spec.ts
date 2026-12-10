import { expect, test, type Page } from '@playwright/test';
import { StackApi, loginViaUi } from './support/stack';

/**
 * AC-03 / AC-08 — official warnings and internal rule alerts are separate
 * facts, coverage gaps are explicit and an empty rule feed is never an
 * all-clear.
 *
 * Counts and headlines are taken from the API immediately before the UI
 * assertion, so a stale or invented list fails the test.
 */
interface AlertsPayload {
  count: number;
  items: Array<{ id: string; status: string; headline: string }>;
}

interface WarningRow {
  id: string;
  headline: string;
  source: string;
  category?: string;
  geometry_type?: string | null;
  region_id?: string | null;
  area_geojson?: unknown;
}

interface WarningOverlay {
  provider: string;
  total: number;
  assigned_this_region: number;
  unassigned_placed: number;
  unassigned_unplaced: number;
  events: Array<{ id: string }>;
}

interface WarningsPayload {
  coverage_state: string;
  coverage_banner: string;
  coverage: Array<{ provider: string; status: string }>;
  gaps: Array<{ country: string; status: string }>;
  warnings: WarningRow[];
  /** ADR-0018 §4.2 global overlay population; absent means UNKNOWN, not zero. */
  overlay?: WarningOverlay | null;
}

async function openAlerts(page: Page, code: string): Promise<void> {
  await page.goto(`/r/${code}/alerts`);
  await expect(
    page.getByRole('heading', { name: 'Alerts & official warnings', level: 1 }),
  ).toBeVisible();
}

test.describe('alerts and official warnings', () => {
  let api: StackApi;

  test.beforeAll(async () => {
    api = await StackApi.open();
  });

  test.afterAll(async () => {
    await api.close();
  });

  test('SAM-AMZ lists every API warning with coverage and gaps, and no false all-clear', async ({
    page,
  }) => {
    const region = await api.region('SAM-AMZ');
    const warnings = await api.get<WarningsPayload>(`/regions/${region.id}/warnings?mode=LIVE`);
    expect(warnings.body.warnings.length).toBeGreaterThan(0);

    await loginViaUi(page);
    await openAlerts(page, 'SAM-AMZ');
    // The default lens is IMPACTFUL; this check covers every API warning row.
    await page.getByRole('button', { name: 'Show all' }).click();

    const warningsPanel = page.locator('#official-warnings');
    await expect(warningsPanel.getByText('Official warning', { exact: false }).first()).toBeVisible();
    await expect(warningsPanel.locator('[data-warning-id]')).toHaveCount(
      warnings.body.warnings.length,
    );
    await expect(warningsPanel.getByText(warnings.body.warnings[0]!.headline, { exact: true }).first()).toBeVisible();
    await expect(warningsPanel.getByText(warnings.body.warnings[0]!.source, { exact: false }).first()).toBeVisible();

    // Coverage per provider is shown, not summarised away.
    const coverageTable = page.getByRole('table', { name: 'Official warning provider coverage' });
    for (const entry of warnings.body.coverage) {
      await expect(
        coverageTable.getByRole('row').filter({ hasText: entry.provider }),
      ).toBeVisible();
    }
    // Gaps are named.
    for (const gap of warnings.body.gaps) {
      await expect(warningsPanel.getByText(new RegExp(`${gap.country} · `)).first()).toBeVisible();
    }
    await expect(warningsPanel.getByText(/Absence of warning data does not mean absence of hazard/)).toBeVisible();

    // The internal feed is empty today and says why that is not an all-clear.
    const internal = page.locator('#internal-alerts');
    const alerts = await api.get<AlertsPayload>(
      `/regions/${region.id}/alerts?status=ACTIVE&status=UPDATED&mode=LIVE`,
    );
    expect(alerts.body.count).toBe(0);
    await expect(internal.getByText('Absence of alerts is not evidence of safe conditions.')).toBeVisible();
    await expect(internal.getByText(/empty rule feed can mean the forecast did not cross a configured threshold; it is not an all-clear/)).toBeVisible();

    // Separate facts stay visually and semantically distinct (badges carry the
    // term in their title, the heading uses the plural).
    await expect(internal.locator('span[title="Internal rule-based alert"]')).toBeVisible();
    await expect(
      warningsPanel.locator('span[title="Official warning — distinct from internal rule alerts"]'),
    ).toBeVisible();
  });

  test('LAT-GULF shows FAILED provider coverage and still refuses an all-clear', async ({
    page,
  }) => {
    const region = await api.region('LAT-GULF');
    const warnings = await api.get<WarningsPayload>(`/regions/${region.id}/warnings?mode=LIVE`);
    expect(warnings.body.coverage_state).toBe('FAILED');
    const failed = warnings.body.coverage.filter((entry) => entry.status === 'FAILED');
    expect(failed.length).toBeGreaterThan(0);

    await loginViaUi(page);
    await openAlerts(page, 'LAT-GULF');
    // The default lens is IMPACTFUL; this check covers every API warning row.
    await page.getByRole('button', { name: 'Show all' }).click();

    const warningsPanel = page.locator('#official-warnings');
    await expect(warningsPanel.getByText(/Coverage FAILED/)).toBeVisible();
    for (const entry of failed) {
      await expect(warningsPanel.getByText(new RegExp(`${entry.provider}: FAILED`))).toBeVisible();
    }
    await expect(warningsPanel.getByText(warnings.body.coverage_banner)).toBeVisible();

    // Gaps remain visible even when a provider failed.
    for (const gap of warnings.body.gaps) {
      await expect(warningsPanel.getByText(new RegExp(`${gap.country} · `)).first()).toBeVisible();
    }

    // The row list follows the API. A GDACS event assigned to this region is a
    // legitimate regional row even though its geometry is a provider Point; it
    // is labelled as a point / overlay context, never as "AREA UNKNOWN" (that
    // label is reserved for a warning with no geometry at all).
    const rows = warningsPanel.locator('[data-warning-id]');
    await expect(rows).toHaveCount(warnings.body.warnings.length);

    if (warnings.body.warnings.length === 0) {
      await expect(
        warningsPanel.getByText(
          /No regional warning rows — global overlay events exist|No official warnings in this response/,
        ),
      ).toBeVisible();
      await expect(warningsPanel.getByText(/not an all-clear/i).last()).toBeVisible();
    }

    for (const warning of warnings.body.warnings) {
      const row = warningsPanel.locator(`[data-warning-id="${warning.id}"]`);
      await expect(row).toBeVisible();
      await expect(row.getByText(warning.headline, { exact: true })).toBeVisible();

      if (warning.geometry_type === 'Point') {
        await expect(row.getByText(/provider point location · no area drawn/)).toBeVisible();
        await expect(row.getByText(/^Point \d+\.\d{3}°[NS], \d+\.\d{3}°[EW] · no area drawn$/)).toBeVisible();
        await expect(row.getByText('AREA UNKNOWN')).toHaveCount(0);
        if (warning.category === 'DISASTER_OVERLAY') {
          await expect(
            row.getByText(/Disaster overlay \((assigned|intersects this region)\) · context/),
          ).toBeVisible();
          if (warning.region_id === region.id) {
            await expect(row.getByText(/Disaster overlay \(assigned\) · context/)).toBeVisible();
          }
        }
      } else if (!warning.area_geojson) {
        // No geometry at all is the only case that may say AREA UNKNOWN.
        await expect(row.getByText('AREA UNKNOWN')).toBeVisible();
      }
    }

    // The global overlay is context, never national coverage; its counts and
    // rows come from the response.
    const overlay = warnings.body.overlay;
    if (overlay) {
      const context = warningsPanel.getByTestId('alerts-overlay-context');
      await expect(
        context.getByRole('heading', {
          name: /Global disaster overlay — context, not national coverage/,
        }),
      ).toBeVisible();
      await expect(context).toContainText(`${overlay.provider}`);
      await expect(context).toContainText(`${overlay.total} event(s) in this mode`);
      await expect(context).toContainText(`${overlay.assigned_this_region} assigned to`);
      await expect(context).toContainText(
        `${overlay.unassigned_placed} unassigned with a location`,
      );
      await expect(context).toContainText(
        `${overlay.unassigned_unplaced} unassigned with no location`,
      );
      await expect(context).toContainText(/not an all-clear/);
      await expect(context.locator('[data-overlay-event-id]')).toHaveCount(
        overlay.events.length,
      );
    }
  });

  test('the status filter is URL-driven, never becomes empty and refetches', async ({ page }) => {
    const region = await api.region('SAM-AMZ');
    const requested: string[] = [];
    page.on('request', (call) => {
      const url = new URL(call.url());
      if (url.pathname.endsWith(`/regions/${region.id}/alerts`)) {
        requested.push(url.search);
      }
    });

    await loginViaUi(page);
    await openAlerts(page, 'SAM-AMZ');

    // The default is materialised in the URL, not silently implied.
    await expect(page).toHaveURL(/status=ACTIVE/);
    await expect(page).toHaveURL(/status=UPDATED/);
    // Wait for the filtered response before toggling: the checkbox state is
    // derived from the URL, so interacting mid-navigation would race.
    await expect(
      page.getByText('Absence of alerts is not evidence of safe conditions.'),
    ).toBeVisible();
    await expect
      .poll(() => requested.some((search) => search.includes('status=ACTIVE') && search.includes('status=UPDATED')))
      .toBe(true);

    const filter = page.locator('#internal-alerts fieldset', { hasText: 'Status filter' });
    const activeBox = filter.getByRole('checkbox', { name: 'ACTIVE', exact: true });
    await activeBox.click();
    await expect(activeBox).not.toBeChecked();

    await expect(page).not.toHaveURL(/status=ACTIVE/);
    await expect(page).toHaveURL(/status=UPDATED/);
    await expect
      .poll(() => requested.some((search) => !search.includes('ACTIVE') && search.includes('status=UPDATED')))
      .toBe(true);

    // The last selected status cannot be cleared into an implicit "all".
    // click(), not uncheck(): the guarded control refuses to change state and
    // uncheck() would report a failed click instead of the guard.
    await filter.getByRole('checkbox', { name: 'UPDATED', exact: true }).click();
    await expect(filter.getByRole('checkbox', { name: 'UPDATED', exact: true })).toBeChecked();

    // Adding CANCELLED widens the query and shows the status-specific empty copy.
    await filter.getByRole('checkbox', { name: 'ACTIVE', exact: true }).click();
    await filter.getByRole('checkbox', { name: 'CANCELLED', exact: true }).click();
    await expect(page).toHaveURL(/status=CANCELLED/);
    await expect(
      page.getByText('No internal alerts for Amazon in the selected statuses'),
    ).toBeVisible();
  });
});
