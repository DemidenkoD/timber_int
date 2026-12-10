import { expect, test, type Locator, type Page } from '@playwright/test';
import { StackApi, loginViaUi, type Region } from './support/stack';

/**
 * AC-24 / AC-26 / AC-30 / AC-32 — region-scoped case queue, the five-state
 * lifecycle, the server's refusal paths and the global change log.
 *
 * The default suite is read-only: no transition is applied to seeded LIVE demo
 * data. Refusals are exercised with requests the server must reject (stale
 * version, illegal edge) and the case is re-read afterwards to prove nothing
 * changed. The three deliberate success paths live in the `E2E_MUTATE=1`
 * describe at the bottom; they walk the lifecycle edges the v0.3 seed makes
 * closable (T1-72: 2 IN_PROGRESS with a PASSED review, 2 IN_TRANSPORT, 2 CLOSED)
 * and are skipped by default.
 *
 * Every expected value is read from the API first. No region, case or count is
 * pinned to a fixture row: the seed redistributes cases across regions.
 */
type CaseStatus = 'OPEN' | 'IN_PROGRESS' | 'IN_TRANSPORT' | 'FAILED' | 'CLOSED';

interface QueueItem {
  id: string;
  case_key?: string;
  reference: string;
  status: CaseStatus;
  version: number;
  priority_score: number;
  owner_id: string | null;
}

interface QueuePayload {
  count: number;
  items: QueueItem[];
}

interface SpeciesLine {
  id: string;
  species: { id: string; scientific_name: string };
  expected_volume_m3: number | null;
  acquired_volume_m3: number | null;
}

interface DetailPayload extends QueueItem {
  region_id: string;
  mode: string;
  acquired_volume_m3: number | null;
  effort_hours: number | null;
  closure_reason: string | null;
  outcome: 'ONGOING' | 'SUCCESS' | 'FAILED';
  confirmation_reference: string | null;
  confirmed_at: string | null;
  compliance_reviews: unknown[];
  compliance_checklist: { version: string; core: unknown[]; advisory: unknown[] };
  species_lines: SpeciesLine[];
  communications: Array<{ contractor_id: string | null }>;
}

/** The four edges of the D-91 five-state matrix, as option values. */
const MATRIX: Record<CaseStatus, CaseStatus[]> = {
  OPEN: ['IN_PROGRESS'],
  IN_PROGRESS: ['IN_TRANSPORT', 'FAILED'],
  IN_TRANSPORT: ['CLOSED'],
  FAILED: [],
  CLOSED: [],
};

/**
 * One target the matrix does not allow from this state. The server must answer
 * `409 ILLEGAL_TRANSITION` without touching the row.
 */
const ILLEGAL_TARGET: Record<CaseStatus, CaseStatus> = {
  OPEN: 'CLOSED',
  IN_PROGRESS: 'CLOSED',
  IN_TRANSPORT: 'OPEN',
  FAILED: 'OPEN',
  CLOSED: 'OPEN',
};

/** The queue's default outcome switch sends `ongoing`; compare like-for-like. */
async function queue(
  api: StackApi,
  regionId: string,
  query = '',
): Promise<QueuePayload> {
  const separator = query ? `&${query}` : '';
  const { status, body } = await api.get<QueuePayload>(
    `/regions/${regionId}/cases?mode=LIVE&sort=priority_desc&outcome_group=ongoing${separator}`,
  );
  expect(status, `case queue ${query || '(no filters)'}`).toBe(200);
  return body;
}

/** Every status, including terminal rows the default `ongoing` group hides. */
async function allCases(
  api: StackApi,
  regionId: string,
  query = '',
): Promise<QueuePayload> {
  const separator = query ? `&${query}` : '';
  const { status, body } = await api.get<QueuePayload>(
    `/regions/${regionId}/cases?mode=LIVE&sort=priority_desc${separator}`,
  );
  expect(status, `case list ${query || '(no filters)'}`).toBe(200);
  return body;
}

