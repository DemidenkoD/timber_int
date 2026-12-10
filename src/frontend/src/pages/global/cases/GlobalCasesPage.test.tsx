import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppRoutes } from '@/App';
import {
  currentLocation,
  demoUser,
  makeAuthValue,
  renderWithProviders,
} from '@/test/render';
import { changePage, changeRow } from '@/changes/testFixtures';
import {
  EMPTY_NOTE,
  MUTATING_NAME,
  PARTIAL_NOTE,
  REGION_IDS,
  errorResponse,
  jsonResponse,
} from '@/test/globalOverview';
import {
  SPECIES_IDS,
  caseRow,
  casesFixture,
  fixtureReference,
  stubReportsFetch,
} from '@/test/globalReports';

afterEach(() => {
  vi.unstubAllGlobals();
});

function renderCases(
  route = '/global/cases',
  auth = makeAuthValue(),
) {
  return renderWithProviders(<AppRoutes />, { route, auth });
}

function jsonChangesResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: {
      'content-type': 'application/json',
      'x-request-id': 'changes-test',
    },
  });
}

/**
 * `stubReportsFetch` (shared fixture) serves only the reporting reads; the
 * change-log panel's `/changes` call is wrapped here without editing it.
 */
function stubReportsWithChanges() {
  const reports = stubReportsFetch();
  const changeCalls: URL[] = [];
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://localhost');
      if (url.pathname === '/api/v1/changes') {
        changeCalls.push(url);
        return jsonChangesResponse(
          changePage({
            mode: url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE',
            items: [changeRow()],
          }),
        );
      }
      return reports.fetchMock(input, init);
    },
  );
  vi.stubGlobal('fetch', fetchMock);
  return { ...reports, changeCalls };
}

function adminAuth() {
  return makeAuthValue({ user: { ...demoUser, roles: ['admin'] } });
}

function managerAuth() {
  return makeAuthValue({ user: { ...demoUser, roles: ['manager'] } });
}

async function loadedTable() {
  return screen.findByRole('table', { name: 'Global cases' });
}

