import { Badge } from '@/components/ui/Badge';
import type { ApplicabilityStatus, PresenceStatus } from './api';
import { presenceLabel } from './format';

export function PresenceBadge({ status }: { status: PresenceStatus }) {
  const tone =
    status === 'NATIVE' || status === 'INTRODUCED' || status === 'CULTIVATED'
      ? 'success'
      : status === 'UNCERTAIN'
        ? 'warning'
        : 'neutral';
  return <Badge tone={tone}>{presenceLabel(status)}</Badge>;
}

export function CitesBadge({ appendix }: { appendix: 'I' | 'II' | 'III' | null }) {
  if (!appendix) {
    return (
      <Badge tone="neutral" className="border-dashed">
        NONE RECORDED
      </Badge>
    );
  }
  return <Badge tone={appendix === 'I' ? 'danger' : 'warning'}>CITES {appendix}</Badge>;
}

export function ApplicabilityBadge({
  status,
}: {
  status: ApplicabilityStatus;
}) {
  const tone =
    status === 'APPLIES'
      ? 'warning'
      : status === 'POSSIBLY_APPLIES'
        ? 'info'
        : status === 'NOT_APPLICABLE'
          ? 'neutral'
          : 'neutral';
  return <Badge tone={tone}>{status.replaceAll('_', ' ')}</Badge>;
}
