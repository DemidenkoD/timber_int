import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, useLocation } from 'react-router-dom';
import type { WorkspaceCase, WorkspaceResponse } from '@/lib/apiWorkspace';
import { WorkspaceCounts } from '@/map/components/WorkspaceCounts';

function workspaceCase(id: string): WorkspaceCase {
  return {
    id,
    case_key: `CASE-${id}`,
    reference: `AMZ-UNK-${id}`,
    title: `Case ${id}`,
    status: 'OPEN',
    outcome: 'ONGOING',
    priority_score: 50,
    owner_id: null,
    acquired_volume_m3: null,
    region_id: 'region-1',
  };
}

function workspace(overrides: Partial<WorkspaceResponse> = {}): WorkspaceResponse {
  return {
    generated_at: '2026-12-08T10:00:00Z',
    mode: 'LIVE',
    region: { id: 'region-1', code: 'SAM-AMZ', name: 'Amazon' },
    window: 'now',
    as_of: '2026-12-08T10:00:00Z',
    impactful_alerts: [],
    open_cases: [],
    awaiting_approval: 0,
    hidden: { advisory_count: 0, context_count: 0, unknown_count: 0 },
    windows: { active_now: 0, next_24h: 0, next_72h: 0, all: 0 },
    freshness: { generated_at: '2026-12-08T10:00:00Z', providers: [] },
    orders: [],
    ...overrides,
  };
}

const ALERT = {
  id: 'alert-1',
  alert_kind: 'INTERNAL' as const,
  hazard_class: 'WIND' as const,
  impact_tier: 'IMPACTFUL' as const,
  classification_source: 'RULE_THRESHOLD' as const,
  provider: 'open-meteo',
  alert_type: 'WIND_GUST',
  headline: 'Gust alert',
  severity: 'Severe',
  status: 'ACTIVE' as const,
  valid_from: '2026-12-08T08:00:00Z',
  valid_to: null,
  geometry_type: 'Point' as const,
  region_id: 'region-1',
  linked_case_id: null,
};

function renderCounts(
  props: Partial<Parameters<typeof WorkspaceCounts>[0]> = {},
) {
  return render(
    <WorkspaceCounts
      regionCode="SAM-AMZ"
      window="now"
      workspace={workspace()}
      loading={false}
      failed={false}
      {...props}
    />,
  );
}

describe('WorkspaceCounts', () => {
  it('renders the three server-published numbers and one queue link', () => {
    renderCounts({
      workspace: workspace({
        impactful_alerts: [ALERT, { ...ALERT, id: 'alert-2' }],
        // Two alerts in the array, but the server says seven in the window.
        windows: { active_now: 7, next_24h: 8, next_72h: 9, all: 10 },
        open_cases: [workspaceCase('1'), workspaceCase('2'), workspaceCase('3')],
        awaiting_approval: 5,
      }),
    });

    const counts = screen.getByRole('group', { name: 'Workspace counts' });
    expect(counts).toBeVisible();
    expect(counts).toHaveTextContent(
      'Active now · 7 impactful · 3 open cases · 5 awaiting approval · Work queue →',
    );
    // D-85: the impactful number is the server `windows` value for the selected
    // window, never the length of `impactful_alerts` (2 here).
    const impactful = within(counts).getByTestId('workspace-count-impactful');
    expect(impactful).toHaveTextContent('7');
    expect(impactful).not.toHaveTextContent('2');
    expect(impactful).toHaveAttribute(
      'title',
      'Impactful alerts in the Active now window',
    );
    expect(
      within(counts).getByTestId('workspace-count-open-cases'),
    ).toHaveTextContent('3');
    expect(
      within(counts).getByTestId('workspace-count-awaiting-approval'),
    ).toHaveTextContent('5');

    const link = within(counts).getByRole('link', { name: 'Work queue →' });
    expect(link).toHaveAttribute('href', '/r/SAM-AMZ/cases');
    // D-85: the counts are not links; only the queue is.
    expect(within(counts).getAllByRole('link')).toHaveLength(1);
  });

  it('shows the selected window label and its server count', () => {
    renderCounts({
      window: 'next_24h',
      workspace: workspace({
        window: 'next_24h',
        windows: { active_now: 7, next_24h: 4, next_72h: 9, all: 10 },
      }),
    });

    const counts = screen.getByRole('group', { name: 'Workspace counts' });
    expect(counts).toHaveTextContent('Next 24h');
    expect(within(counts).getByTestId('workspace-count-impactful')).toHaveTextContent(
      '4',
    );
    expect(
      within(counts).getByTestId('workspace-count-impactful'),
    ).toHaveAttribute('title', 'Impactful alerts in the Next 24h window');
  });

  it('shows … for each number while the workspace is loading', () => {
    renderCounts({ workspace: null, loading: true, failed: false });

    const counts = screen.getByRole('group', { name: 'Workspace counts' });
    expect(within(counts).getByTestId('workspace-count-impactful')).toHaveTextContent(
      '…',
    );
    expect(
      within(counts).getByTestId('workspace-count-open-cases'),
    ).toHaveTextContent('…');
    expect(
      within(counts).getByTestId('workspace-count-awaiting-approval'),
    ).toHaveTextContent('…');
  });

  it('shows UNKNOWN, not 0, when the workspace request failed', () => {
    renderCounts({ workspace: null, loading: false, failed: true });

    const counts = screen.getByRole('group', { name: 'Workspace counts' });
    for (const testId of [
      'workspace-count-impactful',
      'workspace-count-open-cases',
      'workspace-count-awaiting-approval',
    ]) {
      const value = within(counts).getByTestId(testId);
      expect(value).toHaveTextContent('UNKNOWN');
      expect(value).not.toHaveTextContent('0');
    }
  });

  it('renders a genuine zero as 0', () => {
    renderCounts({
      workspace: workspace({
        impactful_alerts: [],
        open_cases: [],
        awaiting_approval: 0,
        windows: { active_now: 0, next_24h: 0, next_72h: 0, all: 0 },
      }),
    });

    const counts = screen.getByRole('group', { name: 'Workspace counts' });
    expect(within(counts).getByTestId('workspace-count-impactful')).toHaveTextContent(
      '0',
    );
    expect(
      within(counts).getByTestId('workspace-count-open-cases'),
    ).toHaveTextContent('0');
    expect(
      within(counts).getByTestId('workspace-count-awaiting-approval'),
    ).toHaveTextContent('0');
  });

  it('uses a router Link inside MemoryRouter and propagates ?mode=REPLAY without full-page reload', async () => {
    const user = userEvent.setup();
    function LocationDisplay() {
      const location = useLocation();
      return (
        <div data-testid="router-location">
          {`${location.pathname}${location.search}`}
        </div>
      );
    }

    render(
      <MemoryRouter
        initialEntries={['/r/SAM-AMZ/workspace?mode=REPLAY']}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <WorkspaceCounts
          regionCode="SAM-AMZ"
          window="now"
          mode="REPLAY"
          workspace={workspace()}
          loading={false}
          failed={false}
        />
        <LocationDisplay />
      </MemoryRouter>,
    );

    const link = screen.getByRole('link', { name: 'Work queue →' });
    expect(link).toHaveAttribute('href', '/r/SAM-AMZ/cases?mode=REPLAY');

    await user.click(link);
    expect(screen.getByTestId('router-location')).toHaveTextContent(
      '/r/SAM-AMZ/cases?mode=REPLAY',
    );
  });
});
