import { expect, test, type Page } from '@playwright/test';
import {
  StackApi,
  loginViaUi,
  warningsCoverageState,
  warningsStripState,
  type WarningsCoveragePayload,
} from './support/stack';

/**
 * AC-02 / AC-08 / AC-20 — the map-first workspace (D-78), the compact legend
 * strip, the opt-in OWM overlay, the accessible list alternative and the
 * explicit FAILED coverage for LAT-GULF.
 *
 * The workspace no longer has a forecast-horizon selector: the map reads the
 * current server horizon. Acquisition-window chips are a different control and
 * still filter the alert and case lists.
 *
 * Every expected value is read from the real API first, so the assertions fail
 * if the page invents, zeroes or mixes region data.
 */
interface WarningPayload extends WarningsCoveragePayload {
  coverage_banner: string;
  warnings: Array<{ headline: string; source: string }>;
}

interface WorkspacePayload {
  window: string;
  as_of: string;
  open_cases: unknown[];
  awaiting_approval: number;
  hidden: { advisory_count: number; context_count: number; unknown_count: number };
  windows: { active_now: number; next_24h: number; next_72h: number; all: number };
}

/** The region landing surface is the Workspace (D-74). */
async function openWorkspace(page: Page, code: string): Promise<void> {
  await page.goto(`/r/${code}/workspace`);
  await expect(page.getByRole('heading', { name: 'Workspace', level: 1 })).toBeVisible();
}

/**
 * `/r/:code/map` is the pre-D-74 name of this surface. Existing deep links must
 * keep working: the redirect lands on `/workspace`.
 */
async function openLegacyMap(page: Page, code: string): Promise<void> {
  await page.goto(`/r/${code}/map`);
  await expect(page).toHaveURL(new RegExp(`/r/${code}/workspace$`));
  await expect(page.getByRole('heading', { name: 'Workspace', level: 1 })).toBeVisible();
}

function utcLabel(iso: string): string {
  return `${new Date(iso).toISOString().slice(0, 16).replace('T', ' ')} UTC`;
}

