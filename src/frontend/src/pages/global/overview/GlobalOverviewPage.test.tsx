import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppRoutes } from '@/App';
import { SEEDED_REGIONS } from '@/lib/regions';
import type { OverviewRegionRow } from '@/lib/apiGlobal';
import { renderWithProviders } from '@/test/render';
import {
  COMPLETE_NOTE,
  EMPTY_NOTE,
  MUTATING_NAME,
  PARTIAL_NOTE,
  REGION_IDS,
  defaultScopeRows,
  errorResponse,
  jsonResponse,
  overviewFixture,
  regionRow,
  regionsFixture,
  stubGlobalFetch,
  stockTotals,
} from '@/test/globalOverview';

afterEach(() => {
  vi.unstubAllGlobals();
});

function renderOverview(route = '/global/overview') {
  return renderWithProviders(<AppRoutes />, { route });
}

async function loadedTable() {
  return screen.findByRole('table', { name: 'Region activity' });
}

const scopeSection = () => screen.getByRole('region', { name: 'Reporting scope' });

/** Strip the retired v0.2 ledger fields so the table renders the v0.3 columns. */
function v3Row(row: OverviewRegionRow): OverviewRegionRow {
  const copy = { ...row };
  delete copy.orders;
  delete copy.open_orders;
  return copy;
}

function v3Rows(): OverviewRegionRow[] {
  return defaultScopeRows().map(v3Row);
}

