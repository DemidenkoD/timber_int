import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { currentLocation, renderWithProviders } from '@/test/render';
import { QuickOpenDialog } from '@/alerts/QuickOpenDialog';
import type { QuickOpenEvent } from '@/alerts/quickOpen';
import type { RegionRecord } from '@/lib/api';

const REGION_ID = '11111111-1111-1111-1111-111111111111';
const CASE_ID = 'aaaaaaaa-1111-2222-3333-444444444444';
const ALERT_ID = 'bbbbbbbb-1111-2222-3333-444444444444';

const REGIONS: RegionRecord[] = [
  {
    id: REGION_ID,
    code: 'SAM-AMZ',
    name: 'Amazon Basin',
    parent_id: null,
    active: true,
    level: 'REGION',
    timezone: 'America/Manaus',
    mode: 'LIVE',
  },
];

const UNASSIGNED_EVENT: QuickOpenEvent = {
  alertId: ALERT_ID,
  alertType: 'Earthquake',
  headline: 'Earthquake outside every operational region',
  regionId: null,
  globalOverlay: true,
};

const ASSIGNED_EVENT: QuickOpenEvent = {
  ...UNASSIGNED_EVENT,
  regionId: REGION_ID,
  globalOverlay: false,
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

type ManualCaseHandler = (
  url: string,
  init: RequestInit,
) => Response | undefined;

function mockFetch(handler?: ManualCaseHandler) {
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === 'POST' && url.endsWith('/cases')) {
        return handler?.(url, init) ?? json({ id: CASE_ID }, 201);
      }
      if (url.includes('/regions?')) return json(REGIONS);
      return json({ code: 'NOT_FOUND', message: 'not found' }, 404);
    },
  );
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function postCalls(
  fetchMock: ReturnType<typeof mockFetch>,
): Array<[string, RequestInit]> {
  return fetchMock.mock.calls
    .filter(([, init]) => init?.method === 'POST')
    .map(([input, init]) => [String(input), init!]);
}

