import { describe, expect, it, vi } from 'vitest';
import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { LayerVisibility, MapLayerId } from '@/map/layers';
import {
  WorkspaceLegend,
  type LayerStatus,
} from '@/map/components/WorkspaceLegend';

function statuses(
  overrides: Partial<Record<MapLayerId, LayerStatus>> = {},
): Record<MapLayerId, LayerStatus> {
  return {
    officialWarnings: {
      state: 'FRESH',
      count: 2,
      note: 'National coverage OK. 0 coverage gap(s) listed.',
    },
    internalAlerts: {
      state: 'FAILED',
      count: null,
      note: 'Internal alerts: FAILED — Alert feed down',
      disabled: true,
    },
    cases: {
      state: 'UNKNOWN',
      count: 0,
      note: 'Case payload has no freshness field; each row carries its score state and confidence.',
    },
    historicalCases: {
      state: 'UNKNOWN',
      count: null,
      note: 'OFF by default (D-96). No FAILED or CLOSED case has been fetched; this is not zero historical cases.',
    },
    ...overrides,
  };
}

const visible: LayerVisibility = {
  officialWarnings: true,
  internalAlerts: false,
  cases: true,
  historicalCases: false,
};

function renderLegend(options: {
  visibility?: LayerVisibility;
  statuses?: Record<MapLayerId, LayerStatus>;
  onToggle?: ReturnType<typeof vi.fn>;
} = {}) {
  const onToggle = options.onToggle ?? vi.fn();
  const onReset = vi.fn();
  render(
    <WorkspaceLegend
      visibility={options.visibility ?? visible}
      statuses={options.statuses ?? statuses()}
      onToggle={onToggle}
      onReset={onReset}
    />,
  );
  return { onToggle, onReset };
}

describe('WorkspaceLegend', () => {
  it('renders one labelled item per layer with a shape swatch, count and state', () => {
    renderLegend();

    const legend = screen.getByRole('region', {
      name: 'Map layers and legend',
    });
    for (const label of [
      'Official warnings',
      'Internal alerts',
      'Cases',
      'Historical — failed / closed',
    ]) {
      expect(within(legend).getByText(label)).toBeVisible();
    }
    // Colour is never the only signal: each item also carries a swatch
    // (aria-hidden) plus the count and state text.
    expect(
      within(legend).getByTestId('legend-count-officialWarnings'),
    ).toHaveTextContent('2');
    expect(
      within(legend).getByTestId('legend-count-cases'),
    ).toHaveTextContent('0');
    expect(
      within(legend).getByTestId('legend-internalAlerts'),
    ).toHaveTextContent('FAILED');
  });

  it('renders UNKNOWN instead of 0 when the layer count is null', () => {
    renderLegend();

    expect(
      screen.getByTestId('legend-count-internalAlerts'),
    ).toHaveTextContent('UNKNOWN');
    expect(
      screen.getByTestId('legend-count-internalAlerts'),
    ).not.toHaveTextContent('0');
  });

  it('opens the detail popup on hover with the description and the note verbatim', async () => {
    const user = userEvent.setup();
    renderLegend();

    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    await user.hover(screen.getByTestId('legend-officialWarnings'));

    const tooltip = screen.getByRole('tooltip');
    expect(tooltip).toBeVisible();
    expect(tooltip).toHaveTextContent(/Official warnings/);
    expect(tooltip).toHaveTextContent(/provider area geometry/i);
    expect(tooltip).toHaveTextContent(
      'National coverage OK. 0 coverage gap(s) listed.',
    );
    // The popup is described by the focused/hovered item, not a click target.
    expect(
      screen.getByTestId('legend-officialWarnings'),
    ).toHaveAttribute('aria-describedby', tooltip.id);

    await user.unhover(screen.getByTestId('legend-officialWarnings'));
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('opens the popup on keyboard focus and closes it on Escape', async () => {
    const user = userEvent.setup();
    renderLegend();

    const item = screen.getByTestId('legend-cases');
    act(() => item.focus());
    expect(item).toHaveFocus();

    const tooltip = screen.getByRole('tooltip');
    expect(tooltip).toBeVisible();
    expect(tooltip).toHaveTextContent(/representative point/);
    expect(tooltip).toHaveTextContent(/LOCATION UNKNOWN — centroid fallback/);
    expect(tooltip).toHaveTextContent(
      /Case payload has no freshness field/,
    );
    // The popup does not take focus and has no focusable children.
    expect(within(tooltip).queryAllByRole('button')).toHaveLength(0);
    expect(item).toHaveFocus();

    await user.keyboard('{Escape}');
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    expect(item).toHaveFocus();
  });

  it('toggles the layer on click and reflects aria-pressed', async () => {
    const user = userEvent.setup();
    const { onToggle } = renderLegend();

    const item = screen.getByTestId('legend-cases');
    expect(item).toHaveAttribute('aria-pressed', 'true');

    await user.click(item);
    expect(onToggle).toHaveBeenCalledWith('cases', false);
  });

  it('keeps a failed layer focusable so its FAILED note is reachable, but does not toggle it', async () => {
    const user = userEvent.setup();
    const { onToggle } = renderLegend();

    const item = screen.getByTestId('legend-internalAlerts');
    expect(item).toHaveAttribute('aria-disabled', 'true');
    expect(item).toHaveAttribute('aria-pressed', 'false');

    act(() => item.focus());
    const tooltip = screen.getByRole('tooltip');
    expect(tooltip).toHaveTextContent(
      /Source unavailable: this layer is UNKNOWN, not empty\./i,
    );
    expect(tooltip).toHaveTextContent(
      'Internal alerts: FAILED — Alert feed down',
    );

    await user.click(item);
    expect(onToggle).not.toHaveBeenCalled();
  });

  it('keeps the historical layer off by default with an UNKNOWN count and toggles it on', async () => {
    const user = userEvent.setup();
    const { onToggle } = renderLegend();

    const item = screen.getByTestId('legend-historicalCases');
    expect(item).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByTestId('legend-count-historicalCases')).toHaveTextContent(
      'UNKNOWN',
    );
    expect(
      screen.getByTestId('legend-count-historicalCases'),
    ).not.toHaveTextContent('0');

    act(() => item.focus());
    const tooltip = screen.getByRole('tooltip');
    expect(tooltip).toHaveTextContent(/OFF by default/);
    expect(tooltip).toHaveTextContent(
      /No FAILED or CLOSED case has been fetched/,
    );

    await user.click(item);
    expect(onToggle).toHaveBeenCalledWith('historicalCases', true);
  });

  it('resets layers from the strip control', async () => {
    const user = userEvent.setup();
    const onReset = vi.fn();
    render(
      <WorkspaceLegend
        visibility={visible}
        statuses={statuses()}
        onToggle={vi.fn()}
        onReset={onReset}
      />,
    );

    await user.click(screen.getByRole('button', { name: 'Reset layers' }));
    expect(onReset).toHaveBeenCalledTimes(1);
  });
});
