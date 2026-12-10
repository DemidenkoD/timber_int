import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { PageHeader } from '@/components/ui/PageHeader';
import { Panel } from '@/components/ui/Panel';
import { IntegrationHealthStripContext } from '@/components/ui/integrationHealth';
import type { RegionDefinition } from '@/lib/regions';

const REGION: RegionDefinition = {
  code: 'SAM-AMZ',
  name: 'Amazon Basin',
  tabLabel: 'Amazon Basin',
  scopeNote: 'Brazil, Peru, Colombia and Bolivia',
};

describe('PageHeader progressive disclosure (D-79)', () => {
  it('keeps state and scope visible and hides the explanation behind a help tip', async () => {
    const user = userEvent.setup();
    render(
      <PageHeader
        title="Workspace"
        description="2 impactful alerts · 0 open cases"
        help="The map draws zones, not points."
        region={REGION}
        status="STALE"
      />,
    );

    // State and scope never move behind the tip.
    expect(screen.getByText('2 impactful alerts · 0 open cases')).toBeVisible();
    expect(screen.getByText('SAM-AMZ')).toBeVisible();
    expect(screen.getByText(/Scope: Brazil, Peru, Colombia and Bolivia/)).toBeVisible();
    // D-82: standalone (no shell strip on screen) the header supplies the
    // single integration-health label; the mode badge is unaffected.
    expect(screen.getByText('LIVE')).toBeVisible();
    expect(screen.getByTitle('Integration health: STALE')).toBeVisible();
    expect(screen.getByText('STALE')).toBeVisible();
    expect(screen.getAllByTitle(/Integration health:/)).toHaveLength(1);

    // D-86: the explanation is not in the DOM until the tip is opened.
    const help = screen.getByRole('button', { name: 'About Workspace' });
    expect(help).toHaveAttribute('aria-expanded', 'false');
    expect(help).not.toHaveAttribute('aria-controls');
    expect(
      screen.queryByText(/The map draws zones, not points\./),
    ).not.toBeInTheDocument();

    await user.click(help);
    expect(screen.getByText(/The map draws zones, not points\./)).toBeVisible();
    // The region note is an explanation too, not a permanent duplicate.
    expect(
      screen.getByText(/Region geometry and scope are operational approximations\./),
    ).toBeVisible();
  });

  it('suppresses both header health and duplicate mode badges while the shell strip is on screen', () => {
    render(
      <IntegrationHealthStripContext.Provider value>
        <PageHeader title="Workspace" status="STALE" region={REGION} />
      </IntegrationHealthStripContext.Provider>,
    );

    // One health label and one mode badge on screen: the strip owns both, so
    // the header renders neither.
    expect(screen.queryByTitle(/Integration health:/)).not.toBeInTheDocument();
    expect(screen.queryByText('STALE')).not.toBeInTheDocument();
    expect(screen.queryByText('LIVE')).not.toBeInTheDocument();
  });

  it('still offers the region explanation when a page passes no help', async () => {
    const user = userEvent.setup();
    render(<PageHeader title="Alerts" region={REGION} />);

    const help = screen.getByRole('button', { name: 'About Alerts' });
    expect(help).toHaveAttribute('aria-expanded', 'false');
    expect(
      screen.queryByText(/Region geometry and scope are operational approximations\./),
    ).not.toBeInTheDocument();

    await user.click(help);
    expect(
      screen.getByText(/Region geometry and scope are operational approximations\./),
    ).toBeVisible();
    // The old permanent paragraph is gone.
    expect(
      screen.queryByText(/Data shown here is scoped to this region only/),
    ).not.toBeInTheDocument();
  });
});

describe('Panel progressive disclosure (D-79)', () => {
  it('hides the explanation but keeps the state description and heading label', async () => {
    const user = userEvent.setup();
    render(
      <Panel
        id="alert-detail"
        title="Alert detail"
        description="UNKNOWN — the detail has not loaded"
        help="Derived impact and weather evidence."
      >
        <p>Body</p>
      </Panel>,
    );

    expect(screen.getByText('UNKNOWN — the detail has not loaded')).toBeVisible();
    const region = screen.getByRole('region', { name: 'Alert detail' });
    expect(region).toBeVisible();

    const help = screen.getByRole('button', { name: 'About Alert detail' });
    expect(
      screen.queryByText(/Derived impact and weather evidence\./),
    ).not.toBeInTheDocument();

    await user.click(help);
    expect(
      screen.getByText(/Derived impact and weather evidence\./),
    ).toBeVisible();
  });
});
