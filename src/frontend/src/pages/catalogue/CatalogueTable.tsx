import { Button } from '@/components/ui/Button';
import type { SpeciesSummary } from './api';
import { formatDate } from './format';
import { CitesBadge, PresenceBadge } from './status';

interface CatalogueTableProps {
  items: SpeciesSummary[];
  regionName: string;
  selectedId: string | null;
  onSelect: (speciesId: string) => void;
}

function orUnknown(value: string | null): string {
  return value && value.trim().length > 0 ? value : 'UNKNOWN';
}

export function CatalogueTable({
  items,
  regionName,
  selectedId,
  onSelect,
}: CatalogueTableProps) {
  return (
    <div
      className="table-scroll"
      role="region"
      aria-label="Timber catalogue table"
      tabIndex={0}
    >
      <table className="w-full min-w-[980px] border-collapse text-left text-sm">
        <caption className="sr-only">
          Timber species with broad recorded presence in {regionName}. Catalogue
          presence is not commercial supply and not legal eligibility.
        </caption>
        <thead>
          <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
            <th scope="col" className="px-2 py-2 font-semibold">Species</th>
            <th scope="col" className="px-2 py-2 font-semibold">Family</th>
            <th scope="col" className="px-2 py-2 font-semibold">Presence here</th>
            <th scope="col" className="px-2 py-2 font-semibold">CITES</th>
            <th scope="col" className="px-2 py-2 font-semibold">Conservation</th>
            <th scope="col" className="px-2 py-2 font-semibold">Last reviewed</th>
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
                <span className="block italic">{item.scientific_name}</span>
                <span className="block text-xs font-normal text-slate-500">
                  {item.common_names.length === 0
                    ? 'Commercial names UNKNOWN'
                    : item.common_names.join(', ')}
                </span>
                <span className="mt-1 block text-[11px] font-normal text-slate-500">
                  Uses: {item.uses.length === 0 ? 'UNKNOWN' : item.uses.join(', ')}
                </span>
              </th>
              <td className="px-2 py-2 text-slate-700">{orUnknown(item.family)}</td>
              <td className="px-2 py-2">
                <PresenceBadge status={item.presence.status} />
                <span className="mt-1 block max-w-[15rem] text-[11px] leading-snug text-slate-500">
                  {item.presence.source ?? 'Provenance UNKNOWN'}
                  {item.presence.accessed_at
                    ? ` · accessed ${formatDate(item.presence.accessed_at)}`
                    : ''}
                </span>
              </td>
              <td className="px-2 py-2">
                <CitesBadge appendix={item.cites_appendix} />
              </td>
              <td className="px-2 py-2 text-xs text-slate-700">
                {orUnknown(item.conservation_status)}
                {item.conservation_sources.length > 0 ? (
                  <span className="mt-1 block text-[11px] text-slate-500">
                    Source: {item.conservation_sources[0]?.source}
                  </span>
                ) : null}
              </td>
              <td className="px-2 py-2 text-xs text-slate-700">
                {formatDate(item.last_reviewed_at)}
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
