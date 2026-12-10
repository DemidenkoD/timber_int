import { describe, expect, it } from 'vitest';
import {
  statusLabel,
  statusTone,
  outcomeLabel,
  outcomeTone,
} from '@/shell/statusLabel';

describe('statusLabel — five-state lifecycle (D-91)', () => {
  it('labels every one of the five statuses', () => {
    expect(statusLabel('OPEN')).toBe('Open');
    expect(statusLabel('IN_PROGRESS')).toBe('In progress');
    expect(statusLabel('IN_TRANSPORT')).toBe('In transport');
    expect(statusLabel('FAILED')).toBe('Failed');
    expect(statusLabel('CLOSED')).toBe('Closed');
  });

  it('gives every status a distinct honest tone', () => {
    expect(statusTone('OPEN')).toBe('neutral');
    expect(statusTone('IN_PROGRESS')).toBe('info');
    expect(statusTone('IN_TRANSPORT')).toBe('warning');
    expect(statusTone('FAILED')).toBe('danger');
    expect(statusTone('CLOSED')).toBe('success');
  });

  it('keeps a safe fallback for an unknown status without inventing a label', () => {
    expect(statusLabel('SOMETHING_NEW')).toBe('Something New');
    expect(statusTone('SOMETHING_NEW')).toBe('neutral');
  });

  it('labels the derived outcome groups and keeps them separate from status', () => {
    expect(outcomeLabel('ONGOING')).toBe('Ongoing');
    expect(outcomeLabel('SUCCESS')).toBe('Success');
    expect(outcomeLabel('FAILED')).toBe('Failed');
    expect(outcomeTone('ONGOING')).toBe('info');
    expect(outcomeTone('SUCCESS')).toBe('success');
    expect(outcomeTone('FAILED')).toBe('danger');
  });
});