test.describe('map-first workspace and legend', () => {
  let api: StackApi;
  let samId: string;
  let gulfId: string;

  test.beforeAll(async () => {
    api = await StackApi.open();
    samId = (await api.region('SAM-AMZ')).id;
    gulfId = (await api.region('LAT-GULF')).id;
  });

  test.afterAll(async () => {
    await api.close();
  });

  test('reads the current server horizon and shows no time selector', async ({ page }) => {
    await loginViaUi(page);
    await openWorkspace(page, 'SAM-AMZ');

    // D-78: the forecast-horizon control is gone; the acquisition-window chips
    // remain and are asserted separately.
    await expect(page.getByRole('region', { name: 'Time selector' })).toHaveCount(0);
    await expect(page.getByRole('group', { name: 'Forecast time' })).toHaveCount(0);

    const { body } = await api.get<WorkspacePayload>(
      `/regions/${samId}/workspace?window=now&tier=IMPACTFUL&mode=LIVE`,
    );
    // The reference time is the server's, shown in the acquisition bar.
    const acquisition = page.getByRole('region', {
      name: 'Acquisition window and impact lens',
    });
    await expect(acquisition.getByText(utcLabel(body.as_of)).first()).toBeVisible();

    // A reload keeps the same NOW horizon; no `at` parameter is reintroduced.
    await page.reload();
    await expect(page).toHaveURL(/\/r\/SAM-AMZ\/workspace$/);
    await expect(page.getByRole('region', { name: 'Time selector' })).toHaveCount(0);
  });

  test('the legacy /map deep link redirects onto the workspace', async ({ page }) => {
    await loginViaUi(page);
    await openLegacyMap(page, 'SAM-AMZ');

    // The redirect is in-place and carries no forecast horizon.
    await expect(page).toHaveURL(/\/r\/SAM-AMZ\/workspace$/);
    await expect(
      page.getByRole('main').getByText('SAM-AMZ', { exact: true }),
    ).toBeVisible();
    await expect(page.getByRole('region', { name: 'Time selector' })).toHaveCount(0);
  });

  test('region switch surfaces the LAT-GULF coverage state the API reports', async ({
    page,
  }) => {
    await loginViaUi(page);
    await openWorkspace(page, 'SAM-AMZ');

    // One persistent destination switcher (D-73): Global first, then regions.
    // D-80: the tab copy is one short word and the canonical code is rendered
    // beside it, so the code is the stable handle here.
    const destinations = page.getByRole('tablist', { name: 'Destinations' });
    const gulf = destinations.getByRole('tab', { name: /LAT-GULF/ });
    await destinations.getByRole('tab', { name: /SAM-AMZ/ }).focus();
    await page.keyboard.press('ArrowRight');

    // Region tabs are path-based and there is no weather horizon to carry.
    await expect(page).toHaveURL(/\/r\/LAT-GULF\/workspace$/);
    await expect(gulf).toHaveAttribute('aria-selected', 'true');
    await expect(
      page.getByRole('main').getByText('LAT-GULF', { exact: true }),
    ).toBeVisible();

    // The provider corpus is empty until the ingestion cycle repopulates it, so
    // the expected state is derived from the response. The UI must show exactly
    // this state and must never present it as an all-clear.
    const { status: warningsStatus, body } = await api.get<WarningPayload>(
      `/regions/${gulfId}/warnings?mode=LIVE`,
    );
    expect(warningsStatus, 'warnings read').toBe(200);
    const stripState = warningsStripState(body);
    const legendState = warningsCoverageState(body);

    // T1-60: the header carries no warning-coverage pill. The strip aggregates
    // the warning feed into one label that names every degraded provider, so the
    // state is provable without opening anything. The legend below is the other
    // surviving carrier (asserted with the same derived state).
    const freshness = page.getByRole('region', { name: 'Integration health check' });
    const overall = freshness.getByTestId('freshness-overall');
    // The aggregate also folds in the forecast and overlay providers, whose
    // state this test does not own; the strip must simply never read as an
    // all-clear when the warnings row is not FRESH. Any FAILED provider makes
    // the aggregate ERROR, which is the one precise aggregate rule used here.
    if (stripState !== 'FRESH') {
      await expect(overall).not.toContainText('Actual');
      await expect(overall).toContainText(/UNKNOWN|PARTIAL|STALE|ERROR/);
      if (stripState === 'FAILED') {
        await expect(overall).toContainText('ERROR');
        await expect(overall).toContainText('warnings');
      }
    }

    // Per-provider detail and the explanatory summary live behind the `?`.
    const details = freshness.getByRole('button', {
      name: 'About Integration health check',
    });
    await expect(details).toHaveAttribute('aria-expanded', 'false');
    await details.click();
    await expect(details).toHaveAttribute('aria-expanded', 'true');
    await expect(freshness.getByText(new RegExp(`warnings ${stripState}`))).toBeVisible();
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
    if (body.coverage.length === 0) {
      await expect(
        freshness.getByText(
          /The API returned no per-provider coverage row for this region\. Coverage is UNKNOWN; no all-clear is implied\./,
        ),
      ).toBeVisible();
    }
    for (const entry of body.coverage) {
      const role = entry.national ? 'national' : 'overlay';
      await expect(
        freshness.getByText(`${entry.provider} (${role}) ${entry.status}`),
      ).toBeVisible();
    }
    if (body.gaps.length > 0) {
      await expect(
        freshness.getByText(`Coverage gaps (${body.gaps.length})`),
      ).toBeVisible();
    } else {
      await expect(freshness.getByText('No declared coverage gaps.')).toBeVisible();
    }
    for (const gap of body.gaps) {
      await expect(
        page
          .getByRole('main')
          .getByText(new RegExp(`${gap.country}\\s*\\(${gap.status}\\)`))
          .first(),
      ).toBeVisible();
    }
    const legend = page.locator('#map-layers');
    const legendItem = legend.getByTestId('legend-officialWarnings');
    // The badge is one text node inside the toggle button ("Official warnings
    // <count> <STATE>"), so match the state at the end rather than a child node.
    await expect(legendItem).toContainText(new RegExp(`${legendState}\\s*$`));
    await legendItem.hover();
    const tooltip = page.getByRole('tooltip');
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText(
      new RegExp(`${body.gaps.length} coverage gap`),
    );
    if (body.coverage_banner.trim()) {
      await expect(tooltip).toContainText(body.coverage_banner.trim());
    }
  });

  test('the workspace opens map-first with a compact legend and honest lists', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 1000 });
    await loginViaUi(page);
    await openWorkspace(page, 'SAM-AMZ');

    // Acquisition-window chips are still the filter control.
    const windowGroup = page.getByRole('group', { name: 'Acquisition window' });
    for (const label of ['Active now', 'Next 24h', 'Next 72h', 'All']) {
      await expect(windowGroup.getByRole('button', { name: new RegExp(label) })).toBeVisible();
    }
    await expect(windowGroup.getByRole('button', { name: /Active now/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    // The compact legend strip is the layer control: clicking an item toggles
    // it (aria-pressed), and no removed layer is offered.
    const legend = page.locator('#map-layers');
    for (const removed of [
      'Region geometry',
      'Monitoring points',
      'Species presence',
      'Contractor coverage',
    ]) {
      await expect(legend.getByRole('button', { name: new RegExp(removed) })).toHaveCount(0);
      await expect(legend.getByRole('checkbox', { name: new RegExp(removed) })).toHaveCount(0);
    }
    for (const label of [/Official warnings/, /Internal alerts/, /^Cases/]) {
      const item = legend.getByRole('button', { name: label });
      await expect(item).toBeVisible();
      await expect(item).toHaveAttribute('aria-pressed', 'true');
    }
    // Labels carry the shape + text + state, and the detail popup opens on
    // hover with the zone/point claim.
    await legend.getByTestId('legend-officialWarnings').hover();
    await expect(page.getByRole('tooltip')).toContainText(
      /A provider warning area is a zone/i,
    );

    // Map first, full width and most of the viewport: its top is above the
    // alerts heading, and the canvas is at least 520 px tall and ~1000 wide at
    // 1440×1000.
    const mapPanel = page.locator('#map-canvas-panel');
    const alertsHeading = page.getByRole('heading', { name: 'Impactful alerts' });
    const casesHeading = page.getByRole('heading', { name: 'Open cases' });
    const mapPanelBox = await mapPanel.boundingBox();
    const alertsHeadingBox = await alertsHeading.boundingBox();
    const casesHeadingBox = await casesHeading.boundingBox();
    expect(mapPanelBox).not.toBeNull();
    expect(alertsHeadingBox).not.toBeNull();
    expect(casesHeadingBox).not.toBeNull();
    expect(mapPanelBox!.y).toBeLessThan(alertsHeadingBox!.y);
    // Stacked lists: alerts precede cases in document order.
    expect(alertsHeadingBox!.y).toBeLessThan(casesHeadingBox!.y);

    const frameBox = await page.getByTestId('map-canvas-frame').boundingBox();
    expect(frameBox).not.toBeNull();
    expect(frameBox!.height).toBeGreaterThanOrEqual(520);
    expect(frameBox!.width).toBeGreaterThanOrEqual(1000);
    // The legend sits directly under the canvas.
    const legendBox = await legend.boundingBox();
    expect(legendBox).not.toBeNull();
    expect(legendBox!.y).toBeGreaterThan(frameBox!.y + frameBox!.height - 1);

    // D-79: the zone/point explanation is a hidden-until-opened disclosure
    // beside the map heading, not a permanent paragraph, and the page header
    // does not repeat it. Escape closes it.
    await expect(page.getByText(/Map leads with warning zones/)).toHaveCount(0);
    const mapHelp = mapPanel.getByRole('button', { name: 'About Workspace map' });
    const mapExplanation = page.getByText(/approximation, never an observed extent/);
    await expect(mapHelp).toHaveAttribute('aria-expanded', 'false');
    await expect(mapExplanation).not.toBeVisible();
    await mapHelp.click();
    await expect(mapHelp).toHaveAttribute('aria-expanded', 'true');
    await expect(mapExplanation).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(mapHelp).toHaveAttribute('aria-expanded', 'false');

    // Lens honesty: hidden counts come from the server and are never an
    // all-clear.
    const now = await api.get<WorkspacePayload>(
      `/regions/${samId}/workspace?window=now&tier=IMPACTFUL&mode=LIVE`,
    );
    expect(now.status).toBe(200);
    await expect(page.getByTestId('hidden-counts')).toContainText(
      `${now.body.hidden.advisory_count} advisory`,
    );
    await expect(page.getByTestId('hidden-counts')).toContainText(
      `${now.body.hidden.context_count} context`,
    );
    await expect(page.getByTestId('hidden-counts')).toContainText(
      `${now.body.hidden.unknown_count} unknown`,
    );

    await windowGroup.getByRole('button', { name: /Next 24h/ }).click();
    await expect(page).toHaveURL(/window=next_24h/);
    const next = await api.get<WorkspacePayload>(
      `/regions/${samId}/workspace?window=next_24h&tier=IMPACTFUL&mode=LIVE`,
    );
    await expect(windowGroup.getByRole('button', { name: /Active now/ })).toContainText(
      `(${next.body.windows.active_now})`,
    );
  });

  test('the workspace count line sits above the map and the page never scrolls sideways', async ({
    page,
  }) => {
    await loginViaUi(page);

    const active = await api.get<WorkspacePayload>(
      `/regions/${samId}/workspace?window=now&tier=IMPACTFUL&mode=LIVE`,
    );
    expect(active.status).toBe(200);

    for (const viewport of [
      { width: 390, height: 844 },
      { width: 768, height: 1024 },
    ]) {
      await page.setViewportSize(viewport);
      await openWorkspace(page, 'SAM-AMZ');

      const counts = page.getByRole('group', { name: 'Workspace counts' });
      await expect(counts).toBeVisible();
      // D-85: every number is the server value. The impactful number is the
      // selected window's `windows` count, never `impactful_alerts.length`.
      await expect(counts).toContainText('Active now');
      await expect(
        counts.getByTestId('workspace-count-impactful'),
      ).toHaveText(String(active.body.windows.active_now));
      await expect(
        counts.getByTestId('workspace-count-open-cases'),
      ).toHaveText(String(active.body.open_cases.length));
      await expect(
        counts.getByTestId('workspace-count-awaiting-approval'),
      ).toHaveText(String(active.body.awaiting_approval));
      await expect(
        counts.getByRole('link', { name: 'Work queue →' }),
      ).toHaveAttribute('href', '/r/SAM-AMZ/cases');

      // The count line is above the canvas: its bottom is above the map top.
      const countsBox = await counts.boundingBox();
      const canvasBox = await page.getByTestId('map-canvas-frame').boundingBox();
      expect(countsBox).not.toBeNull();
      expect(canvasBox).not.toBeNull();
      expect(countsBox!.y + countsBox!.height).toBeLessThanOrEqual(canvasBox!.y);

      // D-87: the workspace stops overflowing horizontally at 390 px and the
      // supported 768 px floor is clean too.
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
      ).toBe(true);
    }
  });

  test('the OWM raster overlay is server-proxied and keeps attribution', async ({ page }) => {
    const manifest = await api.get<{
      health: { configured: boolean; state: string };
      layers: string[];
      attribution: string;
    }>('/map-tiles/owm');
    expect(manifest.status).toBe(200);

    await loginViaUi(page);
    await openWorkspace(page, 'SAM-AMZ');

    // The overlay control is a compact disclosure inside the map panel.
    const overlay = page.locator('#map-overlay');
    await overlay.getByRole('button', { name: /^Weather overlay/ }).click();
    const toggle = overlay.getByRole('checkbox', { name: 'Weather raster overlay' });
    if (!manifest.body.health.configured || manifest.body.health.state === 'FAILED') {
      await expect(toggle).toBeDisabled();
      await expect(overlay.getByText('Overlay not available')).toBeVisible();
      return;
    }

    await expect(toggle).toBeEnabled();
    await expect(toggle).not.toBeChecked();
    await toggle.check();
    await expect(toggle).toBeChecked();
    await expect(overlay.getByText('FRESH', { exact: true })).toBeVisible();

    const opacity = overlay.locator('#overlay-opacity');
    await expect(opacity).toBeEnabled();
    await overlay.locator('#overlay-layer').selectOption(manifest.body.layers[1] ?? 'clouds_new');
    await expect(overlay.locator('#overlay-layer')).toHaveValue(
      manifest.body.layers[1] ?? 'clouds_new',
    );

    // Attribution is always visible, and the browser never talks to OWM.
    await expect(page.getByText(/Weather data © OpenWeather/).first()).toBeVisible();
    await expect(
      page.getByText(/OpenFreeMap © OpenMapTiles\. Data from OpenStreetMap\./),
    ).toBeVisible();

    await toggle.uncheck();
    await expect(opacity).toBeDisabled();
    // Attribution survives the toggle. Scope it to the attribution line: the
    // integration-health popover also names OpenWeatherMap when opened.
    await expect(page.getByText(/Weather data © OpenWeather/).first()).toBeVisible();
  });

  test('the list alternative mirrors the map features and obeys layer toggles', async ({
    page,
  }) => {
    await loginViaUi(page);
    await openWorkspace(page, 'SAM-AMZ');

    const workspace = await api.get<
      WorkspacePayload & {
        impactful_alerts: Array<{
          id: string;
          alert_kind: 'INTERNAL' | 'OFFICIAL';
          headline: string;
        }>;
        open_cases: Array<{ id: string; case_key: string; reference: string }>;
      }
    >(`/regions/${samId}/workspace?window=now&tier=IMPACTFUL&mode=LIVE`);
    expect(workspace.status).toBe(200);
    const internalCount = workspace.body.impactful_alerts.filter(
      (alert) => alert.alert_kind === 'INTERNAL',
    ).length;
    const officialCount = workspace.body.impactful_alerts.filter(
      (alert) => alert.alert_kind === 'OFFICIAL',
    ).length;

    await page.getByRole('button', { name: 'List', exact: true }).click();
    await expect(page.getByRole('button', { name: 'List', exact: true })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    const table = page.getByRole('table', {
      name: /Accessible list alternative for Amazon\b/,
    });
    await expect(table).toBeVisible();
    await expect(page.getByText(/Forecast horizon:\s*NOW/)).toBeVisible();

    // The list carries the same workspace records as the stacked lists and the
    // map.
    for (const alert of workspace.body.impactful_alerts) {
      await expect(
        table.getByText(alert.headline, { exact: true }).first(),
      ).toBeVisible();
    }
    for (const caseRecord of workspace.body.open_cases) {
      await expect(
        table.getByText(caseRecord.reference, { exact: true }).first(),
      ).toBeVisible();
    }

    const legend = page.locator('#map-layers');
    const internalRows = table.locator('[data-layer="internalAlerts"]');
    const officialRows = table.locator('[data-layer="officialWarnings"]');
    await expect(internalRows).toHaveCount(internalCount);
    await expect(officialRows).toHaveCount(officialCount);

    const before = await table.locator('tbody tr').count();

    // Toggling a legend item removes exactly those rows from the accessible
    // list; the strip is the control, not a checkbox panel.
    const alertsToggle = legend.getByRole('button', { name: /Internal alerts/ });
    await alertsToggle.click();
    await expect(alertsToggle).toHaveAttribute('aria-pressed', 'false');
    await expect(internalRows).toHaveCount(0);
    const afterOff = await table.locator('tbody tr').count();
    expect(afterOff).toBe(before - internalCount);

    await alertsToggle.click();
    await expect(alertsToggle).toHaveAttribute('aria-pressed', 'true');
    await expect(internalRows).toHaveCount(internalCount);
    await expect(page.getByText(/Forecast horizon:\s*NOW/)).toBeVisible();
  });
});

