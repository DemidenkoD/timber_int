import { expect, test, type Page } from '@playwright/test';
import {
  StackApi,
  feedLabel,
  loginViaUi,
  warningsStripState,
  type WarningsCoveragePayload,
} from './support/stack';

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

interface WarningRow {  id: string;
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

interface WarningsPayload extends WarningsCoveragePayload {
  coverage_banner: string;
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

  test('SAM-AMZ renders every API warning row or the explicit empty state, and never an all-clear', async ({
    page,
  }) => {
    const region = await api.region('SAM-AMZ');
    const { status: warningsStatus, body: warnings } = await api.get<WarningsPayload>(
      `/regions/${region.id}/warnings?mode=LIVE`,
    );
    // A failed read must fail the test, not be read as "no warnings".
    expect(warningsStatus, 'warnings read').toBe(200);
    const coverageLabel = feedLabel(warnings.coverage_state);

    await loginViaUi(page);
    await openAlerts(page, 'SAM-AMZ');
    // The default lens is IMPACTFUL; this check covers every API warning row.
    await page.getByRole('button', { name: 'Show all' }).click();

    const warningsPanel = page.locator('#official-warnings');
    // The coverage badge is always visible and carries the API's state.
    await expect(
      warningsPanel.getByText(`Coverage ${coverageLabel}`, { exact: true }),
    ).toBeVisible();
    if (warnings.coverage_banner.trim()) {
      await expect(
        warningsPanel.getByText(warnings.coverage_banner.trim(), { exact: true }),
      ).toBeVisible();
    }

    // Coverage per provider is shown, not summarised away. An empty corpus is
    // an explicit absence (no table), never a fabricated "all healthy" row.
    const coverageTable = page.getByRole('table', {
      name: 'Official warning provider coverage',
    });
    if (warnings.coverage.length === 0) {
      await expect(coverageTable).toHaveCount(0);
    } else {
      await expect(coverageTable).toBeVisible();
      for (const entry of warnings.coverage) {
        const row = coverageTable.getByRole('row').filter({ hasText: entry.provider });
        await expect(row).toBeVisible();
        await expect(
          row.getByText(feedLabel(entry.status), { exact: true }),
        ).toBeVisible();
      }
    }
    // Gaps are named.
    for (const gap of warnings.gaps) {
      await expect(warningsPanel.getByText(new RegExp(`${gap.country} · `)).first()).toBeVisible();
    }

    // Every API warning row, or the component's own honest empty state. An
    // empty provider corpus is legal right after a reset; treating it as an
    // error here would force a hardcoded non-empty corpus.
    const rows = warningsPanel.locator('[data-warning-id]');
    if (warnings.warnings.length === 0) {
      const expectedTitle =
        coverageLabel === 'UNKNOWN'
          ? 'Official warning coverage UNKNOWN'
          : warnings.overlay && warnings.overlay.total > 0
            ? 'No regional warning rows — global overlay events exist'
            : 'No official warnings in this response';
      await expect(
        warningsPanel.getByText(expectedTitle, { exact: true }),
      ).toBeVisible();
      await expect(warningsPanel.getByText(/not an all-clear/i).first()).toBeVisible();
      await expect(rows).toHaveCount(0);
    } else {
      await expect(
        warningsPanel.getByText('Official warning', { exact: false }).first(),
      ).toBeVisible();
      await expect(rows).toHaveCount(warnings.warnings.length);
      await expect(
        warningsPanel.getByText(warnings.warnings[0]!.headline, { exact: true }).first(),
      ).toBeVisible();
      await expect(
        warningsPanel.getByText(warnings.warnings[0]!.source, { exact: false }).first(),
      ).toBeVisible();
    }

    // The panel's always-visible statement: coverage gaps exist everywhere and
    // missing/stale/failed official data is not an all-clear.
    await expect(
      warningsPanel.getByText(
        /Coverage gaps exist in every region\. Missing, stale or failed\s+official data is not an all-clear\./,
      ),
    ).toBeVisible();

    // The internal feed is derived, not assumed empty.
    const alerts = await api.get<AlertsPayload>(
      `/regions/${region.id}/alerts?status=ACTIVE&status=UPDATED&mode=LIVE`,
    );
    expect(alerts.status, 'internal alerts read').toBe(200);
    const internal = page.locator('#internal-alerts');
    if (alerts.body.count === 0) {
      await expect(
        internal.getByText('Absence of alerts is not evidence of safe conditions.', {
          exact: false,
        }),
      ).toBeVisible();
      await expect(internal.locator('[data-alert-id]')).toHaveCount(0);
    } else {
      await expect(internal.locator('[data-alert-id]')).toHaveCount(alerts.body.count);
    }

    // Separate facts stay visually and semantically distinct (badges carry the
    // term in their title, the heading uses the plural).
    await expect(internal.locator('span[title="Internal rule-based alert"]')).toBeVisible();
    await expect(
      warningsPanel.locator('span[title="Official warning — distinct from internal rule alerts"]'),
    ).toBeVisible();
  });

