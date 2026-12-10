import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppRoutes } from '@/App';
import { currentLocation, renderWithProviders } from '@/test/render';
import {
  EMPTY_NOTE,
  PARTIAL_NOTE,
  REGION_IDS,
  errorResponse,
  jsonResponse,
} from '@/test/globalOverview';
import {
  CONTRACTOR_IDS,
  contractorRow,
  contractorsFixture,
  fixtureReference,
  stubReportsFetch,
} from '@/test/globalReports';

afterEach(() => {
  vi.unstubAllGlobals();
});

function renderContractors(route = '/global/contractors') {
  return renderWithProviders(<AppRoutes />, { route });
}

async function loadedTable() {
  return screen.findByRole('table', { name: 'Global contractors' });
}

describe('Global Contractors — derived history', () => {
  it('shows the success rate with its closed-case denominator', async () => {
    stubReportsFetch();
    renderContractors();
    await loadedTable();

    const row = screen.getByTestId(`contractor-row-${CONTRACTOR_IDS.alpha}`);
    expect(within(row).getByText('67% (2/3)')).toBeVisible();
    expect(within(row).getByText('3 closed cases')).toBeVisible();
    expect(within(row).getByText('12.5 m³')).toBeVisible();
    expect(within(row).getByText('SAM-AMZ')).toBeVisible();
    expect(within(row).getByText('APPROVED')).toBeVisible();
  });

  it('renders a contractor with no closed awarded case as UNKNOWN, never 0', async () => {
    stubReportsFetch();
    renderContractors();
    await loadedTable();

    const row = screen.getByTestId(`contractor-row-${CONTRACTOR_IDS.beta}`);
    expect(
      within(row).getByTestId(`contractor-rate-${CONTRACTOR_IDS.beta}`),
    ).toHaveTextContent('UNKNOWN');
    expect(
      within(row).getByTestId(`contractor-volume-${CONTRACTOR_IDS.beta}`),
    ).toHaveTextContent('UNKNOWN');
    expect(within(row).queryByText('0%')).not.toBeInTheDocument();
    expect(within(row).queryByText('n/a')).not.toBeInTheDocument();
  });

  it('opens a deep-linked detail with per-region history and recent closed cases', async () => {
    const user = userEvent.setup();
    const stub = stubReportsFetch();
    renderContractors();
    await loadedTable();

    await user.click(
      screen.getByRole('link', { name: 'Open contractor history for Alpha Salvage' }),
    );

    await waitFor(() =>
      expect(stub.calls.contractorDetail.at(-1)?.pathname).toBe(
        `/api/v1/overview/contractors/${CONTRACTOR_IDS.alpha}`,
      ),
    );
    expect(currentLocation()).toContain(`contractor=${CONTRACTOR_IDS.alpha}`);

    const detail = await screen.findByTestId('contractor-detail');
    expect(within(detail).getByText('Closed awarded cases')).toBeVisible();
    expect(within(detail).getByRole('table', { name: 'Contractor per-region history' })).toBeVisible();
    expect(
      within(detail).getByRole('link', { name: `Open case ${fixtureReference('9')} in SAM-AMZ` }),
    ).toHaveAttribute('href', '/r/SAM-AMZ/cases/case-9');
    expect(within(detail).getByText('Fictional data')).toBeVisible();

    await user.click(within(detail).getByRole('button', { name: 'Back to contractors' }));
    await waitFor(() => expect(currentLocation()).toBe('/global/contractors'));
    await loadedTable();
  });

  it('states that performance is context only and never eligibility', async () => {
    stubReportsFetch();
    renderContractors();
    await loadedTable();

    expect(screen.getAllByText(/context only/i).length).toBeGreaterThan(0);
    expect(
      screen.getByText(/never changes approval status, eligibility, shortlist rank/i),
    ).toBeVisible();
  });
});

describe('Global Contractors — filters and states', () => {
  it('sends q, approval status and region filters', async () => {
    const user = userEvent.setup();
    const stub = stubReportsFetch();
    renderContractors();
    await loadedTable();

    await user.type(screen.getByLabelText('Search'), 'alpha');
    await user.click(screen.getByRole('button', { name: 'Search' }));
    await waitFor(() =>
      expect(stub.calls.contractors.at(-1)?.searchParams.get('q')).toBe('alpha'),
    );

    await user.selectOptions(screen.getByLabelText('Approval status'), 'PENDING');
    await waitFor(() =>
      expect(stub.calls.contractors.at(-1)?.searchParams.get('approval_status')).toBe(
        'PENDING',
      ),
    );

    await user.selectOptions(screen.getByLabelText('Coverage region'), REGION_IDS['SAM-AMZ']!);
    await waitFor(() =>
      expect(stub.calls.contractors.at(-1)?.searchParams.get('region_id')).toBe(
        REGION_IDS['SAM-AMZ'],
      ),
    );
  });

  it('renders an explicit empty list', async () => {
    stubReportsFetch({
      contractors: () => jsonResponse(contractorsFixture({ items: [], total: 0 })),
    });
    renderContractors();

    expect(await screen.findByText('No contractor matches these filters')).toBeVisible();
  });

  it('labels a partial scope with the exact label and coverage note', async () => {
    stubReportsFetch();
    renderContractors('/global/contractors?mode=REPLAY');
    await loadedTable();

    expect(screen.getAllByText('Partial view — 2 of 5 regions').length).toBeGreaterThan(0);
    expect(screen.getByTestId('coverage-note')).toHaveTextContent(PARTIAL_NOTE);
  });

  it('renders the empty-scope note verbatim', async () => {
    stubReportsFetch({
      contractors: () =>
        jsonResponse(
          contractorsFixture({
            items: [],
            total: 0,
            scope: { regions_included: [], scope_complete: false, coverage_note: EMPTY_NOTE },
          }),
        ),
    });
    renderContractors();

    expect(await screen.findByTestId('empty-scope')).toBeVisible();
    expect(screen.getByText(EMPTY_NOTE)).toBeVisible();
  });

  it('shows a list error with retry', async () => {
    const user = userEvent.setup();
    let calls = 0;
    stubReportsFetch({
      contractors: () => {
        calls += 1;
        if (calls === 1) return errorResponse(500, 'Contractor service is down');
        return jsonResponse(
          contractorsFixture({ items: [contractorRow('one')], total: 1 }),
        );
      },
    });
    renderContractors();

    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText('Contractor service is down')).toBeVisible();
    await user.click(within(alert).getByRole('button', { name: 'Retry' }));
    await loadedTable();
  });

  it('renders a detail 404 message verbatim with a way back', async () => {
    stubReportsFetch({
      contractorDetail: () =>
        errorResponse(404, 'Contractor not found in the permitted regions'),
    });
    renderContractors('/global/contractors?contractor=unknown-id');

    const alert = await screen.findByRole('alert');
    expect(
      within(alert).getByText('Contractor not found in the permitted regions'),
    ).toBeVisible();
    expect(screen.getByRole('button', { name: 'Back to contractors' })).toBeVisible();
  });
});
