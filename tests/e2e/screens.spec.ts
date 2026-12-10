import { mkdirSync } from 'node:fs';
import path from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { StackApi, loginViaUi } from './support/stack';

/**
 * AC-01 / AC-20 — every core Phase 1 screen opens for the seeded operator with
 * server-backed data, reached through in-app navigation (no forced reloads), and
 * with no uncaught client exception. Screenshots are written only when
 * `E2E_EVIDENCE_DIR` is set (T1-20a evidence pack).
 *
 * The workspace leg is map-first (D-78): the map panel and its compact legend
 * come before the stacked impactful-alert and open-case lists, and there is no
 * forecast-horizon selector.
 */
const evidenceDir = process.env.E2E_EVIDENCE_DIR;

async function shoot(page: Page, name: string): Promise<void> {
  if (!evidenceDir) return;
  mkdirSync(evidenceDir, { recursive: true });
  await page.screenshot({ path: path.join(evidenceDir, `${name}.png`), fullPage: true });
}

const primary = (page: Page) => page.getByRole('navigation', { name: 'Primary' });
const sectionNav = (page: Page) => page.getByRole('navigation', { name: 'Administration sections' });
const destinations = (page: Page) => page.getByRole('tablist', { name: 'Destinations' });
const globalSections = (page: Page) =>
  page.getByRole('navigation', { name: 'Global sections' });

async function openRegion(page: Page, tabPattern: RegExp): Promise<void> {
  await destinations(page).getByRole('tab', { name: tabPattern }).click();
}

async function expectHeading(page: Page, name: string | RegExp): Promise<void> {
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible();
  await expect(page.getByText('AI OFF').first()).toBeVisible();
  await expect(page.getByText('AI ON')).toHaveCount(0);
}

