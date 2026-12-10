import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { ComponentProps } from 'react';
import { CreateCaseDialog } from '@/cases/CreateCaseDialog';
import type { CaseRecordDetail } from '@/lib/apiCases';

const SPECIES = [
  {
    id: 'sp-1',
    scientific_name: 'Swietenia macrophylla',
    common_names: ['Big-leaf mahogany'],
  },
  {
    id: 'sp-2',
    scientific_name: 'Ceiba pentandra',
    common_names: ['Kapok'],
  },
];

function caseResponse(overrides: Partial<CaseRecordDetail> = {}): CaseRecordDetail {
  return {
    id: 'case-new',
    case_key: 'CASE-NEW',
    reference: 'AMZ-MAH-0003',
    status: 'OPEN',
    region_id: 'region-1',
    owner_id: null,
    priority_score: 0,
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
    version: 1,
    mode: 'LIVE',
    species_lines: [
      {
        id: 'line-1',
        species: {
          id: 'sp-1',
          scientific_name: 'Swietenia macrophylla',
          common_names: ['Big-leaf mahogany'],
          cites_appendix: null,
        },
        expected_volume_m3: 5,
        acquired_volume_m3: null,
        unit: 'm³',
        mode: 'LIVE',
        created_at: '2026-12-07T10:00:00Z',
      },
    ],
    outcome: 'ONGOING',
    awarded_contractor: null,
    point: null,
    ...overrides,
  };
}