/**
 * T1-77 / D-95 / D-96 — the case representative point and the off-by-default
 * historical layer. This block serves contract-shaped responses through the
 * documented catch-all route technique (`role-shell.spec.ts`, `stockpile.spec.ts`)
 * instead of the live API, so it is deterministic and needs no seeded stack.
 * T1-79 executes it; T1-77 only writes it.
 */
const FIXTURE_REGION_UUID = '11111111-1111-4111-8111-111111111111';

function fixtureUser() {
  return {
    id: 'fixture-specialist',
    username: 'fixture-specialist',
    display_name: 'Fixture Specialist',
    roles: ['specialist'],
    region_ids: [FIXTURE_REGION_UUID],
    region_codes: ['SAM-AMZ'],
    permissions: [],
    effective_permissions: [],
    active: true,
  };
}

function fixtureRegion() {
  return {
    id: FIXTURE_REGION_UUID,
    code: 'SAM-AMZ',
    name: 'Amazon',
    parent_id: null,
    level: 'REGION',
    timezone: 'America/Manaus',
    active: true,
    mode: 'LIVE',
    geometry: {
      type: 'MultiPolygon',
      coordinates: [
        [
          [
            [-70, 0],
            [-60, 0],
            [-60, -10],
            [-70, -10],
            [-70, 0],
          ],
        ],
      ],
    },
    centroid: { lon: -65, lat: -5 },
    bbox: [-70, -10, -60, 0],
    geometry_note: 'Operational approximation only.',
  };
}

