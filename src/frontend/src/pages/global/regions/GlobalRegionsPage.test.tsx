import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppRoutes } from '@/App';
import { SEEDED_REGIONS } from '@/lib/regions';
import { currentLocation, renderWithProviders } from '@/test/render';
import {
  COMPLETE_NOTE,
  EMPTY_NOTE,
  MUTATING_NAME,
  PARTIAL_NOTE,
  REGION_IDS,
  defaultScopeRows,
  errorResponse,
  jsonResponse,
  regionRow,
  regionsFixture,
  stubGlobalFetch,
  totals,
} from '@/test/globalOverview';

afterEach(() => {
  vi.unstubAllGlobals();
});

function renderRegions(route = '/global/regions') {
  return renderWithProviders(<AppRoutes />, { route });
}

async function loadedTable() {
  return screen.findByRole('table', { name: 'Region activity' });
}

const scopeSection = () => screen.getByRole('region', { name: 'Reporting scope' });
const periodSection = () => screen.getByRole('region', { name: 'Reporting period' });

describe('Global Regions — the per-region overview', () => {
  it('renders the Overview region activity rows directly without calling /overview/overview', async () => {
    const stub = stubGlobalFetch();
    const user = userEvent.setup();
    renderRegions();

    expect(
      screen.getByRole('heading', { name: 'Global regions', level: 1 }),
    ).toBeVisible();
    // Same read-only eyebrow and description style as the other global pages.
    expect(screen.getByText('Global reporting · read-only')).toBeVisible();
    await user.click(screen.getByRole('button', { name: 'About Global regions' }));
    expect(
      screen.getByText(/A region row opens its workspace; nothing here mutates data/),
    ).toBeVisible();

    const table = await loadedTable();
    // Exactly the server rows the Overview renders for the same period.
    expect(within(table).getByTestId('region-row-SAM-AMZ')).toBeVisible();
    expect(within(table).getByTestId('region-row-LAT-GULF')).toBeVisible();
    expect(stub.calls.overview).toHaveLength(0);
    expect(stub.calls.regions).toHaveLength(1);
    expect(stub.calls.regions[0]?.pathname).toBe('/api/v1/overview/regions');
    expect(stub.calls.regions[0]?.searchParams.get('period')).toBe('MONTH');
    expect(stub.calls.regions[0]?.searchParams.get('period_start')).toBeNull();

    expect(
      within(periodSection()).getByText(/applies to the region activity table\./),
    ).toBeVisible();
    expect(screen.getByText(/Read-only surface: the global tab issues/)).toBeVisible();
    expect(screen.getByText(/Global regions report generated/)).toBeVisible();
  });

  it('has its own month/quarter/year selector, defaulting to the server month', async () => {
    const stub = stubGlobalFetch();
    renderRegions();
    await loadedTable();

    expect(screen.getByRole('button', { name: 'Month' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(
      within(periodSection()).getByText(/2026-12-01 → 2026-12-31/),
    ).toBeVisible();

    await userEvent.setup().click(screen.getByRole('button', { name: 'Quarter' }));

    expect(currentLocation()).toContain('period=QUARTER');
    await waitFor(() => expect(stub.calls.regions).toHaveLength(2));
    expect(stub.calls.overview).toHaveLength(0);
    expect(stub.calls.regions[1]?.searchParams.get('period')).toBe('QUARTER');
    expect(stub.calls.regions[1]?.searchParams.get('period_start')).toBeNull();
    const amazon = await screen.findByTestId('region-row-SAM-AMZ');
    await waitFor(() => expect(within(amazon).getByText('250 m³')).toBeVisible());
  });

  it('labels a partial union with "Partial view — n of m regions" and the server note verbatim', async () => {
    stubGlobalFetch();
    renderRegions();
    await loadedTable();

    // The header badge and the scope banner both carry the §3 label.
    expect(screen.getAllByText('Partial view — 2 of 5 regions').length).toBeGreaterThan(0);
    expect(
      within(scopeSection()).getByText('Partial view — 2 of 5 regions'),
    ).toBeVisible();
    expect(screen.getByTestId('coverage-note').textContent).toBe(PARTIAL_NOTE);
    expect(
      within(scopeSection()).getByTestId(`scope-region-${REGION_IDS['SAM-AMZ']!}`),
    ).toHaveTextContent('SAM-AMZ');
    expect(
      within(scopeSection()).getByText(/not a global portfolio total/i),
    ).toBeVisible();
  });

  it('shows a complete scope without a partial label', async () => {
    const allIds = SEEDED_REGIONS.map((region) => REGION_IDS[region.code]!);
    const allRows = SEEDED_REGIONS.map((region) => regionRow(region.code));
    const stub = stubGlobalFetch({
      regions: () =>
        jsonResponse(
          regionsFixture({
            items: allRows,
            scope: {
              regions_included: allIds,
              scope_complete: true,
              coverage_note: COMPLETE_NOTE,
            },
          }),
        ),
    });
    renderRegions();
    const table = await loadedTable();

    expect(stub.calls.overview).toHaveLength(0);
    expect(screen.queryByText(/Partial view —/)).not.toBeInTheDocument();
    expect(screen.getByTestId('coverage-note').textContent).toBe(COMPLETE_NOTE);
    expect(within(table).getAllByTestId(/^region-row-/)).toHaveLength(5);
  });

  it('renders an empty scope from /overview/regions as an explicit empty state', async () => {
    const stub = stubGlobalFetch({
      regions: () =>
        jsonResponse(
          regionsFixture({
            items: [],
            scope: {
              regions_included: [],
              scope_complete: true,
              coverage_note: EMPTY_NOTE,
            },
          }),
        ),
    });
    renderRegions();

    const empty = await screen.findByTestId('empty-scope');
    expect(within(empty).getByText(EMPTY_NOTE)).toBeVisible();
    expect(screen.getByText(/This report is empty, not an all-clear/)).toBeVisible();
    expect(
      screen.queryByRole('table', { name: 'Region activity' }),
    ).not.toBeInTheDocument();
    expect(stub.calls.overview).toHaveLength(0);
    expect(stub.calls.regions).toHaveLength(1);
  });

  it('keeps UNKNOWN success rate and non-m³ progress explicit, never zero', async () => {
    stubGlobalFetch();
    renderRegions();
    await loadedTable();

    expect(screen.getByTestId('success-rate-LAT-GULF')).toHaveTextContent('UNKNOWN');
    const gulf = screen.getByTestId('region-row-LAT-GULF');
    // progress_state UNKNOWN blanks target/received/potential with a dash.
    expect(within(gulf).getAllByText('—').length).toBeGreaterThanOrEqual(3);
    expect(within(gulf).queryByText('0 m³')).not.toBeInTheDocument();
  });
});

describe('Global Regions — table structure and visual signals', () => {
  it('renders grouped colgroup headers and sticky row headers for regions', async () => {
    stubGlobalFetch();
    renderRegions();
    const table = await loadedTable();

    const casesGroup = within(table).getByRole('columnheader', { name: 'Cases' });
    expect(casesGroup).toHaveAttribute('scope', 'colgroup');
    expect(casesGroup).toHaveAttribute('colspan', '5');

    const ordersGroup = within(table).getByRole('columnheader', {
      name: 'Regional orders',
    });
    expect(ordersGroup).toHaveAttribute('scope', 'colgroup');
    expect(ordersGroup).toHaveAttribute('colspan', '4');

    const alertsGroup = within(table).getByRole('columnheader', {
      name: 'Alerts & activity',
    });
    expect(alertsGroup).toHaveAttribute('scope', 'colgroup');
    expect(alertsGroup).toHaveAttribute('colspan', '3');

    const regionCol = within(table).getByRole('columnheader', {
      name: 'Region',
    });
    expect(regionCol).toHaveAttribute('rowspan', '2');

    const amazonRow = within(table).getByTestId('region-row-SAM-AMZ');
    const rowHeader = within(amazonRow).getByRole('rowheader');
    expect(rowHeader).toHaveAttribute('scope', 'row');
    expect(rowHeader).toHaveClass('sticky', 'left-0');
    expect(rowHeader).toHaveTextContent('Amazon');
    expect(rowHeader).toHaveTextContent('SAM-AMZ');
  });

  it('shows an OVER badge on Potential m³ when remaining_volume_m3 is negative', async () => {
    stubGlobalFetch({
      regions: () =>
        jsonResponse(
          regionsFixture({
            items: [
              regionRow('SAM-AMZ', {
                orders: totals({
                  target_volume_m3: 100,
                  received_volume_m3: 80,
                  potential_volume_m3: 35,
                  remaining_volume_m3: -15,
                }),
              }),
              regionRow('LAT-GULF', {
                orders: totals({
                  target_volume_m3: 50,
                  received_volume_m3: 10,
                  potential_volume_m3: 10,
                  remaining_volume_m3: 30,
                }),
              }),
            ],
          }),
        ),
    });
    renderRegions();
    const table = await loadedTable();

    const amazonRow = within(table).getByTestId('region-row-SAM-AMZ');
    const overBadge = within(amazonRow).getByText('OVER');
    expect(overBadge).toBeVisible();
    expect(overBadge).toHaveAttribute(
      'title',
      'Remaining: -15 m³ (over target)',
    );

    const gulfRow = within(table).getByTestId('region-row-LAT-GULF');
    expect(within(gulfRow).queryByText('OVER')).not.toBeInTheDocument();
  });
});

describe('Global Regions — honesty about incomplete data', () => {
  it('names an included region whose row the server did not return', async () => {
    const indiaId = REGION_IDS['IND-WGH']!;
    stubGlobalFetch({
      regions: () =>
        jsonResponse(
          regionsFixture({
            items: defaultScopeRows().filter((row) => row.region_code === 'SAM-AMZ'),
            scope: { regions_included: [REGION_IDS['SAM-AMZ']!, indiaId] },
          }),
        ),
    });
    renderRegions();
    await loadedTable();

    expect(
      screen.getByRole('heading', { name: 'Region rows incomplete' }),
    ).toBeVisible();
    expect(screen.getAllByText('IND-WGH').length).toBeGreaterThan(0);
  });

  it('withholds a row outside the envelope scope and says so', async () => {
    stubGlobalFetch({
      regions: () =>
        jsonResponse(
          regionsFixture({ items: [...defaultScopeRows(), regionRow('SEA-ISL')] }),
        ),
    });
    renderRegions();
    const table = await loadedTable();

    expect(
      screen.getByRole('heading', {
        name: 'Rows outside the reporting scope were withheld',
      }),
    ).toBeVisible();
    expect(within(table).queryByTestId('region-row-SEA-ISL')).not.toBeInTheDocument();
  });

  it('shows an error state when /overview/regions fails and retries the report', async () => {
    const user = userEvent.setup();
    const stub = stubGlobalFetch({
      regions: (_url, call) =>
        call === 1
          ? errorResponse(503, 'The reporting service is unavailable.')
          : jsonResponse(regionsFixture()),
    });
    renderRegions();

    const alert = await screen.findByRole('alert');
    expect(
      within(alert).getByRole('heading', {
        name: 'Global regions could not be loaded',
      }),
    ).toBeVisible();
    expect(within(alert).getByText('req-error')).toBeVisible();
    expect(stub.calls.overview).toHaveLength(0);

    await user.click(within(alert).getByRole('button', { name: 'Retry' }));
    await loadedTable();
    expect(stub.calls.overview).toHaveLength(0);
    expect(stub.calls.regions).toHaveLength(2);
  });
});

describe('Global Regions — sortable, drill-through and read-only', () => {
  it('sorts by a column without changing the rendered rows and announces the sort', async () => {
    const user = userEvent.setup();
    stubGlobalFetch();
    renderRegions();
    const table = await loadedTable();

    const bodyRows = () =>
      within(table)
        .getAllByRole('row')
        .slice(2)
        .map((row) => row.textContent ?? '');

    // Default sort is region code ascending.
    expect(bodyRows()[0]).toContain('LAT-GULF');

    await user.click(screen.getByRole('button', { name: 'Sort by open cases' }));
    expect(bodyRows()[0]).toContain('SAM-AMZ');
    expect(
      within(table)
        .getByRole('columnheader', { name: /Open cases/ })
        .getAttribute('aria-sort'),
    ).toBe('descending');
    expect(
      screen.getByText('Sorted by Open cases, desc, 2 rows'),
    ).toHaveAttribute('role', 'status');
  });

  it('drills through to the region workspace and filtered lists, never to a mixed-region detail', async () => {
    stubGlobalFetch();
    renderRegions();
    const table = await loadedTable();

    expect(
      screen.getByRole('link', { name: 'Open Amazon workspace' }),
    ).toHaveAttribute('href', '/r/SAM-AMZ/workspace');
    expect(
      screen.getByRole('link', { name: 'Open successful cases in Amazon' }),
    ).toHaveAttribute('href', '/r/SAM-AMZ/cases?outcome_group=success');
    expect(
      screen.getByRole('link', { name: 'Open impactful alerts in Amazon' }),
    ).toHaveAttribute('href', '/r/SAM-AMZ/alerts?tier=IMPACTFUL');
    for (const link of within(table).getAllByRole('link')) {
      expect(link.getAttribute('href')?.startsWith('/r/')).toBe(true);
    }
  });

  it('carries REPLAY mode to the region read and to every drill-through link', async () => {
    const stub = stubGlobalFetch();
    renderRegions('/global/regions?mode=REPLAY');
    await loadedTable();

    expect(stub.calls.overview).toHaveLength(0);
    expect(stub.calls.regions[0]?.searchParams.get('mode')).toBe('REPLAY');
    expect(screen.getAllByText('REPLAY').length).toBeGreaterThan(0);
    expect(
      screen.getByRole('link', { name: 'Open Amazon workspace' }).getAttribute('href'),
    ).toContain('mode=REPLAY');
  });

  it('offers no mutation control anywhere on the page', async () => {
    stubGlobalFetch();
    renderRegions();
    await loadedTable();

    expect(
      screen.queryByRole('button', { name: MUTATING_NAME }),
    ).not.toBeInTheDocument();
  });
});