async function detail(api: StackApi, caseId: string): Promise<DetailPayload> {
  const { status, body } = await api.get<DetailPayload>(`/cases/${caseId}?mode=LIVE`);
  expect(status, `case detail ${caseId}`).toBe(200);
  return body;
}

/**
 * The first case in the given status across the caller's LIVE regions.
 * Throws rather than skipping: a missing status is a seed-contract failure the
 * follow-up must see, except in the mutate legs where a consumed seed is
 * expected on a second run.
 */
async function findCase(
  api: StackApi,
  target: CaseStatus,
): Promise<{ region: Region; item: QueueItem } | null> {
  for (const region of await api.regions('LIVE')) {
    const listed = await allCases(api, region.id, `status=${target}`);
    const item = listed.items.find((row) => row.status === target);
    if (item) return { region, item };
  }
  return null;
}

async function requireCase(
  api: StackApi,
  target: CaseStatus,
): Promise<{ region: Region; item: QueueItem }> {
  const found = await findCase(api, target);
  expect(
    found,
    `the LIVE seed must carry at least one ${target} case (T1-72 seed contract)`,
  ).not.toBeNull();
  return found as { region: Region; item: QueueItem };
}

/** The region with the most rows in the queue's default `ongoing` group. */
async function busiestRegion(
  api: StackApi,
): Promise<{ region: Region; payload: QueuePayload }> {
  let best: { region: Region; payload: QueuePayload } | null = null;
  for (const region of await api.regions('LIVE')) {
    const payload = await queue(api, region.id);
    if (best === null || payload.items.length > best.payload.items.length) {
      best = { region, payload };
    }
  }
  expect(best, 'the seed must expose at least one LIVE region').not.toBeNull();
  return best as { region: Region; payload: QueuePayload };
}

async function openQueue(page: Page, code: string): Promise<void> {
  await page.goto(`/r/${code}/cases`);
  await expect(page.getByRole('heading', { name: 'Case work queue', level: 1 })).toBeVisible();
}

function queueRows(page: Page) {
  return page
    .getByRole('region', { name: 'Case queue table' })
    .locator('tbody tr');
}

async function optionValues(page: Page): Promise<string[]> {
  const select = page.getByRole('form', { name: 'Case transition' }).locator('select').first();
  return select
    .locator('option')
    .evaluateAll((nodes) => nodes.map((node) => (node as HTMLOptionElement).value));
}

/**
 * Open a case detail and wait until its transition control reflects the state
 * the API reported. The detail read is asynchronous, so reading the options
 * immediately after `goto` can see the still-loading page (an empty select).
 * The version line is the PageHeader description (T1-84) and is the cheapest
 * proof that the detail payload arrived; the option poll then proves the matrix
 * rows for that state, so no leg depends on mount timing.
 */
