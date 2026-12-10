import { expect, test } from '@playwright/test';
import { StackApi, loginViaUi } from './support/stack';

/**
 * AC-29 — case notes are append-only commentary with their own surface.
 *
 * Read-only: the seeded note list is compared with the server's, the panel is
 * proven separate from the communication timeline, and no note is written.
 * The write path itself is covered by `tests/backend/workflow/test_case_notes.py`
 * and the component tests; a mutating E2E note would append demo residue that
 * `./app.sh seed` does not prune (OD-23).
 */
interface QueuePayload {
  count: number;
  items: Array<{ id: string; case_key: string; version: number }>;
}

interface NotePayload {
  id: string;
  body: string;
  author_display_name: string;
  created_at: string;
  mode: string;
}

/**
 * The region is derived, never pinned: the v0.3 seed distributes eight LIVE
 * cases across regions (T1-72), so no single code is guaranteed to carry the
 * ongoing row this spec reads.
 */
async function ongoingCase(api: StackApi): Promise<{
  region: { code: string };
  item: QueuePayload['items'][number];
}> {
  for (const region of await api.regions('LIVE')) {
    const { status, body } = await api.get<QueuePayload>(
      `/regions/${region.id}/cases?mode=LIVE&sort=priority_desc&outcome_group=ongoing`,
    );
    const item = body.items[0];
    if (status === 200 && item) return { region, item };
  }
  throw new Error(
    'No LIVE region has an ongoing case; the seed must create the v0.3 cases (T1-72).',
  );
}

test.describe('case notes (AC-29)', () => {
  let api: StackApi;

  test.beforeAll(async () => {
    api = await StackApi.open();
  });

  test.afterAll(async () => {
    await api.close();
  });

  test('the note list matches the server, sits in its own panel and offers no edit or delete', async ({
    page,
  }) => {
    const { region, item: caseItem } = await ongoingCase(api);

    const { status: notesStatus, body: notes } = await api.get<NotePayload[]>(
      `/cases/${caseItem.id}/notes?mode=LIVE`,
    );
    expect(notesStatus, 'notes read').toBe(200);
    expect(Array.isArray(notes), 'the contract returns a bare note array').toBe(true);

    await loginViaUi(page);

    const noteReads: string[] = [];
    const writes: string[] = [];
    page.on('request', (request) => {
      const method = request.method().toUpperCase();
      const url = new URL(request.url());
      if (!url.pathname.endsWith('/notes')) return;
      if (method === 'GET') {
        noteReads.push(url.pathname + url.search);
        return;
      }
      if (method !== 'HEAD' && method !== 'OPTIONS') {
        writes.push(`${method} ${url.pathname}`);
      }
    });

    await page.goto(`/r/${region.code}/cases/${caseItem.id}`);

    const notesPanel = page.getByRole('region', { name: 'Case notes' });
    await expect(notesPanel).toBeVisible();
    await expect(notesPanel).toContainText('A note is not a communication');

    if (notes.length > 0) {
      const list = notesPanel.getByRole('list', { name: 'Case notes, oldest first' });
      await expect(list.getByRole('listitem')).toHaveCount(notes.length);
      await expect(list.getByRole('listitem').first()).toContainText(
        notes[0]!.body.slice(0, 40),
      );
    } else {
      await expect(
        notesPanel.getByText('No case notes recorded', { exact: true }),
      ).toBeVisible();
    }

    // The contact log is a different panel and still owns contact claims.
    const communicationPanel = page.getByRole('region', {
      name: 'Communication timeline',
    });
    await expect(communicationPanel).toBeVisible();
    await expect(communicationPanel).not.toHaveText(/Case notes/);

    // Add form exists, but nothing in the panel may edit or delete a note.
    await expect(
      notesPanel.getByRole('form', { name: 'Add a case note' }),
    ).toBeVisible();
    await expect(notesPanel.getByRole('button', { name: /edit|delete|remove/i })).toHaveCount(0);

    expect(
      noteReads.some((path) => path.includes('mode=LIVE')),
      'the panel reads the LIVE note list',
    ).toBe(true);
    expect(writes, 'viewing the case must not write a note').toEqual([]);
  });
});
