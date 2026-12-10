import type { PresenceStatus } from './api';

export function formatDate(value: string | null | undefined): string {
  if (!value) return 'UNKNOWN';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'UNKNOWN';
  return new Intl.DateTimeFormat('en-GB', {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    timeZone: 'UTC',
  }).format(date);
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return 'UNKNOWN';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'UNKNOWN';
  return `${new Intl.DateTimeFormat('en-GB', {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    timeZone: 'UTC',
  }).format(date)} UTC`;
}

export function presenceLabel(status: PresenceStatus): string {
  switch (status) {
    case 'NATIVE':
      return 'NATIVE';
    case 'INTRODUCED':
      return 'INTRODUCED';
    case 'CULTIVATED':
      return 'CULTIVATED';
    case 'UNCERTAIN':
      return 'UNCERTAIN';
    default:
      return 'UNKNOWN';
  }
}
