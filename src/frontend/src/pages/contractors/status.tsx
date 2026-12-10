import { Badge } from '@/components/ui/Badge';
import type { ApprovalStatus, CoverageLevel } from '@/pages/contractors/api';

const statusTone = {
  APPROVED: 'success',
  PENDING: 'warning',
  SUSPENDED: 'danger',
  REJECTED: 'danger',
} as const;

export function ApprovalBadge({ status }: { status: ApprovalStatus }) {
  return <Badge tone={statusTone[status]}>{status}</Badge>;
}

export function CoverageBadge({ level }: { level: CoverageLevel | null }) {
  if (!level) return <Badge tone="neutral">UNKNOWN</Badge>;
  return (
    <Badge tone={level === 'PRIMARY' ? 'info' : 'neutral'}>
      {level}
    </Badge>
  );
}
