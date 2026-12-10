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

/**
 * The tour needs one open case and the region code that owns it. It is derived
 * from the API rather than pinned to a region: the v0.3 seed distributes eight
 * LIVE cases across regions (T1-72), so no single code is guaranteed to carry a
 * row the queue's default `ongoing` group shows.
 */
async function ongoingCaseForTour(
  api: StackApi,
): Promise<{ code: string; reference: string }> {
  for (const region of await api.regions('LIVE')) {
    const queue = await api.get<{
      items: Array<{ id: string; reference: string }>;
    }>(`/regions/${region.id}/cases?mode=LIVE&outcome_group=ongoing`);
    const first = queue.body.items[0];
    if (queue.status === 200 && first) {
      return { code: region.code, reference: first.reference };
    }
  }
  throw new Error(
    'No LIVE region has an ongoing case; the seed must create the v0.3 cases (T1-72).',
  );
}

test.describe('map-first screen tour', () => {
  let api: StackApi;
  let tourCase: { code: string; reference: string };

  test.beforeAll(async () => {
    api = await StackApi.open();
    tourCase = await ongoingCaseForTour(api);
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

    // The map canvas sizes itself asynchronously (MapLibre resizes its
    // container), so the page can reflow while a spec takes several
    // `boundingBox()` snapshots; comparing a stale snapshot with a fresh one is
    // not a layout assertion. Wait for the canvas to be sized, reset the scroll,
    // then read every relevant box in ONE layout pass, in document coordinates.
    await expect
      .poll(async () => {
        const box = await page.getByTestId('map-canvas-frame').boundingBox();
        return box?.height ?? 0;
      })
      .toBeGreaterThanOrEqual(520);
    await page.evaluate(() => window.scrollTo(0, 0));

    const layout = await page.evaluate(() => {
      const box = (selector: string) => {
        const element = document.querySelector(selector);
        if (!element) return null;
        const rect = element.getBoundingClientRect();
        return {
          top: rect.top + window.scrollY,
          bottom: rect.bottom + window.scrollY,
          width: rect.width,
          height: rect.height,
        };
      };
      return {
        scrollY: window.scrollY,
        map: box('#map-canvas-panel'),
        canvas: box('[data-testid="map-canvas-frame"]'),
        legend: box('[data-testid="workspace-legend"]'),
        alerts: box('[data-testid="workspace-alerts-section"]'),
        cases: box('[data-testid="workspace-cases-section"]'),
      };
    });

    expect(layout.scrollY, 'the layout is measured at the top of the page').toBe(0);
    expect(layout.map, 'map panel present').not.toBeNull();
    expect(layout.canvas, 'map canvas frame present').not.toBeNull();
    expect(layout.legend, 'workspace legend present').not.toBeNull();
    expect(layout.alerts, 'alerts board section present').not.toBeNull();
    expect(layout.cases, 'cases board section present').not.toBeNull();
    // Map first, then the alert list, then the case list (D-78).
    expect(layout.map!.top).toBeLessThan(layout.alerts!.top);
    expect(layout.alerts!.top).toBeLessThan(layout.cases!.top);
    // The canvas is desktop-sized, and the legend strip sits directly under it.
    expect(layout.canvas!.height).toBeGreaterThanOrEqual(520);
    expect(layout.canvas!.width).toBeGreaterThanOrEqual(1000);
    expect(layout.legend!.top).toBeGreaterThanOrEqual(
      layout.canvas!.bottom - 1,
    );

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

    // The toured case comes from whichever region the API reported (T1-72).
    const tourTab = new RegExp(tourCase.code.replace('-', '\\-'));
    await openRegion(page, tourTab);
    await expectHeading(page, 'Case work queue');
    await shoot(page, '06-cases-region');

    await page.getByRole('region', { name: 'Case queue table' })
      .getByRole('link', { name: `Open case ${tourCase.reference}` })
      .click();
    await expectHeading(page, tourCase.reference);
    await shoot(page, '07-case-detail');

    await page.getByRole('link', { name: /Back to case queue/ }).click();
    await expectHeading(page, 'Case work queue');

    await primary(page).getByRole('link', { name: 'Contractors' }).click();
    await expectHeading(page, 'Contractors');
    await shoot(page, '08-contractors');

    await primary(page).getByRole('link', { name: 'Timber catalogue' }).click();
    await expectHeading(page, 'Timber catalogue');
    await shoot(page, '09-catalogue');

    await primary(page).getByRole('link', { name: 'Stockpile' }).click();
    // v0.3 (T1-74): the region page is the desired-only stock projection.
    await expectHeading(page, 'Stockpile');
    await shoot(page, '10-stockpile');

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
    await openGlobal('Stockpile', 'Global stockpile', '19-global-stockpile');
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