function fixtureCase(
  id: string,
  reference: string,
  status: 'OPEN' | 'FAILED' | 'CLOSED',
  point: { id: string; name: string; lat: number; lon: number } | null,
) {
  return {
    id,
    case_key: `CASE-${id}`,
    reference,
    status,
    region_id: FIXTURE_REGION_UUID,
    owner_id: 'fixture-specialist',
    priority_score: 50,
    priority_components: null,
    confidence: 0,
    human_severity_override: null,
    human_severity_override_raw: null,
    severity_override_reason: null,
    severity_override_by: null,
    severity_override_at: null,
    acquired_volume_m3: null,
    effort_hours: null,
    closed_at: null,
    closure_reason: null,
    outcome:
      status === 'CLOSED' ? 'SUCCESS' : status === 'FAILED' ? 'FAILED' : 'ONGOING',
    species_lines: [],
    awarded_contractor: null,
    point,
    version: 1,
    mode: 'LIVE',
  };
}

async function mockWorkspaceFixture(
  page: Page,
  requests: string[],
): Promise<void> {
  const json = (body: unknown, status = 200) => ({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  });

  await page.route('**/api/v1/**', async (route) => {
    const url = new URL(route.request().url());
    const pathname = url.pathname.replace(/^\/api\/v1/, '');
    const method = route.request().method();
    requests.push(`${method} ${pathname}${url.search}`);

    if (pathname === '/auth/refresh' && method === 'POST') {
      return route.fulfill(
        json({
          access_token: 'fixture-token',
          token_type: 'bearer',
          expires_in: 900,
          user: fixtureUser(),
        }),
      );
    }
    if (pathname === '/auth/me') return route.fulfill(json(fixtureUser()));
    if (pathname === '/regions') return route.fulfill(json([fixtureRegion()]));
    if (pathname === '/notifications') {
      return route.fulfill(
        json({ count: 0, total: 0, page: 1, page_size: 1, unread_total: 0, items: [] }),
      );
    }
    if (pathname === `/regions/${FIXTURE_REGION_UUID}/workspace`) {
      return route.fulfill(
        json({
          generated_at: '2026-12-09T10:00:00Z',
          mode: 'LIVE',
          region: { id: FIXTURE_REGION_UUID, code: 'SAM-AMZ', name: 'Amazon' },
          window: 'now',
          as_of: '2026-12-09T10:00:00Z',
          impactful_alerts: [],
          open_cases: [
            {
              id: 'case-pointed',
              case_key: 'CASE-POINTED',
              reference: 'AMZ-MAH-0001',
              title: 'Pointed case',
              status: 'OPEN',
              outcome: 'ONGOING',
              priority_score: 50,
              owner_id: 'fixture-specialist',
              acquired_volume_m3: null,
              region_id: FIXTURE_REGION_UUID,
              point: null,
            },
            {
              id: 'case-fallback',
              case_key: 'CASE-FALLBACK',
              reference: 'AMZ-UNK-0002',
              title: 'Fallback case',
              status: 'OPEN',
              outcome: 'ONGOING',
              priority_score: 40,
              owner_id: 'fixture-specialist',
              acquired_volume_m3: null,
              region_id: FIXTURE_REGION_UUID,
              point: null,
            },
          ],
          awaiting_approval: 0,
          hidden: { advisory_count: 0, context_count: 0, unknown_count: 0 },
          windows: { active_now: 0, next_24h: 0, next_72h: 0, all: 0 },
          freshness: { generated_at: '2026-12-09T10:00:00Z', providers: [] },
          stock: [],
        }),
      );
    }
    if (pathname === `/regions/${FIXTURE_REGION_UUID}/cases`) {
      const statuses = url.searchParams.getAll('status');
      if (statuses.includes('FAILED')) {
        return route.fulfill(
          json({
            region: { id: FIXTURE_REGION_UUID, code: 'SAM-AMZ', name: 'Amazon' },
            count: 1,
            items: [
              fixtureCase('case-historical', 'AMZ-MAH-0009', 'CLOSED', null),
            ],
          }),
        );
      }
      return route.fulfill(
        json({
          region: { id: FIXTURE_REGION_UUID, code: 'SAM-AMZ', name: 'Amazon' },
          count: 2,
          items: [
            fixtureCase('case-pointed', 'AMZ-MAH-0001', 'OPEN', {
              id: 'point-1',
              name: 'Manaus yard',
              lat: -3.1,
              lon: -60,
            }),
            fixtureCase('case-fallback', 'AMZ-UNK-0002', 'OPEN', null),
          ],
        }),
      );
    }
    if (pathname === `/regions/${FIXTURE_REGION_UUID}/points`) {
      return route.fulfill(
        json([
          {
            id: 'point-1',
            region_id: FIXTURE_REGION_UUID,
            name: 'Manaus yard',
            lat: -3.1,
            lon: -60,
            timezone: 'America/Manaus',
            active: true,
            provider: 'open-meteo',
            last_fetched_at: '2026-12-09T10:00:00Z',
            valid_from: '2026-12-09T10:00:00Z',
            valid_to: '2026-12-12T10:00:00Z',
            freshness: 'FRESH',
            data_state: 'PRESENT',
          },
        ]),
      );
    }
    if (pathname === `/regions/${FIXTURE_REGION_UUID}/warnings`) {
      return route.fulfill(
        json({
          region_id: FIXTURE_REGION_UUID,
          region_code: 'SAM-AMZ',
          mode: 'LIVE',
          generated_at: '2026-12-09T10:00:00Z',
          coverage_state: 'OK',
          coverage_banner: 'Coverage OK.',
          coverage: [],
          gaps: [],
          stale_after_minutes: 360,
          warnings: [],
        }),
      );
    }
    if (pathname === `/regions/${FIXTURE_REGION_UUID}/alerts`) {
      return route.fulfill(
        json({
          region_id: FIXTURE_REGION_UUID,
          region_code: 'SAM-AMZ',
          mode: 'LIVE',
          generated_at: '2026-12-09T10:00:00Z',
          count: 0,
          items: [],
        }),
      );
    }
    if (pathname === `/regions/${FIXTURE_REGION_UUID}/weather/forecast`) {
      return route.fulfill(
        json({
          region_id: FIXTURE_REGION_UUID,
          mode: 'LIVE',
          at: 'now',
          target_time: '2026-12-09T10:00:00Z',
          latest_fetched_at: null,
          data_state: 'NO_DATA',
          freshness: 'UNKNOWN',
          points: [],
        }),
      );
    }
    if (pathname === '/map-tiles/owm') {
      return route.fulfill(
        json({
          provider: 'openweathermap',
          product: 'weather-maps-1.0',
          layers: ['precipitation_new'],
          tile_url_template: '/api/v1/map-tiles/owm/{layer}/{z}/{x}/{y}.png',
          tile_size: 256,
          min_zoom: 0,
          max_zoom: 12,
          attribution: 'Weather data © OpenWeather',
          attribution_url: 'https://openweathermap.org',
          cache_ttl_seconds: 10800,
          health: {
            provider: 'openweathermap',
            product: 'weather-maps-1.0',
            state: 'OK',
            configured: true,
            layers: ['precipitation_new'],
            tile_size: 256,
            min_zoom: 0,
            max_zoom: 12,
            attribution: 'Weather data © OpenWeather',
            attribution_url: 'https://openweathermap.org',
            cache_ttl_seconds: 10800,
            last_success_at: '2026-12-09T10:00:00Z',
            last_error_at: null,
            last_error_class: null,
            last_status_code: 200,
            generated_at: '2026-12-09T10:00:00Z',
          },
        }),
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

test.describe('historical case layer and representative points (documented fixture)', () => {
  test('loads FAILED/CLOSED only on toggle and labels the centroid fallback', async ({
    page,
  }) => {
    const requests: string[] = [];
    await mockWorkspaceFixture(page, requests);
    await page.goto('/r/SAM-AMZ/workspace');
    await expect(page.getByRole('heading', { name: 'Workspace', level: 1 })).toBeVisible();

    // Off by default: no FAILED/CLOSED read is issued.
    expect(requests.some((req) => req.includes('status=FAILED'))).toBe(false);
    await page.getByRole('button', { name: 'List', exact: true }).click();
    await expect(
      page.getByText(/LOCATION UNKNOWN — centroid fallback/).first(),
    ).toBeVisible();
    await expect(
      page.getByText(/representative point Manaus yard/i).first(),
    ).toBeVisible();

    const legend = page.locator('#map-layers');
    const historical = legend.getByTestId('legend-historicalCases');
    await expect(historical).toHaveAttribute('aria-pressed', 'false');
    await historical.click();
    await expect(historical).toHaveAttribute('aria-pressed', 'true');

    const historicalReads = requests.filter((req) => req.includes('status=FAILED'));
    expect(historicalReads).toHaveLength(1);
    expect(historicalReads[0]).toContain('status=FAILED');
    expect(historicalReads[0]).toContain('status=CLOSED');
    expect(historicalReads[0]).toContain('mode=LIVE');
    await expect(legend.getByTestId('legend-count-historicalCases')).toHaveText('1');

    // The list follows the toggle and labels the historical row explicitly.
    const historicalRows = page.locator('[data-layer="historicalCases"]');
    await expect(historicalRows).toHaveCount(1);
    await expect(historicalRows.first()).toContainText('Historical — failed / closed');
    await expect(page.locator('[data-layer="cases"]')).toHaveCount(2);

    // The historical popup shows stored status and derived outcome.
    await page.getByRole('button', { name: 'Locate AMZ-MAH-0009 on map' }).click();
    const inspector = page.getByRole('region', { name: 'Selected feature inspector' });
    await expect(inspector).toBeVisible();
    await expect(inspector.getByText('Historical — failed / closed')).toBeVisible();
    await expect(inspector.getByText(/stored status CLOSED/)).toBeVisible();
    await expect(inspector.getByText(/derived outcome SUCCESS/)).toBeVisible();

    // Locate opens the inspector AND switches the workspace back to the map
    // view (`showMap: true`), which unmounts the accessible list. Reopen the
    // list before asserting rows again; it must stay open for the rest of the
    // test so the historical toggle and the active rows are observed together.
    const listToggle = page.getByRole('button', { name: 'List', exact: true });
    await listToggle.click();
    await expect(listToggle).toHaveAttribute('aria-pressed', 'true');

    // Toggling off removes the historical rows and sends no extra read; the
    // active case rows must survive the historical layer going away.
    const readsBeforeOff = requests.filter((req) => req.includes('status=FAILED')).length;
    await historical.click();
    await expect(historical).toHaveAttribute('aria-pressed', 'false');
    await expect(page.locator('[data-layer="historicalCases"]')).toHaveCount(0);
    await expect(page.locator('[data-layer="cases"]')).toHaveCount(2);
    expect(requests.filter((req) => req.includes('status=FAILED')).length).toBe(
      readsBeforeOff,
    );
    await expect(page.getByTestId('historical-rows-note')).toHaveCount(0);

    // Toggling on again is a new explicit read (no stale cache) and the rows
    // return; the active rows are still there.
    await historical.click();
    await expect(historical).toHaveAttribute('aria-pressed', 'true');
    await expect
      .poll(() => requests.filter((req) => req.includes('status=FAILED')).length)
      .toBe(readsBeforeOff + 1);
    await expect(page.locator('[data-layer="historicalCases"]')).toHaveCount(1);
    await expect(page.locator('[data-layer="cases"]')).toHaveCount(2);
  });
});