function respond(body: unknown, status = 201): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function mockFetch(
  handler: (url: string, init?: RequestInit) => Response | Promise<Response>,
) {
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) =>
      handler(String(input), init),
  );
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function renderDialog(
  overrides: Partial<ComponentProps<typeof CreateCaseDialog>> = {},
) {
  return render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <CreateCaseDialog
        regionId="region-1"
        regionCode="SAM-AMZ"
        regionName="Amazon Basin"
        mode="LIVE"
        canCreate
        speciesOptions={SPECIES}
        onClose={vi.fn()}
        {...overrides}
      />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('CreateCaseDialog', () => {
  it('posts exactly one payload containing the selected species lines', async () => {
    const fetchMock = mockFetch(() => respond(caseResponse()));
    const user = userEvent.setup();
    renderDialog();

    await user.selectOptions(
      screen.getByLabelText('Species for line 1'),
      'sp-1',
    );
    await user.type(screen.getByLabelText('Expected volume for line 1'), '5');
    await user.type(
      screen.getByLabelText(/Reason \(required/),
      'Storm damage assessment required.',
    );
    await user.click(screen.getByRole('button', { name: 'Create case' }));

    await screen.findByText(/Case AMZ-MAH-0003 created/);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toContain('/cases');
    expect(init?.method).toBe('POST');
    expect(JSON.parse(String(init?.body))).toEqual({
      region_id: 'region-1',
      reason: 'Storm damage assessment required.',
      species_lines: [
        {
          species_id: 'sp-1',
          expected_volume_m3: 5,
        },
      ],
    });
  });

  it('cannot submit without a species', async () => {
    const fetchMock = mockFetch(() => respond(caseResponse()));
    const user = userEvent.setup();
    renderDialog();

    await user.type(
      screen.getByLabelText(/Reason \(required/),
      'Storm damage assessment required.',
    );
    expect(screen.getByRole('button', { name: 'Create case' })).toBeDisabled();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('requires a reason of at least 10 characters and never sends a placeholder', async () => {
    const fetchMock = mockFetch(() => respond(caseResponse()));
    const user = userEvent.setup();
    renderDialog({ initialSpeciesIds: ['sp-1'] });

    const reason = screen.getByLabelText(/Reason \(required/);
    expect(reason).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByRole('button', { name: 'Create case' })).toBeDisabled();
    expect(screen.getByText(/Reason required: enter at least 10/i)).toBeVisible();

    await user.type(reason, 'too short');
    expect(reason).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByRole('button', { name: 'Create case' })).toBeDisabled();
    expect(fetchMock).not.toHaveBeenCalled();

    await user.clear(reason);
    await user.type(reason, '   Storm damage assessment   ');

    expect(reason).toHaveAttribute('aria-invalid', 'false');
    expect(screen.getByRole('button', { name: 'Create case' })).toBeEnabled();
    await user.click(screen.getByRole('button', { name: 'Create case' }));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const [, init] = fetchMock.mock.calls[0]!;
    expect(JSON.parse(String(init?.body)).reason).toBe(
      'Storm damage assessment',
    );
  });

  it('disables creation without CASE_OPEN but states the server is the authority', () => {
    renderDialog({ canCreate: false });

    expect(screen.getByRole('button', { name: 'Create case' })).toBeDisabled();
    expect(screen.getByText(/No CASE_OPEN permission/i)).toBeVisible();
    expect(screen.getByText(/server is the authority/i)).toBeVisible();
  });

  it('is read-only in REPLAY', () => {
    renderDialog({ mode: 'REPLAY', initialSpeciesIds: ['sp-1'] });

    expect(screen.getByText(/REPLAY is read-only/i)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Create case' })).toBeDisabled();
  });

  it('renders a missing species_lines response as UNKNOWN, not zero', async () => {
    mockFetch(() => {
      const payload = caseResponse();
      delete (payload as Partial<CaseRecordDetail>).species_lines;
      return respond(payload);
    });
    const user = userEvent.setup();
    renderDialog({ initialSpeciesIds: ['sp-1'] });

    await user.type(
      screen.getByLabelText(/Reason \(required/),
      'Storm damage assessment required.',
    );
    await user.click(screen.getByRole('button', { name: 'Create case' }));

    expect(
      await screen.findByText(/Species lines: UNKNOWN/),
    ).toBeVisible();
    expect(screen.queryByText(/0 species line/)).not.toBeInTheDocument();
  });

  it('traps Tab focus inside the dialog', async () => {
    const user = userEvent.setup();
    renderDialog({ initialSpeciesIds: ['sp-1'] });

    await user.type(
      screen.getByLabelText(/Reason \(required/),
      'Storm damage assessment required.',
    );
    const create = screen.getByRole('button', { name: 'Create case' });
    expect(create).toBeEnabled();
    create.focus();
    await user.tab();

    expect(
      screen.getByRole('button', { name: 'Close create case dialog' }),
    ).toHaveFocus();
  });

  it('renders a 403 refusal verbatim', async () => {
    mockFetch(() =>
      respond(
        {
          code: 'FORBIDDEN',
          message:
            'Role or region scope denies creation, or the account lacks the CASE_OPEN grant',
          request_id: 'req-403',
        },
        403,
      ),
    );
    const user = userEvent.setup();
    renderDialog({ initialSpeciesIds: ['sp-1'] });

    await user.type(
      screen.getByLabelText(/Reason \(required/),
      'Storm damage assessment required.',
    );
    await user.click(screen.getByRole('button', { name: 'Create case' }));

    expect(await screen.findByText('403 · FORBIDDEN')).toBeVisible();
    expect(
      screen.getByText(
        'Role or region scope denies creation, or the account lacks the CASE_OPEN grant',
      ),
    ).toBeVisible();
  });

  it('renders a duplicate-line 422 verbatim', async () => {
    mockFetch(() =>
      respond(
        {
          code: 'DUPLICATE_SPECIES_LINE',
          message:
            'The same species appears more than once in species_lines.',
        },
        422,
      ),
    );
    const user = userEvent.setup();
    renderDialog({ initialSpeciesIds: ['sp-1', 'sp-2'] });

    await user.type(
      screen.getByLabelText(/Reason \(required/),
      'Storm damage assessment required.',
    );
    await user.click(screen.getByRole('button', { name: 'Create case' }));

    expect(await screen.findByText('422 · DUPLICATE_SPECIES_LINE')).toBeVisible();
    expect(
      screen.getByText(
        'The same species appears more than once in species_lines.',
      ),
    ).toBeVisible();
  });

  it('sends additional species lines when the user adds them', async () => {
    const fetchMock = mockFetch(() => respond(caseResponse()));
    const user = userEvent.setup();
    renderDialog({ initialSpeciesIds: ['sp-1'] });

    await user.click(screen.getByRole('button', { name: 'Add species line' }));
    await user.selectOptions(
      screen.getByLabelText('Species for line 2'),
      'sp-2',
    );
    await user.type(
      screen.getByLabelText(/Reason \(required/),
      'Storm damage assessment required.',
    );
    await user.click(screen.getByRole('button', { name: 'Create case' }));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const [, init] = fetchMock.mock.calls[0]!;
    const body = JSON.parse(String(init?.body)) as {
      species_lines: Array<{ species_id: string }>;
    };
    expect(body.species_lines.map((line) => line.species_id)).toEqual([
      'sp-1',
      'sp-2',
    ]);
  });
});
