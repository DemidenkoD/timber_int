import { mkdirSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { expect, test } from '@playwright/test';
import {
  DemoApi,
  adminCredentials,
  loginViaUi,
  signOutViaUi,
  specialistCredentials,
  type Credentials,
  type RegionRecord,
} from './lib/auth';
import { DemoDirector, installSubtitleOverlay } from './lib/subtitle';

interface WorkspaceAlert {
  id: string;
  alert_kind: 'INTERNAL' | 'OFFICIAL';
  impact_tier: string;
  headline: string;
  geometry_type: string | null;
}

interface WorkspacePayload {
  impactful_alerts: WorkspaceAlert[];
  open_cases: Array<{ id: string; reference: string; status: string }>;
  windows: { active_now: number; next_24h: number; next_72h: number; all: number };
}

interface AlertDetailPayload {
  alert: {
    id: string;
    headline: string;
    impact: {
      linked_case: { id: string; reference: string; status: string } | null;
      candidate_species: Array<{ species_id: string; scientific_name: string }>;
    };
  };
}

interface StockpileRow {
  id: string;
  species: { id: string; code: string; scientific_name: string; common_name: string | null };
  desired_m3: number;
  in_stock_m3: number;
  on_the_road_m3: number;
  potential_m3: number;
  to_acquire_m3: number;
}

interface StockpileListPayload {
  items: StockpileRow[];
}

interface RegionSpeciesPayload {
  items: Array<{ id: string; scientific_name: string; common_names?: string[] }>;
}

interface CaseQueueItem {
  id: string;
  reference: string;
  status: string;
  title?: string;
}

interface CaseDetailPayload {
  id: string;
  reference: string;
  status: string;
  version: number;
  species_lines: Array<{
    id: string;
    species: { id: string; scientific_name: string };
    expected_volume_m3: number | null;
  }>;
}

interface DemoPlan {
  alertRegion: RegionRecord;
  alertUseAllWindow: boolean;
  alertUseShowAll: boolean;
  preferredSpecies: { id: string; scientific_name: string; stockRowId: string };
  specialistCreds: Credentials | null;
  adminCreds: Credentials;
  transportCase: {
    region: RegionRecord;
    id: string;
    reference: string;
    closeVolume: number;
    lineCount: number;
    species: { id: string; scientific_name: string; stockRowId: string };
  };
}

const PREFERRED_SPECIES_BY_REGION: Record<string, string> = {
  'SAM-AMZ': 'Swietenia macrophylla',
  'SEA-ISL': 'Intsia bijuga',
  'LAT-GULF': 'Cedrela odorata',
  'IND-WGH': 'Tectona grandis',
  'CHN-YUN': 'Phoebe zhennan',
};

async function discoverDemoPlan(api: DemoApi): Promise<DemoPlan> {
  const adminCreds = adminCredentials();
  const regions = await api.regions('LIVE');
  const stockpiles = await api.get<StockpileListPayload>('/stockpiles?mode=LIVE');
  const stockBySpeciesId = new Map(stockpiles.items.map((row) => [row.species.id, row]));

  let alertRegion: RegionRecord | null = null;
  let alertUseAllWindow = false;
  let alertUseShowAll = false;

  // Prefer SAM-AMZ or SEA-ISL if they have active impactful alerts (polygon/zone visuals),
  // otherwise pick the first region with impactful or advisory alerts.
  const orderedRegions = [...regions].sort((a, b) => {
    const rank = (code: string) => (code === 'SAM-AMZ' ? 0 : code === 'SEA-ISL' ? 1 : 2);
    return rank(a.code) - rank(b.code);
  });

  for (const reg of orderedRegions) {
    const nowImp = await api.get<WorkspacePayload>(
      `/regions/${reg.id}/workspace?window=now&tier=IMPACTFUL&mode=LIVE`,
    );
    if (nowImp.impactful_alerts.length > 0) {
      alertRegion = reg;
      break;
    }
  }

  if (!alertRegion) {
    for (const reg of orderedRegions) {
      const allImp = await api.get<WorkspacePayload>(
        `/regions/${reg.id}/workspace?window=all&tier=IMPACTFUL&mode=LIVE`,
      );
      if (allImp.impactful_alerts.length > 0) {
        alertRegion = reg;
        alertUseAllWindow = true;
        break;
      }
    }
  }

  if (!alertRegion) {
    for (const reg of orderedRegions) {
      const allTier = await api.get<WorkspacePayload>(
        `/regions/${reg.id}/workspace?window=all&tier=ALL&mode=LIVE`,
      );
      if (allTier.impactful_alerts.length > 0) {
        alertRegion = reg;
        alertUseAllWindow = true;
        alertUseShowAll = true;
        break;
      }
    }
  }

  if (!alertRegion) {
    alertRegion = orderedRegions[0]!;
  }

  // Pick a region species that also appears on the Global Stockpile table.
  const regSpecies = await api.get<RegionSpeciesPayload>(
    `/regions/${alertRegion.id}/species?page_size=100`,
  );
  const preferredName = PREFERRED_SPECIES_BY_REGION[alertRegion.code];
  const matchedSpecies =
    regSpecies.items.find(
      (sp) => sp.scientific_name === preferredName && stockBySpeciesId.has(sp.id),
    ) ?? regSpecies.items.find((sp) => stockBySpeciesId.has(sp.id));
  if (!matchedSpecies) {
    throw new Error(`No stockpile-tracked species found in region ${alertRegion.code}.`);
  }
  const preferredStockRow = stockBySpeciesId.get(matchedSpecies.id)!;

  // Find an existing IN_TRANSPORT case with a stockpile-tracked species to close in Chapter 6.
  let transportCase: DemoPlan['transportCase'] | null = null;
  for (const reg of regions) {
    const queue = await api.get<{ items: CaseQueueItem[] }>(
      `/regions/${reg.id}/cases?mode=LIVE&status=IN_TRANSPORT`,
    );
    for (const item of queue.items) {
      const detail = await api.get<CaseDetailPayload>(`/cases/${item.id}?mode=LIVE`);
      const firstLine = detail.species_lines[0];
      if (!firstLine) continue;
      const stockRow = stockBySpeciesId.get(firstLine.species.id);
      if (!stockRow) continue;
      transportCase = {
        region: reg,
        id: detail.id,
        reference: detail.reference,
        closeVolume: firstLine.expected_volume_m3 && firstLine.expected_volume_m3 > 0 ? firstLine.expected_volume_m3 : 5,
        lineCount: detail.species_lines.length,
        species: {
          id: firstLine.species.id,
          scientific_name: firstLine.species.scientific_name,
          stockRowId: stockRow.id,
        },
      };
      break;
    }
    if (transportCase) break;
  }

  if (!transportCase) {
    throw new Error(
      'No LIVE IN_TRANSPORT case found. Run "./app.sh seed reset" before recording the demo.',
    );
  }

  // If the alert region happens to also have an unlinked alert under ALL, keep note of it;
  // otherwise we still click an alert on the map and use the workspace Create case button.
  return {
    alertRegion,
    alertUseAllWindow,
    alertUseShowAll,
    preferredSpecies: {
      id: matchedSpecies.id,
      scientific_name: matchedSpecies.scientific_name,
      stockRowId: preferredStockRow.id,
    },
    specialistCreds: specialistCredentials(alertRegion.code),
    adminCreds,
    transportCase,
  };
}

test('Timber Intelligence Platform — full end-to-end demo', async ({ browser, baseURL }) => {
  const api = await DemoApi.open();
  let plan: DemoPlan;
  try {
    plan = await discoverDemoPlan(api);
  } finally {
    await api.close();
  }

  const rawVideoDir = path.join(os.tmpdir(), 'timber-demo-video');
  mkdirSync(rawVideoDir, { recursive: true });

  const context = await browser.newContext({
    baseURL,
    viewport: { width: 1280, height: 720 },
    recordVideo: { dir: rawVideoDir, size: { width: 1280, height: 720 } },
  });
  const page = await context.newPage();
  const director = new DemoDirector(page);
  await installSubtitleOverlay(page);

  const actorCreds = plan.specialistCreds ?? plan.adminCreds;
  const usingSpecialist = plan.specialistCreds !== null;
  const newCaseVolume = 12;
  let createdCaseId = '';
  let createdCaseRef = '';

  try {
    // -------------------------------------------------------------------------
    // Chapter 1: Sign in & Regional Map Workspace (View Alarms)
    // -------------------------------------------------------------------------
    const ch1 = '1 / 6 · Map & Weather Alarms';
    await page.goto('/login');
    await director.say(
      ch1,
      'Timber Intelligence Platform — deterministic weather alerts and lawful timber acquisition.',
      3000,
    );

    await director.show(
      ch1,
      usingSpecialist
        ? `Signing in as the ${plan.alertRegion.name} Regional Specialist.`
        : 'Signing in as an acquisition operator.',
    );
    await loginViaUi(page, actorCreds);

    await page.waitForURL(new RegExp(`/r/${plan.alertRegion.code}/workspace`));
    await director.rehydrate();
    await expect(page.getByTestId('map-canvas-frame')).toBeVisible();
    await expect(page.getByRole('group', { name: 'Workspace counts' })).toBeVisible();
    await page.waitForTimeout(1600);

    await director.say(
      ch1,
      `The ${plan.alertRegion.name} map displays official warning zones, internal weather alerts, and active cases.`,
      3600,
    );

    if (plan.alertUseAllWindow) {
      await page
        .getByRole('group', { name: 'Acquisition window' })
        .getByRole('button', { name: /^All\b/ })
        .click();
      await page.waitForTimeout(700);
    }
    if (plan.alertUseShowAll) {
      await page
        .locator('section[aria-label="Acquisition window and impact lens"]')
        .getByRole('button', { name: 'Show all' })
        .click();
      await page.waitForTimeout(700);
    }

    const alertsSection = page.getByTestId('workspace-alerts-section');
    const firstAlertBtn = alertsSection.locator('ul li button').first();
    await expect(firstAlertBtn).toBeVisible();

    await director.scrollTo(alertsSection);
    await director.show(
      ch1,
      'Selecting an active storm warning zooms the map and opens its full impact assessment.',
    );
    await director.highlight(firstAlertBtn, 1100);
    await firstAlertBtn.click();

    const inspector = page.locator('#map-feature-inspector');
    await expect(inspector).toBeVisible();
    await expect(inspector.getByTestId('alert-detail-body')).toBeVisible({ timeout: 15_000 });
    await page.waitForTimeout(900);
    await director.scrollTo(inspector);
    await director.highlight(inspector, 1200);
    await director.say(
      ch1,
      'The inspector pairs warning geometry with candidate timber species and global stockpile targets.',
      3800,
    );

    // -------------------------------------------------------------------------
    // Chapter 2: Create a New Acquisition Case
    // -------------------------------------------------------------------------
    const ch2 = '2 / 6 · Create Case';
    const inspectorCreateBtn = inspector.getByRole('button', { name: 'Create case', exact: true });
    const acqBar = page.locator('section[aria-label="Acquisition window and impact lens"]');
    const barCreateBtn = acqBar.getByRole('button', { name: 'Create case', exact: true });

    if ((await inspectorCreateBtn.count()) > 0 && (await inspectorCreateBtn.isEnabled())) {
      await director.scrollTo(inspectorCreateBtn);
      await director.show(ch2, 'Opening Create case directly from the selected warning.');
      await director.highlight(inspectorCreateBtn, 1200);
      await page.waitForTimeout(700);
      await inspectorCreateBtn.click();
    } else {
      await director.scrollTo(acqBar);
      await director.show(
        ch2,
        'Opening Create case from the regional acquisition bar to launch a new salvage case.',
      );
      await director.highlight(barCreateBtn, 1200);
      await page.waitForTimeout(700);
      await barCreateBtn.click();
    }

    const createDialog = page.getByRole('dialog');
    await expect(createDialog).toBeVisible();
    await expect(
      createDialog.getByRole('heading', { name: 'Create a multi-species case' }),
    ).toBeVisible();

    // Keep the dialog clean: if multiple lines were prefilled from an alert, trim to 1 line.
    const removeButtons = createDialog.getByRole('button', { name: 'Remove line' });
    while ((await removeButtons.count()) > 0) {
      await removeButtons.last().click();
    }

    await director.show(
      ch2,
      `Adding ${plan.preferredSpecies.scientific_name} (${newCaseVolume} m³ expected) and a clear acquisition reason.`,
    );
    await createDialog
      .getByLabel('Species for line 1')
      .selectOption(plan.preferredSpecies.id);
    await director.typeSmooth(
      createDialog.getByLabel('Expected volume for line 1'),
      String(newCaseVolume),
      35,
    );
    await director.typeSmooth(
      createDialog.locator('#create-case-reason'),
      'Weather alert overlaps target stand; initiating lawful salvage outreach.',
      16,
    );
    await page.waitForTimeout(1100);

    const submitCreateBtn = createDialog.getByRole('button', { name: 'Create case', exact: true });
    await expect(submitCreateBtn).toBeEnabled();
    await submitCreateBtn.click();

    const openCreatedLink = createDialog.getByRole('link', { name: 'Open case' });
    await expect(openCreatedLink).toBeVisible({ timeout: 15_000 });
    const href = await openCreatedLink.getAttribute('href');
    const createdText = (await createDialog.locator('[role="status"]').first().innerText()).trim();
    const refMatch = /Case\s+([A-Z0-9-]+)\s+created/.exec(createdText);
    createdCaseRef = refMatch?.[1] ?? 'new case';
    const idMatch = /\/cases\/([^/?]+)/.exec(href ?? '');
    createdCaseId = decodeURIComponent(idMatch?.[1] ?? '');
    expect(createdCaseId.length).toBeGreaterThan(0);

    await director.say(
      ch2,
      `Case ${createdCaseRef} is created in OPEN status. Opening the case workspace.`,
      2800,
    );
    await openCreatedLink.click();

    await page.waitForURL(new RegExp(`/r/${plan.alertRegion.code}/cases/`));
    await director.rehydrate();
    await expect(page.locator('#case-summary')).toBeVisible();
    await page.waitForTimeout(900);

    // -------------------------------------------------------------------------
    // Chapter 3: Assign Contractor & Log Outreach
    // -------------------------------------------------------------------------
    const ch3 = '3 / 6 · Assign Contractor';
    await director.say(
      ch3,
      'Case detail brings together priority scoring, species lines, contractor matching, and compliance.',
      3400,
    );

    const shortlistPanel = page.locator('#case-shortlist');
    await director.scrollTo(shortlistPanel);
    await expect(shortlistPanel).toBeVisible();
    await director.highlight(shortlistPanel, 1200);
    await director.say(
      ch3,
      'The deterministic shortlist ranks approved regional contractors and explains any exclusions.',
      3400,
    );

    const awardPanel = page.locator('#case-award');
    await director.scrollTo(awardPanel);
    const awardSelect = awardPanel.locator('#awarded-contractor');
    await expect(awardSelect).toBeVisible();
    const approvedContractor = await awardSelect
      .locator('option')
      .evaluateAll((opts) => {
        const candidates = opts
          .map((o) => ({ value: (o as HTMLOptionElement).value, label: o.textContent ?? '' }))
          .filter((o) => o.value.length > 0);
        return (
          candidates.find((c) => c.label.includes('APPROVED')) ??
          candidates[0] ??
          null
        );
      });
    expect(approvedContractor).not.toBeNull();

    await director.show(ch3, `Assigning approved contractor ${approvedContractor!.label.split(' · ')[0]}.`);
    await awardSelect.selectOption(approvedContractor!.value);
    await page.waitForTimeout(500);
    await awardPanel.getByRole('button', { name: 'Set award', exact: true }).click();
    await expect(awardPanel.getByTestId('award-returned')).toBeVisible({ timeout: 15_000 });
    await director.highlight(awardPanel, 1100);
    await page.waitForTimeout(1200);

    const commPanel = page.locator('#case-communications');
    await director.scrollTo(commPanel);
    await director.show(
      ch3,
      'Logging contractor outreach — the server requires contact evidence before moving to IN_PROGRESS.',
    );
    await director.typeSmooth(
      commPanel.getByLabel('Summary (required)'),
      'Confirmed salvage capacity, crew availability, and draft permits with contractor.',
      15,
    );
    await commPanel
      .getByLabel('Pick contractor for communication')
      .selectOption(approvedContractor!.value);
    await page.waitForTimeout(450);
    await commPanel.getByRole('button', { name: 'Log communication', exact: true }).click();
    await expect(commPanel.getByText(/Communication .* recorded\./)).toBeVisible({
      timeout: 15_000,
    });
    await page.waitForTimeout(1600);

    // -------------------------------------------------------------------------
    // Chapter 4: Compliance Checklist & Move to IN_PROGRESS
    // -------------------------------------------------------------------------
    const ch4 = '4 / 6 · Compliance & Progress';
    const compliancePanel = page.locator('#case-compliance');
    await director.scrollTo(compliancePanel);
    await director.say(
      ch4,
      'Compliance is a hard gate: all core evidence items must pass before transport is allowed.',
      2600,
    );
    await compliancePanel.locator('#checklist-OWNERSHIP-status').selectOption('VALID');
    await compliancePanel.locator('#checklist-ORIGIN_TRACEABILITY-status').selectOption('VALID');
    await compliancePanel.locator('#checklist-SPECIES_IDENTIFICATION-status').selectOption('VALID');
    await page.waitForTimeout(500);
    await compliancePanel.getByRole('button', { name: 'Submit checklist', exact: true }).click();
    await expect(compliancePanel.getByText('PASSED', { exact: true }).first()).toBeVisible({
      timeout: 15_000,
    });
    await director.highlight(compliancePanel, 1200);
    await director.say(
      ch4,
      'The server computed PASSED on the core compliance checklist.',
      2600,
    );

    const transitionPanel = page.locator('#case-transition');
    await director.scrollTo(transitionPanel);
    await director.show(ch4, 'Advancing the case from OPEN to IN_PROGRESS.');
    await transitionPanel.locator('#transition-target').selectOption('IN_PROGRESS');
    await page.waitForTimeout(450);
    await transitionPanel.getByRole('button', { name: 'Apply transition', exact: true }).click();
    await expect(
      transitionPanel.getByText(/The server accepted OPEN → IN_PROGRESS/),
    ).toBeVisible({ timeout: 15_000 });
    await page.waitForTimeout(1000);

    if (usingSpecialist) {
      await director.highlight(transitionPanel, 1100);
      await director.say(
        ch4,
        'Segregation of duties: the case owner cannot confirm transport — an independent manager must approve.',
        3800,
      );

      // -----------------------------------------------------------------------
      // Chapter 5: Manager Signs In & Moves Case to IN_TRANSPORT
      // -----------------------------------------------------------------------
      const ch5 = '5 / 6 · Transport Confirmation';
      await director.show(ch5, 'Signing in as an independent Acquisition Manager to confirm transport.');
      await signOutViaUi(page);
      await director.rehydrate();
      await loginViaUi(page, plan.adminCreds);
      await page.goto(`/r/${plan.alertRegion.code}/cases/${encodeURIComponent(createdCaseId)}`);
      await director.rehydrate();
      await expect(page.locator('#case-summary')).toBeVisible();
      await page.waitForTimeout(800);
    }

    const ch5 = '5 / 6 · Transport Confirmation';
    const mgrTransition = page.locator('#case-transition');
    await director.scrollTo(mgrTransition);
    await mgrTransition.locator('#transition-target').selectOption('IN_TRANSPORT');
    await director.show(
      ch5,
      'Recording purchase-order confirmation and moving the case to IN_TRANSPORT.',
    );
    await director.typeSmooth(
      mgrTransition.locator('#transition-reason'),
      'Compliance passed and PO confirmed; authorizing timber transport.',
      16,
    );
    await director.typeSmooth(
      mgrTransition.getByLabel('Confirmation reference (required)'),
      'PO-DEMO-2026-01',
      25,
    );
    await mgrTransition.getByLabel('Confirmed on (required)').fill('2026-12-10');
    await page.waitForTimeout(700);
    await mgrTransition.getByRole('button', { name: 'Apply transition', exact: true }).click();
    await expect(
      mgrTransition.getByText(/The server accepted IN_PROGRESS → IN_TRANSPORT/),
    ).toBeVisible({ timeout: 15_000 });
    await director.highlight(mgrTransition, 1200);
    await director.say(
      ch5,
      `Case ${createdCaseRef} is now IN_TRANSPORT — ${newCaseVolume} m³ is counted as On the road globally.`,
      3400,
    );

    // -------------------------------------------------------------------------
    // Chapter 6: Move Another Case from IN_TRANSPORT to CLOSED (Finished)
    // -------------------------------------------------------------------------
    const ch6 = '6 / 6 · Close & Global Stockpile';
    const targetRegionTab = page
      .getByRole('tablist', { name: 'Destinations' })
      .getByRole('tab', { name: new RegExp(plan.transportCase.region.code) });
    await director.show(
      ch6,
      `Switching to ${plan.transportCase.region.name} to close an incoming IN_TRANSPORT shipment.`,
    );
    await targetRegionTab.click();
    await page.waitForURL(new RegExp(`/r/${plan.transportCase.region.code}/cases`));
    await director.rehydrate();
    await page.waitForTimeout(900);

    const caseLink = page
      .getByRole('region', { name: 'Case queue table' })
      .getByRole('link', { name: plan.transportCase.reference, exact: true });
    await expect(caseLink).toBeVisible({ timeout: 15_000 });
    await director.scrollTo(caseLink);
    await director.highlight(caseLink, 1000);
    await director.say(
      ch6,
      `Opening active transport case ${plan.transportCase.reference} (${plan.transportCase.species.scientific_name}).`,
      2800,
    );
    await caseLink.click();

    await page.waitForURL(new RegExp(`/r/${plan.transportCase.region.code}/cases/`));
    await director.rehydrate();
    const closeTransition = page.locator('#case-transition');
    await expect(closeTransition.getByRole('form', { name: 'Case transition' })).toBeVisible({
      timeout: 15_000,
    });
    await director.scrollTo(closeTransition);

    await director.show(
      ch6,
      `Recording ${plan.transportCase.closeVolume} m³ received and closing the case as finished.`,
    );
    await director.typeSmooth(
      closeTransition.locator('#transition-reason'),
      'Timber shipment delivered at yard; volume verified on receipt.',
      16,
    );
    await director.typeSmooth(
      closeTransition.getByLabel(/Acquired volume/),
      String(plan.transportCase.closeVolume),
      30,
    );
    await director.typeSmooth(closeTransition.getByLabel(/Effort/), '14', 30);
    await closeTransition
      .getByLabel('Close line 1 acquired volume')
      .fill(String(plan.transportCase.closeVolume));
    for (let idx = 1; idx < plan.transportCase.lineCount; idx += 1) {
      await closeTransition
        .getByLabel(`Close line ${idx + 1} acquired volume`)
        .fill('0');
    }
    await page.waitForTimeout(700);
    await closeTransition.getByRole('button', { name: 'Apply transition', exact: true }).click();
    await expect(closeTransition.getByText('Terminal case — read-only')).toBeVisible({
      timeout: 15_000,
    });

    const summaryPanel = page.locator('#case-summary');
    await director.scrollTo(summaryPanel);
    await director.highlight(summaryPanel, 1200);
    await director.say(
      ch6,
      `Case ${plan.transportCase.reference} is now CLOSED with SUCCESS outcome and immutable audit history.`,
      3400,
    );

    // -------------------------------------------------------------------------
    // Chapter 7: Global Stockpile Tracking & Change Log
    // -------------------------------------------------------------------------
    await director.show(
      ch6,
      'Opening Global reporting to verify how both cases updated the live Global Stockpile.',
    );
    await page
      .getByRole('tablist', { name: 'Destinations' })
      .getByRole('tab', { name: /Global/ })
      .click();
    await page.waitForURL(/\/global\/overview/);
    await director.rehydrate();
    await page.waitForTimeout(1600);

    await page.locator('#global-section-stockpile').click();
    await page.waitForURL(/\/global\/stockpile/);
    await director.rehydrate();
    const stockTable = page.getByRole('table', { name: 'Global stockpile' });
    await expect(stockTable).toBeVisible({ timeout: 15_000 });
    await page.waitForTimeout(800);

    await director.say(
      ch6,
      'Global stockpile tracks Desired, In stock, On the road, Potential, and remaining To acquire volume.',
      3800,
    );

    const newCaseRow = stockTable.getByTestId(
      `stockpile-row-${plan.preferredSpecies.stockRowId}`,
    );
    await director.scrollTo(newCaseRow);
    const onRoadValue = (await newCaseRow.locator('td').nth(2).innerText()).trim();
    await director.highlight(newCaseRow, 1300);
    await director.say(
      ch6,
      `${plan.preferredSpecies.scientific_name} now reflects ${onRoadValue} On the road from confirmed transport cases.`,
      3500,
    );

    const closedCaseRow = stockTable.getByTestId(
      `stockpile-row-${plan.transportCase.species.stockRowId}`,
    );
    await director.scrollTo(closedCaseRow);
    const inStockValue = (await closedCaseRow.locator('td').nth(1).innerText()).trim();
    await director.highlight(closedCaseRow, 1300);
    await director.say(
      ch6,
      `${plan.transportCase.species.scientific_name} moved from On the road into In stock (${inStockValue}) upon closure.`,
      3600,
    );

    const detailBtn = closedCaseRow.getByRole('button', {
      name: new RegExp(`Open stock details for ${plan.transportCase.species.scientific_name}`),
    });
    await detailBtn.click();
    const stockDialog = page.getByRole('dialog');
    await expect(stockDialog).toBeVisible();
    await director.say(
      ch6,
      'Managers can inspect movement history and record audited production consumption per species.',
      3400,
    );
    await stockDialog.getByRole('button', { name: 'Close stock detail' }).click();
    await expect(stockDialog).toHaveCount(0);

    const changeLogFooter = page.getByTestId('section-change-log-stockpile');
    await director.scrollTo(changeLogFooter);
    await changeLogFooter.getByRole('button', { name: 'Change log', exact: true }).click();
    const changeLogPanel = page.getByTestId('change-log-panel');
    await expect(changeLogPanel).toBeVisible();
    await director.say(
      ch6,
      'Every stockpile and case action is recorded in the read-only global change log.',
      3200,
    );
    await changeLogPanel.getByRole('button', { name: 'Close change log' }).click();
    await expect(changeLogPanel).toHaveCount(0);

    await director.say(
      'Demo Complete',
      'End-to-end flow complete: alarms, case creation, contractor award, transport, closure, and global stockpile.',
      3200,
    );
    await director.clear();
  } finally {
    director.writeSrt(path.join(__dirname, 'timber-platform-demo.srt'));
    const video = page.video();
    await page.close().catch(() => undefined);
    await context.close().catch(() => undefined);
    if (video) {
      await video.saveAs(path.join(__dirname, '.raw-demo.webm'));
    }
  }
});