test.describe('map-first screen tour', () => {
  let api: StackApi;
  let seaCaseReference: string;

  test.beforeAll(async () => {
    api = await StackApi.open();
    const region = await api.region('SEA-ISL');
    // The queue table defaults to the `ongoing` group; pick a row it shows.
    const queue = await api.get<{ items: Array<{ id: string; reference: string }> }>(
      `/regions/${region.id}/cases?mode=LIVE&outcome_group=ongoing`,
    );
    seaCaseReference = queue.body.items[0]!.reference;
  });

  test.afterAll(async () => {
    await api.close();
  });

  test('all operational and administration screens render', async ({ page }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));
    page.setDefaultTimeout(15_000);
    // The workspace canvas is sized for a desktop viewport (D-78): at
    // 1440×1000 it must be at least 520 px tall.
    await page.setViewportSize({ width: 1440, height: 1000 });

    await loginViaUi(page);
    // The region landing is the Workspace (D-74).
    await expect(page).toHaveURL(/\/r\/[A-Z-]+\/workspace$/);
    await expectHeading(page, 'Workspace');
    await expect(
      primary(page).getByRole('link', { name: 'Workspace' }),
    ).toHaveAttribute('aria-current', 'page');

    // D-78: no forecast-horizon selector, map before the stacked lists, legend
    // strip directly under the canvas.
    await expect(page.getByRole('region', { name: 'Time selector' })).toHaveCount(0);
    const mapBox = await page.locator('#map-canvas-panel').boundingBox();
    const alertsHeadingBox = await page
      .getByRole('heading', { name: 'Impactful alerts' })
      .boundingBox();
    const casesHeadingBox = await page
      .getByRole('heading', { name: 'Open cases' })
      .boundingBox();
    expect(mapBox).not.toBeNull();
    expect(alertsHeadingBox).not.toBeNull();
    expect(casesHeadingBox).not.toBeNull();
    expect(mapBox!.y).toBeLessThan(alertsHeadingBox!.y);
    expect(alertsHeadingBox!.y).toBeLessThan(casesHeadingBox!.y);
    const canvasBox = await page.getByTestId('map-canvas-frame').boundingBox();
    expect(canvasBox).not.toBeNull();
    expect(canvasBox!.height).toBeGreaterThanOrEqual(520);
    const legend = page.getByTestId('workspace-legend');
    await expect(legend.getByText('Official warnings')).toBeVisible();
    await expect(
      legend.getByRole('button', { name: /Official warnings/ }),
    ).toHaveAttribute('aria-pressed', 'true');

    // D-79: the map explanation is a hidden-until-opened disclosure beside the
    // map heading and the page header no longer repeats it. State stays visible
    // with the tip open.
    await expect(page.getByText(/Map leads with warning zones/)).toHaveCount(0);
    const mapPanel = page.locator('#map-canvas-panel');
    const mapHelp = mapPanel.getByRole('button', { name: 'About Workspace map' });
    const mapExplanation = page.getByText(/never an observed extent/);
    await expect(mapHelp).toHaveAttribute('aria-expanded', 'false');
    await expect(mapExplanation).not.toBeVisible();
    await mapHelp.click();
    await expect(mapHelp).toHaveAttribute('aria-expanded', 'true');
    await expect(mapExplanation).toBeVisible();
    await expect(page.getByTestId('hidden-counts')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(mapHelp).toHaveAttribute('aria-expanded', 'false');

    await shoot(page, '01-workspace');

    await primary(page).getByRole('link', { name: 'Workspace' }).click();
    await expectHeading(page, 'Workspace');
    await shoot(page, '02-map');

    await primary(page).getByRole('link', { name: 'Alerts' }).click();
    await expectHeading(page, 'Alerts & official warnings');
    await shoot(page, '03-alerts-sam');

    await openRegion(page, /LAT-GULF/);
    await expect(page.getByRole('main').getByText('LAT-GULF', { exact: true })).toBeVisible();
    await shoot(page, '04-alerts-latgulf');

    await openRegion(page, /CHN-YUN/);
    await primary(page).getByRole('link', { name: 'Opportunities' }).click();
    await expectHeading(page, 'Case work queue');
    await shoot(page, '05-cases-queue');

    await openRegion(page, /SEA-ISL/);
    await expectHeading(page, 'Case work queue');
    await shoot(page, '06-cases-sea');

    await page.getByRole('region', { name: 'Case queue table' })
      .getByRole('link', { name: `Open case ${seaCaseReference}` })
      .click();
    await expectHeading(page, seaCaseReference);
    await shoot(page, '07-case-detail');

    await page.getByRole('link', { name: /Back to case queue/ }).click();
    await expectHeading(page, 'Case work queue');

    await primary(page).getByRole('link', { name: 'Contractors' }).click();
    await expectHeading(page, 'Contractors');
    await shoot(page, '08-contractors');

    await primary(page).getByRole('link', { name: 'Timber catalogue' }).click();
    await expectHeading(page, 'Timber catalogue');
    await shoot(page, '09-catalogue');

    await primary(page).getByRole('link', { name: 'Procurement demands' }).click();
    // v0.2 (T1-40): the region page is the read-only order ledger.
    await expectHeading(page, 'Regional order ledger');
    await shoot(page, '10-demands');

    await page.getByRole('banner').getByRole('link', { name: 'Administration' }).click();
    await expectHeading(page, 'Administration');
    await shoot(page, '11-admin-overview');

    for (const [label, shot] of [
      ['Rules & thresholds', '12-admin-thresholds'],
      ['Integrations & jobs', '13-admin-integrations'],
      ['Users & roles', '14-admin-users'],
      ['Audit', '15-admin-audit'],
    ] as const) {
      await sectionNav(page).getByRole('link', { name: label }).click();
      await expectHeading(page, 'Administration');
      await shoot(page, shot);
    }

    // v0.2 (D-73): Global is the first destination of the one switcher. Its
    // sections are local navigation inside the global panel, not a chrome band.
    const openGlobal = async (label: string, heading: string, shot: string) => {
      await destinations(page).getByRole('tab', { name: /Global/ }).click();
      await globalSections(page).getByRole('link', { name: label, exact: true }).click();
      await expectHeading(page, heading);
      await shoot(page, shot);
    };
    await openGlobal('Overview', 'Global overview', '16-global-overview');
    await openGlobal('Regions', 'Global regions', '17-global-regions');
    await openGlobal('Cases', 'Global cases', '18-global-cases');
    await openGlobal('Orders', 'Global orders', '19-global-orders');
    await openGlobal('Contractors', 'Global contractors', '20-global-contractors');

    // Map list alternative (accessible mirror) and the REPLAY namespace label.
    // D-80: the tab label is one short word; the canonical code is the stable
    // handle and remains SAM-AMZ.
    await openRegion(page, /SAM-AMZ/);
    await primary(page).getByRole('link', { name: 'Workspace' }).click();
    await page.getByRole('button', { name: 'List', exact: true }).click();
    await expect(page.getByRole('table', { name: /Accessible list alternative/ })).toBeVisible();
    await shoot(page, '21-map-list');

    await primary(page).getByRole('link', { name: 'Opportunities' }).click();
    await page.getByLabel('Data namespace').selectOption('REPLAY');
    // v0.2 seeds a synthetic REPLAY case per region (D-67), so the namespace
    // renders its own labelled rows instead of a 404.
    await expect(page.getByText(/Replay namespace — synthetic scenario data/)).toBeVisible();
    await expect(page.getByText('Namespace REPLAY')).toBeVisible();
    await shoot(page, '22-cases-replay-namespace');

    expect(pageErrors, 'no uncaught client exception on the tour').toEqual([]);
  });
});
