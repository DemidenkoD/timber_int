import { describe, expect, it } from 'vitest';
import { CASE_STATUSES, outcomeFor } from '@/test/caseFixture';

describe('caseFixture.outcomeFor — ADR-0020 §3.4', () => {
  it('keeps exactly the five lifecycle statuses', () => {
    expect(CASE_STATUSES).toEqual([
      'OPEN',
      'IN_PROGRESS',
      'IN_TRANSPORT',
      'FAILED',
      'CLOSED',
    ]);
  });

  it('derives ONGOING for all three non-terminal states, regardless of volume', () => {
    for (const status of ['OPEN', 'IN_PROGRESS', 'IN_TRANSPORT'] as const) {
      expect(outcomeFor(status, null)).toBe('ONGOING');
      expect(outcomeFor(status, 12)).toBe('ONGOING');
    }
  });

  it('derives SUCCESS only for CLOSED with a positive acquired volume', () => {
    expect(outcomeFor('CLOSED', 0.001)).toBe('SUCCESS');
    expect(outcomeFor('CLOSED', 0)).toBe('FAILED');
    expect(outcomeFor('CLOSED', null)).toBe('FAILED');
  });

  it('derives FAILED for the terminal FAILED status', () => {
    expect(outcomeFor('FAILED')).toBe('FAILED');
    expect(outcomeFor('FAILED', null)).toBe('FAILED');
  });
});
