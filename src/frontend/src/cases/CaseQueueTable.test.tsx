import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { CaseRecord } from '@/lib/api';
import { outcomeFor } from '@/test/caseFixture';
import { CaseQueueTable } from './CaseQueueTable';

function caseRecord(id: string, reference: string): CaseRecord {
  return {
    id,
    case_key: `CASE-${id}`,
    reference,
    status: 'OPEN',
    region_id: '11111111-1111-1111-1111-111111111111',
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
    outcome: outcomeFor('OPEN'),
  };
}

describe('CaseQueueTable priority help', () => {
  it('keeps the formula behind About Priority and closes it with Escape', async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <CaseQueueTable
          items={[
            caseRecord('case-1', 'AMZ-MAH-0001'),
            caseRecord('case-2', 'AMZ-MAH-0002'),
          ]}
          regionCode="SAM-AMZ"
          mode="LIVE"
        />
      </MemoryRouter>,
    );

    const priorityHeader = screen.getByRole('columnheader', { name: /Priority/ });
    expect(priorityHeader).toHaveTextContent('Priority');
    expect(screen.queryByTestId('help-tip')).not.toBeInTheDocument();
    expect(
      screen.queryByText(/Deterministic priority-v2 score/),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'About Priority' }));

    const popover = screen.getByTestId('help-tip');
    expect(popover).toHaveTextContent(/Deterministic priority-v2 score, 0–100/);
    expect(popover).toHaveTextContent(
      /score = 100 × Σ\(weight × normalised\) ÷ Σ\(all weights\)/,
    );
    expect(priorityHeader).toHaveTextContent('Priority');

    await user.keyboard('{Escape}');
    expect(screen.queryByTestId('help-tip')).not.toBeInTheDocument();
  });
});
