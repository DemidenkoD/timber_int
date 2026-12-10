import { Button } from '@/components/ui/Button';
import { PageHeader } from '@/components/ui/PageHeader';
import { RefreshIcon } from '@/components/ui/icons';
import type { DataStatus } from '@/components/states/data-status';
import type { CaseDetailResponse } from '@/lib/api';
import type { RegionDefinition } from '@/lib/regions';
import { shortId } from '@/cases/format';

/** Success-state page header. Refresh is the only global action. */
export function CaseDetailHeader({
  detail,
  region,
  status,
  refreshing,
  onRefresh,
}: {
  detail: CaseDetailResponse;
  region: RegionDefinition;
  status: DataStatus;
  refreshing: boolean;
  onRefresh: () => void;
}) {
  return (
    <PageHeader
      eyebrow={`Case · ${shortId(detail.id)}`}
      title={detail.reference}
      description={`Version ${detail.version}.`}
      help="Every mutation is re-checked by the server; evidence writes must present this version token. The five-state lifecycle has four edges and FAILED/CLOSED are terminal."
      region={region}
      status={status}
      mode={detail.mode}
      actions={
        <Button
          size="sm"
          variant="secondary"
          onClick={onRefresh}
          isLoading={refreshing}
          disabled={refreshing}
          leadingIcon={<RefreshIcon />}
        >
          Refresh
        </Button>
      }
    />
  );
}
