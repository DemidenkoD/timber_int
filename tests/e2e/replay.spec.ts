import { expect, request, test } from '@playwright/test';
import { API_BASE, StackApi, apiPath, loginViaUi } from './support/stack';

/**
 * AC-09 / AC-17 — live/replay isolation and a safe replay reset.
 *
 * v0.2 seeds a REPLAY namespace (D-67): the same five region codes exist with
 * separate ids and one synthetic S1 case each. Isolation is therefore asserted
 * as "no id crosses namespaces" and "a refused reset never mutates a LIVE row",
 * not as "REPLAY is empty" (that was the pre-0.2 state).
 *
 * This Compose stack is configured LIVE (`REPLAY_MODE` off), so the reset route
 * must refuse with `409 REPLAY_DISABLED` instead of touching live data. The
 * S1/S2 scenario rerun needs a REPLAY-configured process and is covered by
 * `tests/backend/replay`; what is asserted here is the isolation the demo stack
 * actually exposes.
 */
interface CaseRow {
  id: string;
  case_key: string;
  reference: string;
  status: string;
  version: number;
}

interface CaseQueue {
  count: number;
  items: CaseRow[];
}

async function liveSnapshot(api: StackApi, regionId: string): Promise<CaseRow[]> {
  const { status, body } = await api.get<CaseQueue>(
    `/regions/${regionId}/cases?mode=LIVE`,
  );
  expect(status, 'LIVE case queue').toBe(200);
  return body.items.map(({ id, case_key, reference, status: caseStatus, version }) => ({
    id,
    case_key,
    reference,
    status: caseStatus,
    version,
  }));
}

test.describe('live/replay isolation', () => {
  let api: StackApi;

  test.beforeAll(async () => {
    api = await StackApi.open();
  });

  test.afterAll(async () => {
    await api.close();
  });

  test('the REPLAY namespace is separate from LIVE and a refused reset mutates nothing', async () => {
    const region = await api.region('SAM-AMZ');
    const liveRegions = await api.regions('LIVE');
    const replayRegions = await api.regions('REPLAY');

    // The REPLAY namespace mirrors the region codes with different ids (D-53).
    expect(replayRegions.map((row) => row.code).sort()).toEqual(
      liveRegions.map((row) => row.code).sort(),
    );
    const liveIds = new Set(liveRegions.map((row) => row.id));
    for (const replay of replayRegions) {
      expect(
        liveIds.has(replay.id),
        `REPLAY region ${replay.code} must not reuse a LIVE region id`,
      ).toBe(false);
    }

    const before = await liveSnapshot(api, region.id);
    expect(before.length).toBeGreaterThan(0);

    // A LIVE region id is not a REPLAY key: the queue is 404, never an empty
    // list presented as replay data.
    const replayQueue = await api.get<{ code?: string }>(
      `/regions/${region.id}/cases?mode=REPLAY`,
    );
    expect(replayQueue.status).toBe(404);
    expect(replayQueue.body.code).toBe('NOT_FOUND');

    // Admin reset is refused safely (no scenario clock in this process).
    const reset = await api.post<{ code: string; message: string }>('/replay/reset');
    expect(reset.status).toBe(409);
    expect(reset.body.code).toBe('REPLAY_DISABLED');
    expect(reset.body.message).toMatch(/not in REPLAY mode/);

    // The refused reset did not delete or mutate any LIVE row. Scheduled
    // ingestion may add rows concurrently, so the earlier snapshot must be a
    // field-for-field subset of the later one, not an exact row count.
    const after = new Map(
      (await liveSnapshot(api, region.id)).map((row) => [row.id, row]),
    );
    for (const row of before) {
      expect(
        after.get(row.id),
        `LIVE case ${row.case_key} survived the refused reset unchanged`,
      ).toEqual(row);
    }

    // A LIVE row reports mode LIVE, never REPLAY.
    const detail = await api.get<{ mode: string }>(
      `/cases/${encodeURIComponent(before[0]!.id)}?mode=LIVE`,
    );
    expect(detail.status).toBe(200);
    expect(detail.body.mode).toBe('LIVE');
  });

  test('unauthenticated reset is refused before any scenario work', async () => {
    const anonymous = await request.newContext({ baseURL: API_BASE });
    const reset = await anonymous.post(apiPath('/replay/reset'));
    expect(reset.status()).toBe(401);
    await anonymous.dispose();
  });

  test('the UI labels the REPLAY namespace and never shows LIVE rows there', async ({
    page,
  }) => {
    const liveRegion = await api.region('SAM-AMZ');
    const replayRegion = await api.region('SAM-AMZ', 'REPLAY');
    // The page defaults to the `ongoing` group; compare like-for-like.
    const liveQueue = await api.get<CaseQueue>(
      `/regions/${liveRegion.id}/cases?mode=LIVE&outcome_group=ongoing`,
    );
    const replayQueue = await api.get<CaseQueue>(
      `/regions/${replayRegion.id}/cases?mode=REPLAY&outcome_group=ongoing`,
    );
    expect(liveQueue.status).toBe(200);
    expect(replayQueue.status).toBe(200);
    expect(replayQueue.body.count, 'the seeded S1 REPLAY case exists').toBeGreaterThan(0);
    const liveKey = liveQueue.body.items[0]!.reference;
    const replayKey = replayQueue.body.items[0]!.reference;
    expect(replayKey).not.toBe(liveKey);

    await loginViaUi(page);
    await page.goto('/r/SAM-AMZ/cases');
    const table = page.getByRole('region', { name: 'Case queue table' });
    await expect(page.getByTestId('case-queue-count')).toContainText(
      `${liveQueue.body.count} case`,
    );
    await expect(table).toContainText(liveKey);
    await expect(table).not.toContainText(replayKey);

    // Switch the data namespace through the UI control (URL-driven).
    const namespace = page.getByLabel('Data namespace');
    await namespace.selectOption('REPLAY');
    await expect(page).toHaveURL(/mode=REPLAY/);
    await expect(
      page.getByText(
        /Replay namespace — synthetic scenario data, not production history\./,
      ),
    ).toBeVisible();
    await expect(page.getByText('Namespace REPLAY')).toBeVisible();
    await expect(page.getByTestId('case-queue-count')).toContainText(
      `${replayQueue.body.count} case`,
    );
    await expect(table).toContainText(replayKey);
    // The LIVE row from this region is not reused as a replay row.
    await expect(table).not.toContainText(liveKey);

    // Back to LIVE: the LIVE row returns and the REPLAY row is gone.
    await namespace.selectOption('LIVE');
    await expect(page).not.toHaveURL(/mode=REPLAY/);
    await expect(page.getByText('Namespace LIVE')).toBeVisible();
    await expect(table).toContainText(liveKey);
    await expect(table).not.toContainText(replayKey);
  });
});
