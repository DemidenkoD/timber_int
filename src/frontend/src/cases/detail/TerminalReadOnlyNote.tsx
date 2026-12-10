import { EmptyState } from '@/components/states';

export function TerminalReadOnlyNote({ status }: { status: string }) {
  return (
    <EmptyState
      title="Terminal case — read-only"
      description={`This case is ${status}. Transitions, the assigned contractor, species lines and evidence actions are closed once a case ends: the API returns 409 for those writes. The checklist, communications, notes and evidence history remain readable.`}
    />
  );
}
