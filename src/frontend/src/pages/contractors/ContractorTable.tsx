import { Button } from '@/components/ui/Button';
import type { ContractorSummary } from '@/pages/contractors/api';
import { ApprovalBadge, CoverageBadge } from '@/pages/contractors/status';

interface ContractorTableProps {
  items: ContractorSummary[];
  regionName: string;
  selectedId: string | null;
  onSelect: (contractorId: string) => void;
}

export function ContractorTable({
  items,
  regionName,
  selectedId,
  onSelect,
}: ContractorTableProps) {
  return (
    <div
      className="table-scroll"
      role="region"
      aria-label="Contractors table"
      tabIndex={0}
    >
      <table className="w-full min-w-[880px] border-collapse text-left text-sm">
        <caption className="sr-only">
          Contractors covering {regionName}. Directory presence is not an
          eligibility recommendation and coverage is not availability.
        </caption>
        <thead>
          <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
            <th scope="col" className="px-2 py-2 font-semibold">Contractor</th>
            <th scope="col" className="px-2 py-2 font-semibold">Country</th>
            <th scope="col" className="px-2 py-2 font-semibold">Approval</th>
            <th scope="col" className="px-2 py-2 font-semibold">Coverage here</th>
            <th scope="col" className="px-2 py-2 font-semibold">Capabilities</th>
            <th scope="col" className="px-2 py-2 font-semibold">Languages</th>
            <th scope="col" className="px-2 py-2 font-semibold">Contacts</th>
            <th scope="col" className="px-2 py-2 font-semibold">
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr
              key={item.id}
              className={
                selectedId === item.id
                  ? 'border-b border-slate-100 bg-brand-50/60 align-top transition-colors'
                  : 'border-b border-slate-100 align-top transition-colors hover:bg-slate-50/80'
              }
            >
              <th scope="row" className="px-2 py-2 font-medium text-slate-900">
                <span className="block">{item.name}</span>
                <span className="block text-xs font-normal text-slate-500">
                  {item.legal_name ?? 'Legal name UNKNOWN'}
                </span>
              </th>
              <td className="px-2 py-2 text-slate-700">{item.country}</td>
              <td className="px-2 py-2">
                <ApprovalBadge status={item.approval_status} />
              </td>
              <td className="px-2 py-2">
                <CoverageBadge level={item.coverage_level} />
              </td>
              <td className="px-2 py-2 text-xs text-slate-700">
                {item.capabilities.length === 0
                  ? 'UNKNOWN'
                  : item.capabilities
                      .map(
                        (capability) =>
                          `${capability.capability}${capability.verified ? ' ✓' : ' (unverified)'}`,
                      )
                      .join(', ')}
              </td>
              <td className="px-2 py-2 text-xs text-slate-700">
                {item.languages.length === 0 ? 'UNKNOWN' : item.languages.join(', ')}
              </td>
              <td className="px-2 py-2 text-xs text-slate-700">
                {item.contacts_count}
              </td>
              <td className="px-2 py-2 text-right">
                <Button
                  size="sm"
                  variant={selectedId === item.id ? 'secondary' : 'ghost'}
                  onClick={() => onSelect(item.id)}
                  aria-expanded={selectedId === item.id}
                >
                  {selectedId === item.id ? 'Hide detail' : 'View detail'}
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