async function openCaseForTransition(
  page: Page,
  regionCode: string,
  caseId: string,
  version: number,
  expected: CaseStatus[],
): Promise<Locator> {
  await page.goto(`/r/${regionCode}/cases/${caseId}`);
  await expect(page.getByText(`Version ${version}.`, { exact: true })).toBeVisible();
  const transition = page.getByRole('form', { name: 'Case transition' });
  await expect(transition).toBeVisible();
  await expect.poll(() => optionValues(page)).toEqual(expected);
  return transition;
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
    const { region, payload: everything } = await busiestRegion(api);
    expect(everything.count).toBeGreaterThan(0);
    const scores = everything.items.map((item) => item.priority_score);
    expect(
      scores.every((score) => Number.isFinite(score)),
      'the queue publishes a deterministic priority score per row',
    ).toBe(true);

    await loginViaUi(page);
    await openQueue(page, region.code);

    await expect(page.getByTestId('case-queue-count')).toContainText(
      `${everything.count} case`,
    );
    await expect(queueRows(page)).toHaveCount(everything.items.length);

    // Status filter: applied by the API, reflected in the row count.
    const form = page.getByRole('form', { name: 'Case queue filters' });
    await form.getByLabel('Status').selectOption('IN_PROGRESS');
    await form.getByRole('button', { name: 'Apply filters' }).click();
    const inProgress = await queue(api, region.id, 'status=IN_PROGRESS');
    await expect(page.getByTestId('case-queue-count')).toContainText(
      `${inProgress.count} case`,
    );
    await expect(queueRows(page)).toHaveCount(inProgress.items.length);
    await expect(page.getByText('Status: IN_PROGRESS', { exact: true })).toBeVisible();
    expect(
      inProgress.items.every((item) => item.status === 'IN_PROGRESS'),
      'the status filter is applied by the server, not approximated in the browser',
    ).toBe(true);

    // Priority filter: inclusive lower bound, verified against the API.
    const highest = Math.max(...scores);
    await form.getByLabel('Priority min').fill(String(highest));
    await form.getByRole('button', { name: 'Apply filters' }).click();
    const narrowed = await queue(
      api,
      region.id,
      `status=IN_PROGRESS&priority_min=${highest}`,
    );
    await expect(page.getByTestId('case-queue-count')).toContainText(
      `${narrowed.count} case`,
    );
    await expect(queueRows(page)).toHaveCount(narrowed.items.length);
    await expect(page.getByText(`Priority: ≥ ${highest}`, { exact: true })).toBeVisible();
    expect(
      narrowed.items.every((item) => item.priority_score >= highest),
      'every returned row satisfies the applied priority bound',
    ).toBe(true);

    // Reset returns the whole region queue.
    await form.getByRole('button', { name: 'Reset' }).click();
    await expect(page.getByTestId('case-queue-count')).toContainText(
      `${everything.count} case`,
    );
    await expect(queueRows(page)).toHaveCount(everything.items.length);
  });

  test('a filter that excludes every case is explicit, not a compliance all-clear', async ({
    page,
  }) => {
    const me = await api.me();

    // Prefer the "Only my cases" control when the operator owns no ongoing case
    // in some region. If the seed gives the operator rows everywhere, fall back
    // to a synthetic owner id: the point is the server-applied excluding filter
    // and the explicit empty state, not which control produced it.
    const SYNTHETIC_OWNER = '00000000-0000-4000-8000-000000000000';
    let target:
      | { code: string; regionId: string; count: number; ownerId: string; control: 'mine' | 'field' }
      | null = null;
    for (const region of await api.regions('LIVE')) {
      const all = await queue(api, region.id);
      if (all.count === 0) continue;
      const mine = await queue(api, region.id, `owner_id=${me.id}`);
      if (mine.count === 0) {
        target = {
          code: region.code,
          regionId: region.id,
          count: all.count,
          ownerId: me.id,
          control: 'mine',
        };
        break;
      }
      const nobody = await queue(api, region.id, `owner_id=${SYNTHETIC_OWNER}`);
      if (nobody.count === 0) {
        target = {
          code: region.code,
          regionId: region.id,
          count: all.count,
          ownerId: SYNTHETIC_OWNER,
          control: 'field',
        };
        break;
      }
    }
    expect(target, 'a seeded region with an excluding owner filter').not.toBeNull();
    const applied = target!;
    const queuePath = `/regions/${applied.regionId}/cases`;

    const requested: string[] = [];
    page.on('request', (call) => {
      const url = new URL(call.url());
      if (url.pathname.endsWith(queuePath)) requested.push(url.search);
    });

    await loginViaUi(page);
    await openQueue(page, applied.code);
    await expect(page.getByTestId('case-queue-count')).toContainText(`${applied.count} case`);

    const form = page.getByRole('form', { name: 'Case queue filters' });
    if (applied.control === 'mine') {
      await form.getByRole('button', { name: 'Only my cases' }).click();
    } else {
      await form.getByLabel('Owner user ID').fill(applied.ownerId);
      await form.getByRole('button', { name: 'Apply filters' }).click();
    }

    await expect
      .poll(() => requested.some((search) => search.includes(`owner_id=${applied.ownerId}`)))
      .toBe(true);

    await expect(page.getByTestId('case-queue-count')).toContainText('0 cases');
    await expect(page.getByText('No cases match the applied filters')).toBeVisible();
    await expect(
      page.getByText(/This does not mean no cases exist in the region/),
    ).toBeVisible();
    await expect(page.getByText(`Owner: ${applied.ownerId}`, { exact: true })).toBeVisible();
  });

  test('case detail renders stored fields and the server refuses stale or illegal writes', async ({
    page,
  }) => {
    // IN_PROGRESS carries both outgoing edges, so the matrix assertion is not
    // the trivial one-option case.
    const { region, item } = await requireCase(api, 'IN_PROGRESS');
    const target = await detail(api, item.id);

    await loginViaUi(page);
    await page.goto(`/r/${region.code}/cases/${item.id}`);
    await expect(page.getByRole('heading', { name: target.reference, level: 1 })).toBeVisible();

    // T1-84: the version token is the page-header description, not a badge.
    await expect(page.getByText(`Version ${target.version}.`, { exact: true })).toBeVisible();
    await expect(page.locator('#case-summary')).toBeVisible();

    // The transition control offers exactly the matrix rows for the state.
    await expect.poll(() => optionValues(page)).toEqual(MATRIX[target.status]);

    // The compliance hard gate is never shown as a pass when the latest review
    // is not PASSED (missing, PENDING or expired all block the transport edge).
    const compliance = page.locator('#case-compliance');
    await expect(compliance).toBeVisible();
    const latestReview = (
      target.compliance_reviews as Array<{ decision?: string }>
    )[0];
    if (latestReview?.decision === 'PASSED') {
      await expect(
        compliance.getByText('PASSED', { exact: true }).first(),
      ).toBeVisible();
    } else {
      await expect(
        compliance
          .getByText(/No compliance review submitted|PENDING · will not approve|not passed/)
          .first(),
      ).toBeVisible();
    }

    // Direct API writes that must be refused, with the verbatim codes.
    const stale = await api.post<{ code: string }>(`/cases/${target.id}/transition`, {
      to: 'IN_TRANSPORT',
      version: target.version + 7,
    });
    expect(stale.status).toBe(409);
    expect(stale.body.code).toBe('STALE_VERSION');

    const illegal = await api.post<{ code: string }>(`/cases/${target.id}/transition`, {
      to: ILLEGAL_TARGET[target.status],
      version: target.version,
      reason: 'E2E: an edge outside the five-state matrix must be refused',
    });
    expect(illegal.status).toBe(409);
    expect(illegal.body.code).toBe('ILLEGAL_TRANSITION');

    // Nothing changed: same status, same version, same owner.
    const after = await detail(api, target.id);
    expect(after.status).toBe(target.status);
    expect(after.version).toBe(target.version);
    expect(after.owner_id).toBe(target.owner_id);
  });

  test('the transport edge requires the D-98 confirmation and FAILED requires a reason', async ({
    page,
  }) => {
    const me = await api.me();
    const { region, item } = await requireCase(api, 'IN_PROGRESS');
    const target = await detail(api, item.id);

    await loginViaUi(page);
    const transition = await openCaseForTransition(
      page,
      region.code,
      target.id,
      target.version,
      MATRIX.IN_PROGRESS,
    );

    // 1) FAILED is terminal and carries a mandatory reason — and nothing else.
    await transition.locator('select').first().selectOption('FAILED');
    await expect(transition.locator('#transition-reason')).toBeVisible();
    await expect(
      transition.getByText('FAILED is the terminal failure path.'),
    ).toBeVisible();
    await expect(
      transition.getByText('Transport confirmation (D-98)'),
    ).toHaveCount(0);
    await expect(transition.getByLabel(/Acquired volume/)).toHaveCount(0);
    const submit = transition.getByRole('button', { name: 'Apply transition' });
    await expect(submit).toBeDisabled();
    await transition.locator('#transition-reason').fill('E2E: reason required on FAILED');
    await expect(submit).toBeEnabled();

    // 2) IN_TRANSPORT is a MANAGER edge with the D-98 confirmation pair.
    await transition.locator('select').first().selectOption('IN_TRANSPORT');
    const confirmation = transition.getByRole('group', {
      name: 'Transport confirmation (D-98)',
    });
    await expect(confirmation).toBeVisible();
    await expect(
      confirmation.getByLabel('Confirmation reference (required)'),
    ).toBeVisible();
    await expect(confirmation.getByLabel('Confirmed on (required)')).toBeVisible();
    await expect(
      transition.getByText(
        'A confirmation reference and date are required before this transition can be sent.',
      ),
    ).toBeVisible();
    await expect(submit).toBeDisabled();

    await confirmation
      .getByLabel('Confirmation reference (required)')
      .fill('E2E-PO-T1-79');
    await expect(submit).toBeDisabled();
    await confirmation.getByLabel('Confirmed on (required)').fill('2026-12-10');
    await expect(
      transition.getByText(
        'A confirmation reference and date are required before this transition can be sent.',
      ),
    ).toHaveCount(0);

    // D-98 segregation of duties: the owner cannot confirm their own
    // acquisition. The UI disables the control; the server enforces it.
    if (target.owner_id !== null && target.owner_id === me.id) {
      await expect(
        transition.getByText(/Segregation of duties: the case owner cannot confirm/),
      ).toBeVisible();
      await expect(submit).toBeDisabled();
    } else {
      await expect(
        transition.getByText(/Segregation of duties: the case owner cannot confirm/),
      ).toHaveCount(0);
      await expect(submit).toBeEnabled();
    }
  });

  test('the close edge requires reason, volume, effort and line sums that agree', async ({
    page,
  }) => {
    const { region, item } = await requireCase(api, 'IN_TRANSPORT');
    const target = await detail(api, item.id);

    await loginViaUi(page);
    // CLOSED is the only edge out of IN_TRANSPORT; the helper waits for the
    // detail to load before reading it.
    const transition = await openCaseForTransition(
      page,
      region.code,
      target.id,
      target.version,
      ['CLOSED'],
    );
    await expect(transition.locator('#transition-reason')).toBeVisible();
    await expect(transition.getByLabel(/Acquired volume/)).toBeVisible();
    await expect(transition.getByLabel(/Effort/)).toBeVisible();

    const submit = transition.getByRole('button', { name: 'Apply transition' });
    await expect(submit).toBeDisabled();

    await transition.locator('#transition-reason').fill('E2E: close the confirmed lot');
    await transition.getByLabel(/Acquired volume/).fill('1.5');
    await transition.getByLabel(/Effort/).fill('4');
    await expect(submit).toBeDisabled();

    if (target.species_lines.length > 0) {
      // Every line needs a volume before the sum can be compared, so start from
      // an agreeing set and then introduce a mismatch (D-40).
      await transition.getByLabel('Close line 1 acquired volume').fill('1.5');
      for (let index = 1; index < target.species_lines.length; index += 1) {
        await transition
          .getByLabel(`Close line ${index + 1} acquired volume`)
          .fill('0');
      }
      await expect(
        transition.getByText(/The species-line acquired volumes do not sum to the case total\./),
      ).toHaveCount(0);

      await transition
        .getByLabel('Close line 1 acquired volume')
        .fill(String(1.5 + target.species_lines.length));
      await expect(
        transition.getByText(/The species-line acquired volumes do not sum to the case total\./),
      ).toBeVisible();
      await expect(submit).toBeDisabled();

      await transition.getByLabel('Close line 1 acquired volume').fill('1.5');
      await expect(
        transition.getByText(/The species-line acquired volumes do not sum to the case total\./),
      ).toHaveCount(0);
    }

    await expect(submit).toBeEnabled();
  });

  test('terminal states hide every action and keep the history readable', async ({
    page,
  }) => {
    // CLOSED is seeded; FAILED is not (it is produced by the E2E_MUTATE leg and
    // asserted terminal there).
    const { region, item } = await requireCase(api, 'CLOSED');

    await loginViaUi(page);
    await page.goto(`/r/${region.code}/cases/${item.id}`);
    await expect(page.getByRole('heading', { name: item.reference, level: 1 })).toBeVisible();

    const transition = page.locator('#case-transition');
    await expect(transition.getByText('Terminal case — read-only')).toBeVisible();
    await expect(transition.getByRole('form', { name: 'Case transition' })).toHaveCount(0);
    await expect(
      page.getByRole('button', { name: 'Apply transition' }),
    ).toHaveCount(0);

    const award = page.locator('#case-award');
    await expect(
      award.getByText('Terminal case: the award is immutable.'),
    ).toBeVisible();
    await expect(award.getByRole('button', { name: 'Set award' })).toHaveCount(0);

    const documents = page.locator('#case-documents');
    await expect(
      documents.getByText(/Evidence actions are closed on a terminal case/),
    ).toBeVisible();
    await expect(
      documents.getByRole('form', { name: 'Upload evidence document' }),
    ).toHaveCount(0);

    const speciesLines = page.locator('#case-species-lines');
    await expect(
      speciesLines.getByRole('form', { name: 'Replace species lines' }),
    ).toHaveCount(0);

    // The history stays readable on a terminal case.
    await expect(page.locator('#case-compliance')).toBeVisible();
    await expect(page.locator('#case-communications')).toBeVisible();
  });

  test('the Cases footer exposes the global change log to ADMIN/MANAGER', async ({
    page,
  }) => {
    const { region } = await busiestRegion(api);
    const changeRequests: URL[] = [];
    page.on('request', (call) => {
      const url = new URL(call.url());
      if (url.pathname.endsWith('/api/v1/changes')) changeRequests.push(url);
    });

    await loginViaUi(page);
    await openQueue(page, region.code);

    const footer = page.getByTestId('section-change-log-case');
    await expect(footer).toBeVisible();
    await expect(
      footer.getByRole('heading', { name: 'Case change log' }),
    ).toBeVisible();
    await expect(
      footer.getByText(/ADMIN and MANAGER only and\s+global scope/),
    ).toBeVisible();

    const trigger = footer.getByRole('button', { name: 'Change log', exact: true });
    await expect(trigger).toHaveAttribute('aria-haspopup', 'dialog');
    await expect(trigger).toHaveAttribute('aria-expanded', 'false');
    await trigger.click();
    await expect(trigger).toHaveAttribute('aria-expanded', 'true');

    const panel = page.getByTestId('change-log-panel');
    await expect(panel).toBeVisible();
    await expect(
      panel.getByText('Read-only audit stream · ADMIN / MANAGER · global scope'),
    ).toBeVisible();
    await expect(panel.getByRole('heading', { name: 'Case change log' })).toBeVisible();
    await expect(
      panel.getByText('Section filter: case entities', { exact: true }),
    ).toBeVisible();
    await expect(
      panel.getByText('One row per audited case change', { exact: false }),
    ).toBeVisible();

    // Global scope: the request is section-filtered and carries no region.
    await expect.poll(() => changeRequests.length).toBeGreaterThan(0);
    const change = changeRequests[0]!;
    expect(change.searchParams.get('mode')).toBe('LIVE');
    expect(change.searchParams.get('entity_type')).toBe('case');
    expect(change.search).not.toContain('region');
    expect(change.search).not.toContain(region.id);

    // Closing restores focus to the trigger (keyboard reachability).
    await panel.getByRole('button', { name: 'Close change log' }).click();
    await expect(panel).toHaveCount(0);
    await expect(trigger).toBeFocused();
  });
});