describe('Global Overview — shell and structure', () => {
  it('keeps one destination switcher and renders the global sections as local navigation', async () => {
    stubGlobalFetch();
    renderOverview();

    expect(screen.getByText('Loading global overview')).toBeVisible();
    await loadedTable();

    const destinations = screen.getByRole('tablist', { name: 'Destinations' });
    const tabs = within(destinations).getAllByRole('tab');
    expect(tabs).toHaveLength(SEEDED_REGIONS.length + 1);
    expect(within(destinations).getByRole('tab', { name: /Global/ })).toHaveAttribute(
      'aria-selected',
      'true',
    );

    const panel = screen.getByRole('tabpanel', { name: /Global/ });
    const sections = within(panel).getByRole('navigation', { name: 'Global sections' });
    expect(within(sections).getByRole('link', { name: 'Overview' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(within(sections).queryByRole('tablist')).not.toBeInTheDocument();
  });

  it('labels the report with generated_at, mode and a point-in-time stock block', async () => {
    stubGlobalFetch();
    renderOverview();
    await loadedTable();

    expect(screen.getByText(/Report generated 2026-12-07 10:00 UTC/)).toBeVisible();
    expect(screen.getAllByText('LIVE').length).toBeGreaterThan(0);
    expect(screen.getByText(/Point-in-time current state/)).toBeVisible();
    // v0.3 is not period-scoped on this screen.
    expect(
      screen.queryByRole('region', { name: 'Reporting period' }),
    ).not.toBeInTheDocument();
  });

  it('propagates REPLAY mode to every read and to the drill-through links', async () => {
    const stub = stubGlobalFetch();
    renderOverview('/global/overview?mode=REPLAY');
    await loadedTable();

    expect(stub.calls.overview[0]?.searchParams.get('mode')).toBe('REPLAY');
    expect(stub.calls.regions[0]?.searchParams.get('mode')).toBe('REPLAY');
    expect(stub.calls.regions[0]?.searchParams.get('period')).toBeNull();
    expect(stub.calls.directory[0]?.searchParams.get('mode')).toBe('REPLAY');
    expect(screen.getAllByText('REPLAY').length).toBeGreaterThan(0);

    const link = screen.getByRole('link', { name: 'Open Amazon workspace' });
    expect(link.getAttribute('href')).toContain('mode=REPLAY');
  });
});

describe('Global Overview — stockpile block', () => {
  it('renders desired, in stock, on the road, potential and to acquire', async () => {
    stubGlobalFetch({
      overview: () =>
        jsonResponse(
          overviewFixture({
            stock: stockTotals({
              desired_m3: 60,
              in_stock_m3: 20,
              on_the_road_m3: 5,
              potential_m3: 4,
              to_acquire_m3: 35,
            }),
          }),
        ),
    });
    renderOverview();
    const block = await screen.findByTestId('stockpile-block');

    expect(within(block).getByText('Desired')).toBeVisible();
    expect(within(block).getByText('60 m³')).toBeVisible();
    expect(within(block).getByText('In stock')).toBeVisible();
    expect(within(block).getByText('20 m³')).toBeVisible();
    expect(within(block).getByText('On the road')).toBeVisible();
    expect(within(block).getByText('5 m³')).toBeVisible();
    expect(within(block).getByText('Potential')).toBeVisible();
    expect(within(block).getByText('4 m³')).toBeVisible();
    expect(within(block).getByText('To acquire')).toBeVisible();
    expect(within(block).getByText('35 m³')).toBeVisible();
  });

  it('never adds potential to in stock and never subtracts potential from the gap', async () => {
    stubGlobalFetch({
      overview: () =>
        jsonResponse(
          overviewFixture({
            stock: stockTotals({
              desired_m3: 60,
              in_stock_m3: 20,
              on_the_road_m3: 5,
              potential_m3: 4,
              to_acquire_m3: 35,
            }),
          }),
        ),
    });
    renderOverview();
    const block = await screen.findByTestId('stockpile-block');

    // in stock + potential would be 24 m³; it must never appear as a total.
    expect(within(block).queryByText('24 m³')).not.toBeInTheDocument();
    // desired − in stock − potential would be 36; potential is not subtracted.
    expect(within(block).queryByText('36 m³')).not.toBeInTheDocument();
  });

  it('shows a negative to acquire as Surplus with its signed figure, never clamped', async () => {
    stubGlobalFetch({
      overview: () =>
        jsonResponse(
          overviewFixture({
            stock: stockTotals({ to_acquire_m3: -12.5 }),
          }),
        ),
    });
    renderOverview();
    const block = await screen.findByTestId('stockpile-block');

    expect(within(block).getByText('Surplus 12.5 m³')).toBeVisible();
    expect(within(block).queryByText('0 m³')).not.toBeInTheDocument();
  });

  it('renders a missing stock figure as UNKNOWN, never zero', async () => {
    stubGlobalFetch({
      overview: () =>
        jsonResponse(
          overviewFixture({
            stock: {
              desired_m3: null,
              in_stock_m3: null,
              to_acquire_m3: null,
            } as never,
          }),
        ),
    });
    renderOverview();
    const block = await screen.findByTestId('stockpile-block');

    expect(within(block).getAllByText('UNKNOWN').length).toBeGreaterThanOrEqual(3);
    expect(within(block).queryByText('0 m³')).not.toBeInTheDocument();
  });

  it('discloses unattributed acquired volume rather than guessing a species', async () => {
    stubGlobalFetch({
      overview: () =>
        jsonResponse(
          overviewFixture({
            stock: stockTotals({
              unattributed_closed_cases: 1,
              unattributed_acquired_m3: 7.5,
            }),
          }),
        ),
    });
    renderOverview();
    const block = await screen.findByTestId('stockpile-block');

    expect(within(block).getByText(/Unattributed acquired volume/)).toBeVisible();
    expect(within(block).getByText(/7.5 m³/)).toBeVisible();
  });

  it('replaces the retired order KPI with the species-with-gap count', async () => {
    stubGlobalFetch();
    renderOverview();
    await loadedTable();

    expect(screen.queryByText('Orders without m³ progress')).not.toBeInTheDocument();
    expect(screen.queryByText('Open orders')).not.toBeInTheDocument();
    expect(screen.getByText('Species with stock gap')).toBeVisible();
    expect(screen.getByText(/count of species, never a quantity/)).toBeVisible();
  });
});

describe('Global Overview — scope', () => {
  it('shows the persistent partial label and the server coverage note verbatim', async () => {
    stubGlobalFetch();
    renderOverview();
    await loadedTable();

    expect(
      screen.getAllByText('Partial view — 2 of 5 regions').length,
    ).toBeGreaterThan(0);
    expect(screen.getByTestId('coverage-note').textContent).toBe(PARTIAL_NOTE);
    expect(
      within(scopeSection()).getByTestId(`scope-region-${REGION_IDS['SAM-AMZ']!}`),
    ).toHaveTextContent('SAM-AMZ');
  });

  it('does not show a partial label for a complete admin/manager scope', async () => {
    const allIds = SEEDED_REGIONS.map((region) => REGION_IDS[region.code]!);
    const allRows = v3Rows();
    stubGlobalFetch({
      overview: () =>
        jsonResponse(
          overviewFixture({
            scope: {
              regions_included: allIds,
              scope_complete: true,
              coverage_note: COMPLETE_NOTE,
            },
          }),
        ),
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
    renderOverview();
    await loadedTable();

    expect(screen.queryByText(/Partial view —/)).not.toBeInTheDocument();
    expect(screen.getByTestId('coverage-note').textContent).toBe(COMPLETE_NOTE);
  });

  it('renders an empty scope as an explicit empty state without fetching rows', async () => {
    const stub = stubGlobalFetch({
      overview: () =>
        jsonResponse(
          overviewFixture({
            scope: {
              regions_included: [],
              scope_complete: true,
              coverage_note: EMPTY_NOTE,
            },
            kpis: { regions_included: 0 },
          }),
        ),
    });
    renderOverview();

    const empty = await screen.findByTestId('empty-scope');
    expect(within(empty).getByText(EMPTY_NOTE)).toBeVisible();
    expect(
      screen.queryByRole('table', { name: 'Region activity' }),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/The global report is empty, not an all-clear/)).toBeVisible();
    expect(stub.calls.regions).toHaveLength(0);
  });

  it('renders an UNKNOWN code for an included region id outside the region directory', async () => {
    const unknownId = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';
    stubGlobalFetch({
      overview: () =>
        jsonResponse(
          overviewFixture({
            scope: { regions_included: [REGION_IDS['SAM-AMZ']!, unknownId] },
          }),
        ),
    });
    renderOverview();
    await loadedTable();

    expect(screen.getByTestId(`scope-region-${unknownId}`)).toHaveTextContent(
      'UNKNOWN',
    );
  });
});

describe('Global Overview — region activity table', () => {
  it('renders v0.3 rows without a regional order ledger', async () => {
    stubGlobalFetch({ regions: () => jsonResponse(regionsFixture({ items: v3Rows() })) });
    renderOverview();
    const table = await loadedTable();

    expect(
      within(table).queryByRole('columnheader', { name: 'Regional orders' }),
    ).not.toBeInTheDocument();
    expect(
      within(table).getByRole('columnheader', { name: 'Species with stock gap (global)' }),
    ).toBeVisible();
    expect(screen.getAllByText(/global gap · not a regional quantity/).length).toBeGreaterThan(0);
  });

  it('renders a null success rate as UNKNOWN and a known rate with its denominator', async () => {
    stubGlobalFetch({ regions: () => jsonResponse(regionsFixture({ items: v3Rows() })) });
    renderOverview();
    await loadedTable();

    expect(screen.getByTestId('success-rate-LAT-GULF')).toHaveTextContent('UNKNOWN');
    const known = screen.getByTestId('success-rate-SAM-AMZ');
    expect(known).toHaveTextContent('67%');
    expect(known).toHaveTextContent('(2/3)');
  });

  it('sorts by open cases and keeps UNKNOWN success rates last', async () => {
    const user = userEvent.setup();
    stubGlobalFetch({ regions: () => jsonResponse(regionsFixture({ items: v3Rows() })) });
    renderOverview();
    const table = await loadedTable();

    const bodyRows = () =>
      within(table)
        .getAllByTestId(/^region-row-/)
        .map((row) => row.textContent ?? '');

    expect(bodyRows()[0]).toContain('LAT-GULF');
    await user.click(screen.getByRole('button', { name: 'Sort by open cases' }));
    expect(bodyRows()[0]).toContain('SAM-AMZ');

    await user.click(screen.getByRole('button', { name: 'Sort by success rate' }));
    await user.click(screen.getByRole('button', { name: 'Sort by success rate' }));
    expect(bodyRows()[0]).toContain('SAM-AMZ');
  });

  it('links a region row to the workspace and the stock gap count to the region stockpile', async () => {
    stubGlobalFetch({ regions: () => jsonResponse(regionsFixture({ items: v3Rows() })) });
    renderOverview();
    await loadedTable();

    expect(
      screen.getByRole('link', { name: 'Open Amazon workspace' }),
    ).toHaveAttribute('href', '/r/SAM-AMZ/workspace');
    expect(
      screen.getByRole('link', { name: 'Open ongoing cases in Amazon' }),
    ).toHaveAttribute('href', '/r/SAM-AMZ/cases?outcome_group=ongoing');
    const stockpile = screen.getByRole('link', {
      name: 'Open the stockpile for Amazon',
    });
    expect(stockpile.getAttribute('href')).toBe('/r/SAM-AMZ/stockpile');
    expect(stockpile.getAttribute('href')).not.toContain('/demands');
  });

  it('offers no mutating control and every drill-through link stays in a region surface', async () => {
    stubGlobalFetch({ regions: () => jsonResponse(regionsFixture({ items: v3Rows() })) });
    renderOverview();
    const table = await loadedTable();

    expect(screen.queryByRole('button', { name: MUTATING_NAME })).not.toBeInTheDocument();
    for (const link of within(table).getAllByRole('link')) {
      expect(link.getAttribute('href')?.startsWith('/r/')).toBe(true);
    }
    expect(screen.getByText(/Read-only surface: no create, edit, transition/)).toBeVisible();
  });

  it('names included regions whose row is missing instead of hiding them', async () => {
    const indiaId = REGION_IDS['IND-WGH']!;
    stubGlobalFetch({
      overview: () =>
        jsonResponse(
          overviewFixture({
            scope: { regions_included: [REGION_IDS['SAM-AMZ']!, indiaId] },
          }),
        ),
      regions: () =>
        jsonResponse(
          regionsFixture({
            items: v3Rows().filter((row) => row.region_code === 'SAM-AMZ'),
            scope: { regions_included: [REGION_IDS['SAM-AMZ']!, indiaId] },
          }),
        ),
    });
    renderOverview();
    await loadedTable();

    expect(screen.getByRole('heading', { name: 'Region rows incomplete' })).toBeVisible();
    expect(screen.getAllByText('IND-WGH').length).toBeGreaterThan(0);
  });

  it('withholds a row outside the envelope scope and says so', async () => {
    stubGlobalFetch({
      regions: () =>
        jsonResponse(
          regionsFixture({ items: [...v3Rows(), v3Row(regionRow('SEA-ISL'))] }),
        ),
    });
    renderOverview();
    const table = await loadedTable();

    expect(
      screen.getByRole('heading', {
        name: 'Rows outside the reporting scope were withheld',
      }),
    ).toBeVisible();
    expect(within(table).queryByTestId('region-row-SEA-ISL')).not.toBeInTheDocument();
  });
});

describe('Global Overview — states', () => {
  it('shows an error with the request id and retries the whole report', async () => {
    const user = userEvent.setup();
    const stub = stubGlobalFetch({
      overview: (_url, call) =>
        call === 1
          ? errorResponse(503, 'The reporting service is unavailable.')
          : jsonResponse(overviewFixture()),
    });
    renderOverview();

    const alert = await screen.findByRole('alert');
    expect(
      within(alert).getByRole('heading', {
        name: 'Global overview could not be loaded',
      }),
    ).toBeVisible();
    expect(within(alert).getByText('req-error')).toBeVisible();
    expect(
      screen.queryByRole('table', { name: 'Region activity' }),
    ).not.toBeInTheDocument();

    await user.click(within(alert).getByRole('button', { name: 'Retry' }));
    await loadedTable();
    expect(stub.calls.overview).toHaveLength(2);
  });

  it('keeps the stock block when only the region table fails, and retries it', async () => {
    const user = userEvent.setup();
    stubGlobalFetch({
      regions: (_url, call) =>
        call === 1
          ? errorResponse(500, 'The region aggregation failed.')
          : jsonResponse(regionsFixture({ items: v3Rows() })),
    });
    renderOverview();

    expect(await screen.findByTestId('stockpile-block')).toBeVisible();
    const alert = await screen.findByRole('alert');
    expect(
      within(alert).getByRole('heading', {
        name: 'Region activity could not be loaded',
      }),
    ).toBeVisible();

    await user.click(within(alert).getByRole('button', { name: 'Retry' }));
    await loadedTable();
  });
});
