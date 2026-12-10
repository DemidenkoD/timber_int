import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { RegionDefinition } from '@/lib/regions';
import { AuthContext } from '@/state/auth';
import { ActiveRegionContext } from '@/state/region';
import { demoUser, makeAuthValue } from '@/test/render';
import type { CaseRecord, PriorityComponents, RegionRecord } from '@/lib/api';
import { outcomeFor } from '@/test/caseFixture';
import { changePage, changeRow } from '@/changes/testFixtures';
import { CasesPage } from './CasesPage';

const REGION: RegionDefinition = {
  code: 'SAM-AMZ',
  name: 'Amazon',
  tabLabel: 'Amazon',
  scopeNote: 'Brazil, Peru, Colombia and Bolivia',
};

const LIVE_REGION_ID = '11111111-1111-1111-1111-111111111111';
const REPLAY_REGION_ID = '99999999-9999-9999-9999-999999999999';
const CASE_ID = '22222222-2222-2222-2222-222222222222';
const USER_ID = 'user-demo';

function regionRow(id: string, mode: 'LIVE' | 'REPLAY'): RegionRecord {
  return {
    id,
    code: REGION.code,
    name: mode === 'REPLAY' ? `${REGION.name} replay scenario` : REGION.name,
    parent_id: null,
    active: true,
    mode,
  };
}