/**
 * Deliberately mutating lifecycle legs. Disabled by default because browser runs
 * must not change seeded LIVE demo data; run with `E2E_MUTATE=1` after a fresh
 * `./app.sh seed` and record the case id/version in the evidence pack.
 *
 * Dependencies on the T1-72 seed contract:
 *  - 2 IN_PROGRESS cases, at least one owned by someone other than this
 *    operator (D-98 segregation of duties on the transport edge);
 *  - 2 IN_TRANSPORT cases with a PASSED review and confirmation;
 *  - a CLOSED case is asserted read-only in the non-mutating block above.
 * A consumed seed (second run without reseeding) skips with an explicit reason
 * instead of failing on data that the first run legitimately moved.
 */
test.describe('five-state lifecycle through the UI (E2E_MUTATE)', () => {
  let api: StackApi;
  let meId: string;

  test.beforeAll(async () => {
    api = await StackApi.open();
    meId = (await api.me()).id;
  });

  test.afterAll(async () => {
    await api.close();
  });

  test('IN_PROGRESS → IN_TRANSPORT records the D-98 confirmation', async ({ page }) => {
    test.skip(
      process.env.E2E_MUTATE !== '1',
      'Mutating workflow path: set E2E_MUTATE=1 to run (changes one LIVE demo case).',
    );
    const found = await findCase(api, 'IN_PROGRESS');
    test.skip(
      found === null,
      'No IN_PROGRESS case left; re-run ./app.sh seed before E2E_MUTATE.',
    );
    const { region, item } = found!;
    const target = await detail(api, item.id);
    test.skip(
      target.owner_id === meId,
      'The only IN_PROGRESS case is owned by this operator; D-98 forbids the owner confirming their own acquisition. Re-seed with an IN_PROGRESS case owned by another user.',
    );

    const reference = `E2E-T1-79-${target.case_key ?? target.reference}`;
    const confirmedAt = new Date().toISOString().slice(0, 10);

    await loginViaUi(page);
    const transition = await openCaseForTransition(
      page,
      region.code,
      target.id,
      target.version,
      MATRIX.IN_PROGRESS,
    );
    await transition.locator('select').first().selectOption('IN_TRANSPORT');
    await transition.locator('#transition-reason').fill('E2E: confirmed against the purchase order');
    await transition.getByLabel('Confirmation reference (required)').fill(reference);
    await transition.getByLabel('Confirmed on (required)').fill(confirmedAt);
    await transition.getByRole('button', { name: 'Apply transition' }).click();

    await expect(
      transition.getByText(
        `The server accepted IN_PROGRESS → IN_TRANSPORT at version ${target.version + 1}.`,
      ),
    ).toBeVisible();
    await expect(
      page.getByText(`Version ${target.version + 1}.`, { exact: true }),
    ).toBeVisible();
    // The next edge is the close: the state, not a label, is the evidence.
    await expect.poll(() => optionValues(page)).toEqual(['CLOSED']);

    const after = await detail(api, target.id);
    expect(after.status).toBe('IN_TRANSPORT');
    expect(after.version).toBe(target.version + 1);
    expect(after.confirmation_reference).toBe(reference);
    expect(after.confirmed_at).not.toBeNull();
    test.info().annotations.push({
      type: 'mutation',
      description: `case ${target.reference} (${target.id}) IN_PROGRESS -> IN_TRANSPORT, version ${target.version} -> ${after.version}`,
    });
  });

  test('IN_TRANSPORT → CLOSED writes the acquired volume, effort and line sums', async ({
    page,
  }) => {
    test.skip(
      process.env.E2E_MUTATE !== '1',
      'Mutating workflow path: set E2E_MUTATE=1 to run (closes one LIVE demo case).',
    );
    const found = await findCase(api, 'IN_TRANSPORT');
    test.skip(
      found === null,
      'No IN_TRANSPORT case left; re-run ./app.sh seed before E2E_MUTATE.',
    );
    const { region, item } = found!;
    const target = await detail(api, item.id);
    const volume = 1.5;
    const effort = 4;

    await loginViaUi(page);
    const transition = await openCaseForTransition(
      page,
      region.code,
      target.id,
      target.version,
      MATRIX.IN_TRANSPORT,
    );

    await transition.locator('#transition-reason').fill('E2E: close the confirmed lot');
    await transition.getByLabel(/Acquired volume/).fill(String(volume));
    await transition.getByLabel(/Effort/).fill(String(effort));

    if (target.species_lines.length > 0) {
      await transition
        .getByLabel('Close line 1 acquired volume')
        .fill(String(volume));
      for (let index = 1; index < target.species_lines.length; index += 1) {
        await transition
          .getByLabel(`Close line ${index + 1} acquired volume`)
          .fill('0');
      }
    }

    const submit = transition.getByRole('button', { name: 'Apply transition' });
    await expect(submit).toBeEnabled();
    await submit.click();

    // CLOSED is terminal, so the transition form unmounts as the refreshed
    // detail arrives: the success is proven on the surface that still exists.
    const terminal = page.locator('#case-transition');
    await expect(terminal.getByText('Terminal case — read-only')).toBeVisible();
    await expect(page.getByRole('form', { name: 'Case transition' })).toHaveCount(0);
    await expect(page.getByText(`Version ${target.version + 1}.`, { exact: true })).toBeVisible();
    await expect(
      page.locator('#case-award').getByRole('button', { name: 'Set award' }),
    ).toHaveCount(0);

    const after = await detail(api, target.id);
    expect(after.status).toBe('CLOSED');
    expect(after.version).toBe(target.version + 1);
    expect(after.acquired_volume_m3).toBe(volume);
    expect(after.effort_hours).toBe(effort);
    expect(after.outcome).toBe('SUCCESS');
    expect(after.closure_reason).toContain('E2E: close the confirmed lot');
    test.info().annotations.push({
      type: 'mutation',
      description: `case ${target.reference} (${target.id}) IN_TRANSPORT -> CLOSED, version ${target.version} -> ${after.version}, acquired ${volume} m3`,
    });
  });

  test('IN_PROGRESS → FAILED records the reason and becomes terminal', async ({ page }) => {
    test.skip(
      process.env.E2E_MUTATE !== '1',
      'Mutating workflow path: set E2E_MUTATE=1 to run (fails one LIVE demo case).',
    );
    const found = await findCase(api, 'IN_PROGRESS');
    test.skip(
      found === null,
      'No IN_PROGRESS case left; re-run ./app.sh seed before E2E_MUTATE.',
    );
    const { region, item } = found!;
    const target = await detail(api, item.id);
    const reason = 'E2E: supplier withdrew, recorded terminal failure';

    await loginViaUi(page);
    const transition = await openCaseForTransition(
      page,
      region.code,
      target.id,
      target.version,
      MATRIX.IN_PROGRESS,
    );
    await transition.locator('select').first().selectOption('FAILED');
    await expect(transition.getByRole('button', { name: 'Apply transition' })).toBeDisabled();
    await transition.locator('#transition-reason').fill(reason);
    await transition.getByRole('button', { name: 'Apply transition' }).click();

    // FAILED is terminal, so the transition form unmounts as the refreshed
    // detail arrives: the success is proven on the surface that still exists.
    const terminal = page.locator('#case-transition');
    await expect(terminal.getByText('Terminal case — read-only')).toBeVisible();
    await expect(page.getByRole('form', { name: 'Case transition' })).toHaveCount(0);
    await expect(page.getByText(`Version ${target.version + 1}.`, { exact: true })).toBeVisible();

    const after = await detail(api, target.id);
    expect(after.status).toBe('FAILED');
    expect(after.version).toBe(target.version + 1);
    expect(after.outcome).toBe('FAILED');
    expect(after.acquired_volume_m3).toBeNull();
    expect(after.closure_reason).toContain(reason);
    test.info().annotations.push({
      type: 'mutation',
      description: `case ${target.reference} (${target.id}) IN_PROGRESS -> FAILED, version ${target.version} -> ${after.version}`,
    });
  });
});