describe('Global Cases — outcome switch and rows', () => {
  it('requests the derived outcome group and renders the server outcome verbatim', async () => {
    const stub = stubReportsFetch();
    renderCases();

    await loadedTable();
    expect(stub.calls.cases[0]?.searchParams.get('outcome_group')).toBe('ongoing');
    expect(screen.getByRole('button', { name: 'Ongoing' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    const row = screen.getByTestId('case-row-case-1');
    expect(within(row).getByText('ONGOING')).toBeVisible();
    expect(
      within(row).getByRole('link', { name: `Open case ${fixtureReference('1')} in SAM-AMZ` }),
    ).toHaveAttribute('href', '/r/SAM-AMZ/cases/case-1');

    // §4.5 / OD-20: the global row does not carry confidence, updated time or
    // species names, so those columns are omitted rather than filled.
    expect(screen.getByRole('columnheader', { name: 'Priority' })).toBeVisible();
    expect(
      screen.queryByRole('columnheader', { name: /confidence/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText('confidence UNKNOWN')).not.toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Species line ids' })).toBeVisible();
    expect(screen.getByRole('columnheader', { name: 'Owner id' })).toBeVisible();
  });

  it('offers no mutating control and issues only GET requests to /overview', async () => {
    const stub = stubReportsFetch();
    renderCases();
    await loadedTable();

    const controls = [
      ...screen.getAllByRole('button'),
      ...screen.getAllByRole('link'),
    ];
    expect(
      controls.filter((control) => MUTATING_NAME.test(control.textContent ?? '')),
    ).toEqual([]);

    const calls = stub.fetchMock.mock.calls as unknown as Array<
      [string, RequestInit | undefined]
    >;
    const overviewCalls = calls.filter(([input]) => String(input).includes('/overview/'));
    expect(overviewCalls.length).toBeGreaterThan(0);
    for (const [, init] of overviewCalls) {
      expect(init?.method ?? 'GET').toBe('GET');
    }
  });

  it('switches to Failed, requests outcome_group=failed and does not re-derive it from status', async () => {
    const user = userEvent.setup();
    const stub = stubReportsFetch({
      cases: () =>
        jsonResponse(
          casesFixture({
            outcomeGroup: 'failed',
            items: [
              caseRow('3', {
                status: 'CLOSED',
                outcome: 'FAILED',
                closed_at: '2026-12-03T10:00:00Z',
                acquired_volume_m3: 0,
              }),
            ],
          }),
        ),
    });
    renderCases();
    await loadedTable();

    await user.click(screen.getByRole('button', { name: 'Failed' }));

    await waitFor(() => expect(currentLocation()).toBe('/global/cases?outcome_group=failed'));
    await waitFor(() =>
      expect(stub.calls.cases.at(-1)?.searchParams.get('outcome_group')).toBe('failed'),
    );

    const row = await screen.findByTestId('case-row-case-3');
    expect(within(row).getByText('FAILED')).toBeVisible();
    expect(within(row).getByText('Closed')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Failed' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
  });

  it('requests the next page and reports the row window from the envelope', async () => {
    const user = userEvent.setup();
    const stub = stubReportsFetch({
      cases: (url) => {
        const page = Number.parseInt(url.searchParams.get('page') ?? '1', 10);
        return jsonResponse(
          casesFixture({
            page,
            total: 30,
            items: [caseRow(`page-${page}`, { case_key: `CASE-P${page}` })],
          }),
        );
      },
    });
    renderCases();
    await loadedTable();

    expect(screen.getByText(/Rows 1–25 of 30/)).toBeVisible();
    await user.click(screen.getByRole('button', { name: 'Next page' }));

    await waitFor(() =>
      expect(stub.calls.cases.at(-1)?.searchParams.get('page')).toBe('2'),
    );
    await screen.findByTestId('case-row-case-page-2');
    expect(await screen.findByText(/Rows 26–30 of 30/)).toBeVisible();
  });

  it('renders a missing award as UNKNOWN and keeps the contractor name when present', async () => {
    stubReportsFetch();
    renderCases();
    await loadedTable();

    const first = screen.getByTestId('case-row-case-1');
    expect(within(first).getByText('UNKNOWN')).toBeVisible();
    expect(within(first).queryByText(/not required/i)).not.toBeInTheDocument();

    const second = screen.getByTestId('case-row-case-2');
    expect(within(second).getByText('Alpha Salvage')).toBeVisible();
    expect(within(second).getByText('2 lines: aaaaaaaa…, bbbbbbbb…')).toBeVisible();
  });

  it('sends region_id and species_id filters and resets the page', async () => {
    const user = userEvent.setup();
    const stub = stubReportsFetch();
    renderCases('/global/cases?page=3');
    await loadedTable();

    await user.selectOptions(
      screen.getByLabelText('Region'),
      REGION_IDS['LAT-GULF']!,
    );
    await waitFor(() =>
      expect(stub.calls.cases.at(-1)?.searchParams.get('region_id')).toBe(
        REGION_IDS['LAT-GULF'],
      ),
    );
    expect(stub.calls.cases.at(-1)?.searchParams.get('page')).toBe('1');
    expect(currentLocation()).not.toContain('page=3');

    await user.type(screen.getByLabelText('Species ID (UUID)'), SPECIES_IDS.teak);
    await user.click(screen.getByRole('button', { name: 'Apply' }));
    await waitFor(() =>
      expect(stub.calls.cases.at(-1)?.searchParams.get('species_id')).toBe(
        SPECIES_IDS.teak,
      ),
    );
  });
});

describe('Global Cases — states', () => {
  it('renders an explicit empty result, never an all-clear', async () => {
    stubReportsFetch({
      cases: () =>
        jsonResponse(casesFixture({ items: [], total: 0, outcomeGroup: 'ongoing' })),
    });
    renderCases();

    expect(
      await screen.findByText('No ongoing case in this reporting scope'),
    ).toBeVisible();
    expect(screen.getAllByText(/not an all-clear/i).length).toBeGreaterThan(0);
  });

  it('labels a partial scope with the exact label and the server coverage note', async () => {
    stubReportsFetch();
    renderCases('/global/cases?mode=REPLAY');
    await loadedTable();

    expect(screen.getAllByText('Partial view — 2 of 5 regions').length).toBeGreaterThan(0);
    expect(screen.getByTestId('coverage-note')).toHaveTextContent(PARTIAL_NOTE);
    expect(screen.getAllByText('REPLAY').length).toBeGreaterThan(0);

    const row = screen.getByTestId('case-row-case-1');
    expect(
      within(row).getByRole('link', { name: `Open case ${fixtureReference('1')} in SAM-AMZ` }),
    ).toHaveAttribute('href', '/r/SAM-AMZ/cases/case-1?mode=REPLAY');
  });

  it('shows an error with a retry that re-requests the list', async () => {
    const user = userEvent.setup();
    let calls = 0;
    stubReportsFetch({
      cases: () => {
        calls += 1;
        if (calls === 1) return errorResponse(500, 'Cases service is down');
        return jsonResponse(casesFixture());
      },
    });
    renderCases();

    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText('Cases service is down')).toBeVisible();
    await user.click(within(alert).getByRole('button', { name: 'Retry' }));

    await loadedTable();
  });

  it('derives the partial-scope denominator from the coverage note, not a seed count', async () => {
    stubReportsFetch({
      cases: () =>
        jsonResponse(
          casesFixture({
            scope: {
              coverage_note:
                'Reporting is limited to 2 of 4 operational regions; absence of a row is not an all-clear.',
            },
          }),
        ),
    });
    renderCases();
    await loadedTable();

    expect(screen.getAllByText('Partial view — 2 of 4 regions').length).toBeGreaterThan(0);
    expect(screen.getByTestId('coverage-note')).toHaveTextContent('limited to 2 of 4');
  });

  it('renders the empty-scope note verbatim and no table', async () => {
    stubReportsFetch({
      cases: () =>
        jsonResponse(
          casesFixture({
            items: [],
            total: 0,
            scope: { regions_included: [], scope_complete: false, coverage_note: EMPTY_NOTE },
          }),
        ),
    });
    renderCases();

    expect(await screen.findByTestId('empty-scope')).toBeVisible();
    expect(screen.getByText(EMPTY_NOTE)).toBeVisible();
    expect(screen.queryByRole('table', { name: 'Global cases' })).not.toBeInTheDocument();
  });
});

describe('Global Cases — change log footer', () => {
  it('shows the section Change log trigger to an ADMIN and opens the case-filtered panel', async () => {
    const stub = stubReportsWithChanges();
    const user = userEvent.setup();
    renderCases('/global/cases', adminAuth());
    await loadedTable();

    await user.click(screen.getByRole('button', { name: 'Change log' }));

    const dialog = await screen.findByRole('dialog', {
      name: /case change log/i,
    });
    expect(await within(dialog).findByText('ops.manager')).toBeInTheDocument();
    await waitFor(() => expect(stub.changeCalls).toHaveLength(1));
    expect(stub.changeCalls[0]?.searchParams.get('entity_type')).toBe('case');
    expect(stub.changeCalls[0]?.searchParams.get('mode')).toBe('LIVE');
  });

  it('shows the section Change log trigger to a MANAGER', async () => {
    stubReportsFetch();
    renderCases('/global/cases', managerAuth());
    await loadedTable();
    expect(
      screen.getByRole('button', { name: 'Change log' }),
    ).toBeInTheDocument();
  });

  it('does not show the Change log trigger to a SPECIALIST', async () => {
    stubReportsFetch();
    renderCases();
    await loadedTable();
    expect(
      screen.queryByRole('button', { name: 'Change log' }),
    ).not.toBeInTheDocument();
  });
});
