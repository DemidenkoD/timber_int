export function formatDateTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'UNKNOWN';
  return `${date.toISOString().replace('T', ' ').slice(0, 16)} UTC`;
}