async function openDialog(event: QuickOpenEvent = UNASSIGNED_EVENT) {
  const onClose = vi.fn();
  const view = renderWithProviders(
    <QuickOpenDialog event={event} mode="LIVE" onClose={onClose} />,
    { route: '/r/SAM-AMZ/alerts' },
  );
  const dialog = await screen.findByRole('dialog', {
    name: 'Open a manual case from this event',
  });
  return { view, dialog, onClose };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('QuickOpenDialog — the one manual mutation', () => {
  it('posts exactly {region_id, alert_id, reason} once and navigates to the case', async () => {
    const fetchMock = mockFetch();
    const user = userEvent.setup();
    const { dialog, onClose } = await openDialog(UNASSIGNED_EVENT);

    const regionSelect = within(dialog).getByLabelText(
      /Region/,
    ) as HTMLSelectElement;
    await waitFor(() => {
      expect(
        within(regionSelect).getByRole('option', {
          name: /Amazon Basin/,
        }),
      ).toBeInTheDocument();
    });
    expect(regionSelect).toHaveValue('');
    await user.selectOptions(regionSelect, REGION_ID);

    const reason = within(dialog).getByLabelText(/Reason/) as HTMLTextAreaElement;
    expect(reason.value).toBe(
      'Earthquake: Earthquake outside every operational region',
    );
    await user.clear(reason);
    await user.type(reason, 'Felt tremors near the port; verify the yard');

    await user.click(within(dialog).getByRole('button', { name: 'Open case' }));

    await waitFor(() => expect(postCalls(fetchMock)).toHaveLength(1));
    const [url, init] = postCalls(fetchMock)[0]!;
    expect(url).toContain('/api/v1/cases');

    const body = JSON.parse(String(init.body)) as Record<string, unknown>;
    expect(body).toEqual({
      region_id: REGION_ID,
      alert_id: ALERT_ID,
      reason: 'Felt tremors near the port; verify the yard',
    });
    // No relationship, priority, eligibility, compliance or owner field.
    expect(Object.keys(body)).toEqual(['region_id', 'alert_id', 'reason']);

    expect(onClose).toHaveBeenCalledTimes(1);
    await waitFor(() => {
      expect(currentLocation()).toBe(`/r/SAM-AMZ/cases/${CASE_ID}`);
    });
  });

  it.each([
    [403, 'FORBIDDEN', 'You cannot open a case in this region.'],
    [
      422,
      'ALERT_REGION_MISMATCH',
      'Overlay alert is not visible in the requested region.',
    ],
  ])(
    'shows a %i Problem verbatim, keeps the dialog open and never creates a case',
    async (status, code, message) => {
      const fetchMock = mockFetch(() => json({ code, message }, status));
      const user = userEvent.setup();
      const { dialog, onClose } = await openDialog(ASSIGNED_EVENT);

      // The assigned region resolves from the permitted list before submit.
      await waitFor(() => {
        expect(within(dialog).getByLabelText(/Region/)).toHaveValue(
          'Amazon Basin',
        );
      });

      await user.click(
        within(dialog).getByRole('button', { name: 'Open case' }),
      );

      await waitFor(() => expect(postCalls(fetchMock)).toHaveLength(1));
      const alert = within(dialog).getByRole('alert');
      expect(alert).toHaveTextContent(message);
      expect(alert).toHaveTextContent(`HTTP ${status}`);
      expect(alert).toHaveTextContent(code);

      // Still open, still on the alerts route, no optimistic case.
      expect(
        screen.getByRole('dialog', {
          name: 'Open a manual case from this event',
        }),
      ).toBeVisible();
      expect(within(dialog).getByRole('button', { name: 'Open case' })).toBeEnabled();
      expect(onClose).not.toHaveBeenCalled();
      expect(currentLocation()).toBe('/r/SAM-AMZ/alerts');
      expect(postCalls(fetchMock)).toHaveLength(1);
    },
  );

  it('blocks a short reason and an empty region locally, with no request', async () => {
    const fetchMock = mockFetch();
    const user = userEvent.setup();
    const { dialog } = await openDialog(UNASSIGNED_EVENT);

    // Wait for the permitted region list, then deliberately leave it empty.
    await waitFor(() => {
      expect(
        within(dialog).getByRole('option', { name: /Amazon Basin/ }),
      ).toBeInTheDocument();
    });

    const reason = within(dialog).getByLabelText(/Reason/) as HTMLTextAreaElement;
    await user.clear(reason);
    await user.type(reason, 'short');
    await user.click(within(dialog).getByRole('button', { name: 'Open case' }));

    expect(
      within(dialog).getByText(
        /Enter a reason of at least 10 non-blank characters/,
      ),
    ).toBeVisible();
    expect(within(dialog).getByText('Select a region for this case.')).toBeVisible();
    expect(postCalls(fetchMock)).toHaveLength(0);
  });

  it('disables the action in REPLAY with the LIVE-only note and no request', async () => {
    const fetchMock = mockFetch();
    renderWithProviders(
      <QuickOpenDialog
        event={UNASSIGNED_EVENT}
        mode="REPLAY"
        onClose={() => undefined}
      />,
      { route: '/r/SAM-AMZ/alerts' },
    );

    const dialog = screen.getByRole('dialog', {
      name: 'Open a manual case from this event',
    });
    expect(within(dialog).getByText(/Manual cases are LIVE only/)).toBeVisible();
    expect(
      within(dialog).queryByRole('button', { name: 'Open case' }),
    ).not.toBeInTheDocument();
    expect(within(dialog).queryByRole('textbox')).not.toBeInTheDocument();
    expect(within(dialog).queryByRole('combobox')).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('disables submit when the assigned region is outside the caller scope', async () => {
    const fetchMock = mockFetch();
    const user = userEvent.setup();
    const { dialog } = await openDialog({
      ...UNASSIGNED_EVENT,
      regionId: 'ffffffff-ffff-ffff-ffff-ffffffffffff',
      globalOverlay: false,
    });

    expect(
      await within(dialog).findByText(
        'This event belongs to a region outside your scope; open a case from a region you can access.',
      ),
    ).toBeVisible();

    const submit = within(dialog).getByRole('button', { name: 'Open case' });
    expect(submit).toBeDisabled();
    await user.click(submit);
    expect(postCalls(fetchMock)).toHaveLength(0);
  });
});
