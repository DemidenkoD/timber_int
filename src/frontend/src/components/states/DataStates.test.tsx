import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PartialState,
  StaleState,
  UnknownState,
} from '@/components/states';

describe('Designed data states', () => {
  it('renders loading without pretending cached data is current', () => {
    render(<LoadingState label="alerts" />);
    const status = screen.getByRole('status');
    expect(status).toHaveAttribute('aria-busy', 'true');
    expect(screen.getByText('Loading alerts')).toBeVisible();
    expect(screen.getByText(/Cached values are not shown as current/i)).toBeVisible();
  });

  it('renders an explicit UNKNOWN that is not an all-clear', () => {
    render(
      <UnknownState
        title="No warning feed"
        description="No official warning records were received."
      />,
    );
    expect(screen.getByText('UNKNOWN')).toBeVisible();
    expect(screen.getByText('No warning feed')).toBeVisible();
    expect(screen.getByText(/not the same as no hazard/i)).toBeVisible();
    expect(screen.getByText(/not an all-clear/i)).toBeVisible();
  });

  it('shows PARTIAL with the missing coverage list', () => {
    render(
      <PartialState
        description="Two providers have not reported."
        missing={['Guatemala warnings', 'Colombia warnings']}
      />,
    );
    expect(screen.getByText('PARTIAL')).toBeVisible();
    expect(screen.getByText('Guatemala warnings')).toBeVisible();
    expect(screen.getByText('Colombia warnings')).toBeVisible();
  });

  it('shows STALE with an explicit last-good timestamp', () => {
    render(
      <StaleState
        description="Forecast is older than the freshness window."
        lastGoodAt="UNKNOWN"
      />,
    );
    expect(screen.getByText('STALE')).toBeVisible();
    expect(screen.getByText(/Last good data/i)).toBeVisible();
  });

  it('shows an error as an alert with request id and retry', async () => {
    const user = userEvent.setup();
    const retry = vi.fn();
    render(
      <ErrorState
        message="Forecast provider unavailable."
        requestId="req-123"
        onRetry={retry}
      />,
    );
    expect(screen.getByRole('alert')).toHaveTextContent('Forecast provider unavailable.');
    expect(screen.getByText('req-123')).toBeVisible();
    await user.click(screen.getByRole('button', { name: /Retry/ }));
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it('shows an empty state with scope and next action', () => {
    render(
      <EmptyState
        title="No active alerts in the selected region"
        description="Freshness: UNKNOWN. This is not an all-clear."
      />,
    );
    expect(screen.getByText('No active alerts in the selected region')).toBeVisible();
    expect(screen.getByText(/Freshness: UNKNOWN/)).toBeVisible();
  });
});