function caseRecord(overrides: Partial<CaseRecord> = {}): CaseRecord {
  return {
    id: CASE_ID,
    case_key: 'CASE-1',
    reference: 'AMZ-MAH-0001',
    status: 'OPEN',
    region_id: LIVE_REGION_ID,
    owner_id: null,
    priority_score: 42.5,
    priority_components: null,
    confidence: 0.7,
    human_severity_override: null,
    human_severity_override_raw: null,
    severity_override_reason: null,
    severity_override_by: null,
    severity_override_at: null,
    acquired_volume_m3: null,
    effort_hours: null,
    closed_at: null,
    closure_reason: null,
    species_lines: [],
    awarded_contractor: null,
    point: null,
    version: 3,
    mode: 'LIVE',
    ...overrides,
    outcome:
      overrides.outcome ??
      outcomeFor(overrides.status ?? 'OPEN', overrides.acquired_volume_m3 ?? null),
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

interface QueueRoute {
  (url: URL): Response;
}

function stubFetch(options: {
  regions?: (url: URL) => Response;
  queue?: QueueRoute;
}) {
  const queueCalls: URL[] = [];
  const changeCalls: URL[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost');
    if (url.pathname === '/api/v1/changes') {
      changeCalls.push(url);
      return jsonResponse(
        changePage({
          mode: url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE',
          items: [
            changeRow({
              action: 'case.transitioned',
              before: { status: 'OPEN' },
              after: { status: 'IN_PROGRESS' },
            }),
          ],
        }),
      );
    }
    if (url.pathname === '/api/v1/regions') {
      if (options.regions) return options.regions(url);
      const mode = url.searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
      return jsonResponse([
        regionRow(mode === 'REPLAY' ? REPLAY_REGION_ID : LIVE_REGION_ID, mode),
      ]);
    }
    const queueMatch = url.pathname.match(
      /^\/api\/v1\/regions\/([^/]+)\/cases$/,
    );
    if (queueMatch) {
      queueCalls.push(url);
      if (options.queue) return options.queue(url);
      return jsonResponse({
        region: { id: queueMatch[1], code: REGION.code, name: REGION.name },
        count: 1,
        items: [caseRecord()],
      });
    }
    return jsonResponse(
      {
        code: 'NOT_FOUND',
        message: `unexpected ${url.pathname}`,
        request_id: 'test',
      },
      404,
    );
  });
  vi.stubGlobal('fetch', fetchMock);
  return { fetchMock, queueCalls, changeCalls };
}

function renderPage(
  route = `/r/${REGION.code}/cases`,
  roles: string[] = ['specialist'],
) {
  const auth = makeAuthValue({
    user: {
      ...demoUser,
      id: USER_ID,
      roles,
      region_codes: [REGION.code],
    },
  });
  return render(
    <AuthContext.Provider value={auth}>
      <ActiveRegionContext.Provider value={{ region: REGION, regions: [REGION] }}>
        <MemoryRouter
          initialEntries={[route]}
          future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
        >
          <CasesPage />
        </MemoryRouter>
      </ActiveRegionContext.Provider>
    </AuthContext.Provider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('CasesPage queue', () => {
  it('offers exactly the five lifecycle statuses in the queue filter', async () => {
    stubFetch({});
    renderPage();
    await screen.findByRole('link', { name: 'AMZ-MAH-0001' });

    const select = screen.getByLabelText('Status') as HTMLSelectElement;
    expect(Array.from(select.options).map((option) => option.value)).toEqual([
      'ALL',
      'OPEN',
      'IN_PROGRESS',
      'IN_TRANSPORT',
      'FAILED',
      'CLOSED',
    ]);
  });

  it('explains the deterministic priority formula from the Priority header', async () => {
    stubFetch({});
    renderPage();
    await screen.findByRole('link', { name: 'AMZ-MAH-0001' });

    // D-86: the explanation is absent until the ? is opened.
    expect(screen.queryByText(/Σ\(all weights\)/)).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'About Priority' }));
    expect(screen.getByText(/Σ\(all weights\)/)).toBeVisible();
    expect(screen.getByText(/from the global stockpile/)).toBeVisible();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByText(/Σ\(all weights\)/)).toBeNull();
  });

  it('names the stockpile as global context and never links to the retired demands path', async () => {
    stubFetch({});
    renderPage();
    const row = (await screen.findByRole('link', { name: 'AMZ-MAH-0001' })).closest('tr');
    expect(row).not.toBeNull();
    if (row) {
      expect(within(row).getByText('GLOBAL')).toBeVisible();
      expect(within(row).getByText('no regional quantity')).toBeVisible();
      const links = within(row).getAllByRole('link');
      expect(
        links.some((link) => link.getAttribute('href')?.includes('/demands')),
      ).toBe(false);
    }
  });

  it('renders the applied queue with an explicit count and namespace', async () => {
    const { queueCalls } = stubFetch({});
    renderPage();

    expect(await screen.findByRole('link', { name: 'AMZ-MAH-0001' })).toBeVisible();
    // D-81: the reference is the row identity; the internal key is not a link.
    expect(screen.queryByRole('link', { name: 'CASE-1' })).toBeNull();
    expect(screen.getByTestId('case-queue-count')).toHaveTextContent(
      /1 case returned for the ongoing group/,
    );
    expect(screen.getByText(/Namespace LIVE/)).toBeVisible();
    expect(screen.getByText(/Region SAM-AMZ/)).toBeVisible();
    expect(screen.getByText('Unassigned')).toBeVisible();
    expect(screen.getByText(/Explanation UNKNOWN — not scored/)).toBeVisible();

    await waitFor(() => expect(queueCalls).toHaveLength(1));
    expect(queueCalls[0]?.pathname).toBe(
      `/api/v1/regions/${LIVE_REGION_ID}/cases`,
    );
    expect(queueCalls[0]?.searchParams.get('mode')).toBe('LIVE');
  });

  it('keeps the old rows until the draft filters are applied', async () => {
    const user = userEvent.setup();
    const { queueCalls } = stubFetch({
      queue: (url) => {
        if (url.searchParams.get('status') === 'FAILED') {
          return jsonResponse({
            region: { id: LIVE_REGION_ID, code: REGION.code, name: REGION.name },
            count: 0,
            items: [],
          });
        }
        return jsonResponse({
          region: { id: LIVE_REGION_ID, code: REGION.code, name: REGION.name },
          count: 1,
          items: [caseRecord()],
        });
      },
    });
    renderPage();

    await screen.findByRole('link', { name: 'AMZ-MAH-0001' });
    await user.selectOptions(screen.getByLabelText('Status'), 'FAILED');

    expect(screen.getByText(/Unapplied filter changes/)).toBeVisible();
    expect(queueCalls).toHaveLength(1);
    expect(screen.getByRole('link', { name: 'AMZ-MAH-0001' })).toBeVisible();

    await user.click(screen.getByRole('button', { name: 'Apply filters' }));

    await waitFor(() => expect(queueCalls).toHaveLength(2));
    expect(queueCalls[1]?.searchParams.get('status')).toBe('FAILED');
    await screen.findByText('No cases match the applied filters');
    expect(screen.queryByText(/Unapplied filter changes/)).toBeNull();
    expect(
      screen.getByText(/This does not mean no cases exist in the region/),
    ).toBeVisible();
    expect(screen.getByText(/not a compliance all-clear/i)).toBeVisible();
  });

  it('does not turn an unfiltered empty queue into an all-clear', async () => {
    stubFetch({
      queue: () =>
        jsonResponse({
          region: { id: LIVE_REGION_ID, code: REGION.code, name: REGION.name },
          count: 0,
          items: [],
        }),
    });
    renderPage();

    expect(await screen.findByText('No case records returned')).toBeVisible();
    expect(screen.getByText(/not a compliance all-clear/)).toBeVisible();
    expect(screen.getByText(/does not mean no hazard exists/)).toBeVisible();
    expect(screen.queryByText('No cases match the applied filters')).toBeNull();
  });

  it('shows a distinct 403 refusal for a region outside the caller scope', async () => {
    stubFetch({
      queue: () =>
        jsonResponse(
          {
            code: 'FORBIDDEN',
            message: 'Region is outside your scope',
            request_id: 'req-403',
          },
          403,
        ),
    });
    renderPage();

    expect(
      await screen.findByText('Region outside your scope (403)'),
    ).toBeVisible();
    expect(screen.getByText(/The region record exists, but the API refused/)).toBeVisible();
    expect(screen.getByText('req-403')).toBeVisible();
  });

  it('keeps generic 403 copy cause-neutral instead of claiming a scope denial', async () => {
    stubFetch({
      queue: () =>
        jsonResponse(
          {
            code: 'FORBIDDEN',
            message: 'Not permitted',
            request_id: 'req-role',
          },
          403,
        ),
    });
    renderPage();

    expect(
      await screen.findByText('Case queue access refused (403)'),
    ).toBeVisible();
    expect(screen.getByText(/server message is shown verbatim/)).toBeVisible();
    expect(screen.queryByText(/outside your assigned scope/)).toBeNull();
  });

  it('shows a distinct 404 refusal for a region missing from the namespace', async () => {
    stubFetch({
      queue: () =>
        jsonResponse(
          {
            code: 'NOT_FOUND',
            message: 'Region not found',
            request_id: 'req-404',
          },
          404,
        ),
    });
    renderPage();

    expect(
      await screen.findByText('Region record not visible in the LIVE namespace (404)'),
    ).toBeVisible();
    expect(screen.getByText(/The queue is unknown, not empty/)).toBeVisible();
  });

  it('discards LIVE rows immediately when the REPLAY namespace is selected', async () => {
    const user = userEvent.setup();
    const { queueCalls } = stubFetch({
      queue: (url) => {
        const replay = url.searchParams.get('mode') === 'REPLAY';
        return jsonResponse({
          region: {
            id: replay ? REPLAY_REGION_ID : LIVE_REGION_ID,
            code: REGION.code,
            name: REGION.name,
          },
          count: replay ? 0 : 1,
          items: replay ? [] : [caseRecord()],
        });
      },
    });
    renderPage();

    await screen.findByRole('link', { name: 'AMZ-MAH-0001' });
    await user.selectOptions(screen.getByLabelText('Data namespace'), 'REPLAY');

    expect(screen.queryByRole('link', { name: 'AMZ-MAH-0001' })).toBeNull();
    await waitFor(() => expect(queueCalls).toHaveLength(2));
    expect(queueCalls[1]?.pathname).toBe(
      `/api/v1/regions/${REPLAY_REGION_ID}/cases`,
    );
    expect(queueCalls[1]?.searchParams.get('mode')).toBe('REPLAY');
    expect(
      await screen.findByText(/No case records returned/),
    ).toBeVisible();
    expect(screen.getByText(/synthetic scenario data/)).toBeVisible();
  });

  it('renders an UNKNOWN score state as UNKNOWN, never as the lowest priority', async () => {
    const components: PriorityComponents = {
      formula_version: 'priority-v2',
      weights_version: 1,
      weights_source: 'DEFAULT_CONSTANT',
      computed_at: '2026-12-06T10:00:00Z',
      score_state: 'UNKNOWN',
      components: [],
      weights: {
        severity: 0.3,
        urgency: 0.25,
        stock_gap: 0.25,
        freshness: 0.2,
        sum: 1,
      },
      weighted_total: 0,
      score: 0,
      confidence: 0,
      severity_level: null,
      severity_label: null,
      source_alert_id: null,
      source_alert_relationship: null,
      source_stockpile_id: null,
      missing_inputs: [],
      rationale: 'Missing inputs; the scalar score is not a real priority.',
    };
    stubFetch({
      queue: () =>
        jsonResponse({
          region: { id: LIVE_REGION_ID, code: REGION.code, name: REGION.name },
          count: 1,
          items: [
            caseRecord({
              priority_score: 0,
              confidence: 0,
              priority_components: components,
            }),
          ],
        }),
    });
    renderPage();

    const confidence = await screen.findByText('Confidence UNKNOWN');
    expect(confidence.parentElement?.textContent).toContain('UNKNOWN');
    expect(confidence.parentElement?.textContent).not.toContain('0.0');
    expect(screen.getByText(/Score state UNKNOWN/)).toBeVisible();
  });

  it('marks a response whose count does not match its rows as PARTIAL', async () => {
    stubFetch({
      queue: () =>
        jsonResponse({
          region: { id: LIVE_REGION_ID, code: REGION.code, name: REGION.name },
          count: 3,
          items: [caseRecord()],
        }),
    });
    renderPage();

    expect(
      await screen.findByText('Response count does not match the returned rows'),
    ).toBeVisible();
    expect(screen.getByText(/treat the queue as PARTIAL, not complete/)).toBeVisible();
    // D-82: the header carries the single health label when no shell strip is
    // on screen; the PARTIAL state is stated, never Actual.
    expect(screen.getByTitle('Integration health: PARTIAL')).toBeVisible();
    expect(screen.queryByTitle('Integration health: Actual')).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'AMZ-MAH-0001' })).toBeVisible();
  });

  it('applies the owner filter with the current user id', async () => {
    const user = userEvent.setup();
    const { queueCalls } = stubFetch({});
    renderPage();

    await screen.findByRole('link', { name: 'AMZ-MAH-0001' });
    await user.click(screen.getByRole('button', { name: 'Only my cases' }));

    await waitFor(() => expect(queueCalls).toHaveLength(2));
    expect(queueCalls[1]?.searchParams.get('owner_id')).toBe(USER_ID);
    expect(screen.getByLabelText('Owner user ID')).toHaveValue(USER_ID);
    expect(screen.getByText(`Owner: ${USER_ID}`)).toBeVisible();

    // A second identical click is a no-op: no re-fetch and no loading flash.
    await user.click(screen.getByRole('button', { name: 'Only my cases' }));
    expect(queueCalls).toHaveLength(2);
    expect(screen.getByRole('link', { name: 'AMZ-MAH-0001' })).toBeVisible();
  });
});