  test('LAT-GULF shows the provider coverage state the API reports and still refuses an all-clear', async ({
    page,
  }) => {
    const region = await api.region('LAT-GULF');
    const { status: warningsStatus, body: warnings } = await api.get<WarningsPayload>(
      `/regions/${region.id}/warnings?mode=LIVE`,
    );
    expect(warningsStatus, 'warnings read').toBe(200);
    // The provider corpus is empty until the ingestion cycle repopulates it, so
    // the state is derived; the UI must show exactly this state, never a guess.
    const coverageLabel = feedLabel(warnings.coverage_state);
    const stripState = warningsStripState(warnings);

    await loginViaUi(page);
    await openAlerts(page, 'LAT-GULF');
    // The default lens is IMPACTFUL; this check covers every API warning row.
    await page.getByRole('button', { name: 'Show all' }).click();

    const warningsPanel = page.locator('#official-warnings');
    await expect(
      warningsPanel.getByText(`Coverage ${coverageLabel}`, { exact: true }),
    ).toBeVisible();
    if (warnings.coverage_banner.trim()) {
      await expect(
        warningsPanel.getByText(warnings.coverage_banner.trim(), { exact: true }),
      ).toBeVisible();
    }

    const coverageTable = page.getByRole('table', {
      name: 'Official warning provider coverage',
    });
    if (warnings.coverage.length === 0) {
      await expect(coverageTable).toHaveCount(0);
    } else {
      await expect(coverageTable).toBeVisible();
      for (const entry of warnings.coverage) {
        const row = coverageTable.getByRole('row').filter({ hasText: entry.provider });
        await expect(row).toBeVisible();
        await expect(
          row.getByText(feedLabel(entry.status), { exact: true }),
        ).toBeVisible();
      }
    }

    // Gaps remain visible even when a provider is degraded or unknown.
    for (const gap of warnings.gaps) {
      await expect(warningsPanel.getByText(new RegExp(`${gap.country} · `)).first()).toBeVisible();
    }

    // The row list follows the API. A GDACS event assigned to this region is a
    // legitimate regional row even though its geometry is a provider Point; it
    // is labelled as a point / overlay context, never as "AREA UNKNOWN" (that
    // label is reserved for a warning with no geometry at all).
    const rows = warningsPanel.locator('[data-warning-id]');
    await expect(rows).toHaveCount(warnings.warnings.length);

    if (warnings.warnings.length === 0) {
      const expectedTitle =
        coverageLabel === 'UNKNOWN'
          ? 'Official warning coverage UNKNOWN'
          : warnings.overlay && warnings.overlay.total > 0
            ? 'No regional warning rows — global overlay events exist'
            : 'No official warnings in this response';
      await expect(
        warningsPanel.getByText(expectedTitle, { exact: true }),
      ).toBeVisible();
      await expect(warningsPanel.getByText(/not an all-clear/i).first()).toBeVisible();
    }

    // The panel's always-visible statement, present in both the degraded and
    // the empty corpus case.
    await expect(
      warningsPanel.getByText(
        /Coverage gaps exist in every region\. Missing, stale or failed\s+official data is not an all-clear\./,
      ),
    ).toBeVisible();

    // The integration-health strip names the warnings row state in its detail
    // popover, so the same API state is provable there without hardcoding it.
    const freshness = page.getByRole('region', { name: 'Integration health check' });
    await freshness.getByRole('button', { name: 'About Integration health check' }).click();
    await expect(
      freshness.getByText(new RegExp(`warnings ${stripState}`)),
    ).toBeVisible();
    if (stripState === 'FAILED') {
      await expect(
        freshness.getByText(/A FAILED provider is not shown as current/),
      ).toBeVisible();
    }
    if (stripState === 'UNKNOWN') {
      await expect(
        freshness.getByText(/An UNKNOWN provider is not an all-clear/),
      ).toBeVisible();
    }
    for (const entry of warnings.coverage) {
      const role = entry.national ? 'national' : 'overlay';
      await expect(
        freshness.getByText(`${entry.provider} (${role}) ${entry.status}`),
      ).toBeVisible();
    }
    if (warnings.gaps.length > 0) {
      await expect(
        freshness.getByText(`Coverage gaps (${warnings.gaps.length})`),
      ).toBeVisible();
    }

    for (const warning of warnings.warnings) {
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
    const overlay = warnings.overlay;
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