describe('CasesPage outcome grouping and award columns', () => {
  function speciesLine(
    id: string,
    scientificName: string,
  ): CaseRecord['species_lines'][number] {
    return {
      id,
      species: {
        id: `species-${id}`,
        scientific_name: scientificName,
        common_names: [],
        cites_appendix: null,
      },
      expected_volume_m3: 4,
      acquired_volume_m3: null,
      unit: 'm³',
      mode: 'LIVE',
      created_at: '2026-12-01T00:00:00Z',
    };
  }

  it('renders the server outcome verbatim instead of inferring it from status', async () => {
    stubFetch({
      queue: () =>
        jsonResponse({
          region: { id: LIVE_REGION_ID, code: REGION.code, name: REGION.name },
          count: 1,
          // Deliberately inconsistent: the UI must render the server's group.
          items: [caseRecord({ status: 'OPEN', outcome: 'SUCCESS' })],
        }),
    });
    renderPage();

    const outcome = await screen.findByTestId(`case-outcome-${CASE_ID}`);
    expect(outcome).toHaveTextContent('SUCCESS');
    expect(outcome).not.toHaveTextContent('ONGOING');
  });

  it('renders the awarded contractor, or UNKNOWN when the field is null', async () => {
    stubFetch({
      queue: () =>
        jsonResponse({
          region: { id: LIVE_REGION_ID, code: REGION.code, name: REGION.name },
          count: 2,
          items: [
            caseRecord({
              awarded_contractor: { id: 'contractor-1', name: 'Awarded Salvage Ltd' },
            }),
            caseRecord({
              id: '33333333-3333-3333-3333-333333333333',
              case_key: 'CASE-2',
              reference: 'AMZ-MAH-0002',
              awarded_contractor: null,
            }),
          ],
        }),
    });
    renderPage();

    expect(await screen.findByText('Awarded Salvage Ltd')).toBeVisible();
    expect(screen.getByTestId('case-award-33333333-3333-3333-3333-333333333333')).toHaveTextContent(
      'UNKNOWN',
    );
  });

  it('renders the species line count and names as text, plus the owner', async () => {
    stubFetch({
      queue: () =>
        jsonResponse({
          region: { id: LIVE_REGION_ID, code: REGION.code, name: REGION.name },
          count: 1,
          items: [
            caseRecord({
              owner_id: USER_ID,
              species_lines: [
                speciesLine('line-1', 'Swietenia macrophylla'),
                speciesLine('line-2', 'Tectona grandis'),
              ],
            }),
          ],
        }),
    });
    renderPage();

    const row = (await screen.findByRole('link', { name: 'AMZ-MAH-0001' })).closest('tr');
    expect(row).not.toBeNull();
    if (row) {
      expect(within(row).getByText('2')).toBeVisible();
      expect(within(row).getByText('lines')).toBeVisible();
      expect(
        within(row).getByText('Swietenia macrophylla, Tectona grandis'),
      ).toBeVisible();
      expect(within(row).getByText('user-demo')).toBeVisible();
    }
  });

  it('truncates a long species list but keeps every name available as text', async () => {
    stubFetch({
      queue: () =>
        jsonResponse({
          region: { id: LIVE_REGION_ID, code: REGION.code, name: REGION.name },
          count: 1,
          items: [
            caseRecord({
              species_lines: [
                speciesLine('line-1', 'Swietenia macrophylla'),
                speciesLine('line-2', 'Tectona grandis'),
                speciesLine('line-3', 'Khaya senegalensis'),
              ],
            }),
          ],
        }),
    });
    renderPage();

    const row = (await screen.findByRole('link', { name: 'AMZ-MAH-0001' })).closest('tr');
    expect(row).not.toBeNull();
    if (row) {
      expect(
        within(row).getByText('Swietenia macrophylla, Tectona grandis +1 more'),
      ).toBeVisible();
      expect(within(row).getByText('All species')).toBeVisible();
      expect(within(row).getByText('Khaya senegalensis')).toBeInTheDocument();
    }
  });

  it('filters on the server-derived outcome group and marks the selected switch', async () => {
    const user = userEvent.setup();
    const { queueCalls } = stubFetch({
      queue: (url) => {
        const group = url.searchParams.get('outcome_group');
        return jsonResponse({
          region: { id: LIVE_REGION_ID, code: REGION.code, name: REGION.name },
          count: group === 'success' ? 1 : 0,
          items:
            group === 'success'
              ? [caseRecord({ status: 'CLOSED', acquired_volume_m3: 4, outcome: 'SUCCESS' })]
              : [],
        });
      },
    });
    renderPage();

    await waitFor(() => expect(queueCalls).toHaveLength(1));
    expect(queueCalls[0]?.searchParams.get('outcome_group')).toBe('ongoing');
    expect(screen.getByRole('button', { name: 'Ongoing' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    await user.click(screen.getByRole('button', { name: 'Success' }));

    await waitFor(() => expect(queueCalls).toHaveLength(2));
    expect(queueCalls[1]?.searchParams.get('outcome_group')).toBe('success');
    expect(screen.getByRole('button', { name: 'Success' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(screen.getByTestId(`case-outcome-${CASE_ID}`)).toHaveTextContent(
      'SUCCESS',
    );
  });

  it('links every row to the region case detail that owns the actions', async () => {
    stubFetch({});
    renderPage();

    expect(await screen.findByRole('link', { name: 'AMZ-MAH-0001' })).toHaveAttribute(
      'href',
      `/r/${REGION.code}/cases/${CASE_ID}`,
    );
    expect(screen.getByRole('link', { name: 'Open case AMZ-MAH-0001' })).toHaveAttribute(
      'href',
      `/r/${REGION.code}/cases/${CASE_ID}`,
    );
  });

  it('preserves the REPLAY suffix on row links', async () => {
    stubFetch({
      queue: () =>
        jsonResponse({
          region: { id: REPLAY_REGION_ID, code: REGION.code, name: REGION.name },
          count: 1,
          items: [caseRecord({ mode: 'REPLAY' })],
        }),
    });
    renderPage(`/r/${REGION.code}/cases?mode=REPLAY`);

    expect(await screen.findByRole('link', { name: 'AMZ-MAH-0001' })).toHaveAttribute(
      'href',
      `/r/${REGION.code}/cases/${CASE_ID}?mode=REPLAY`,
    );
  });
});

describe('CasesPage change log', () => {
  it('does not render the change-log trigger for a specialist', async () => {
    stubFetch({});
    renderPage();
    await screen.findByRole('link', { name: 'AMZ-MAH-0001' });
    expect(
      screen.queryByRole('button', { name: 'Change log' }),
    ).not.toBeInTheDocument();
  });

  it('opens the case-scoped change log for a manager and carries the namespace', async () => {
    const { changeCalls } = stubFetch({});
    const user = userEvent.setup();
    renderPage(`/r/${REGION.code}/cases`, ['manager']);
    await screen.findByRole('link', { name: 'AMZ-MAH-0001' });

    await user.click(screen.getByRole('button', { name: 'Change log' }));

    const dialog = await screen.findByRole('dialog', {
      name: /case change log/i,
    });
    expect(await within(dialog).findByText('ops.manager')).toBeInTheDocument();
    await waitFor(() => expect(changeCalls).toHaveLength(1));
    expect(changeCalls[0]?.searchParams.get('entity_type')).toBe('case');
    expect(changeCalls[0]?.searchParams.get('mode')).toBe('LIVE');
  });
});
