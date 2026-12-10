import type { FormEvent } from 'react';
import { Button } from '@/components/ui/Button';
import type { ApprovalStatus } from '@/pages/contractors/api';
import type { FilterDraft } from '@/pages/contractors/filters';

interface ContractorFiltersProps {
  value: FilterDraft;
  onChange: (next: FilterDraft) => void;
  onSubmit: () => void;
  onReset: () => void;
  disabled?: boolean;
}

const inputClass =
  'min-h-9 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1';

export function ContractorFilters({
  value,
  onChange,
  onSubmit,
  onReset,
  disabled = false,
}: ContractorFiltersProps) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSubmit();
  }

  return (
    <form
      className="mb-4 grid gap-3 rounded-md border border-slate-200 bg-slate-50/60 p-3 sm:grid-cols-2 lg:grid-cols-5"
      onSubmit={submit}
      aria-label="Contractor directory filters"
    >
      <label className="block text-xs font-medium text-slate-700">
        Approval status
        <select
          className={`${inputClass} mt-1`}
          value={value.status}
          disabled={disabled}
          onChange={(event) =>
            onChange({
              ...value,
              status: event.target.value as ApprovalStatus | '',
            })
          }
        >
          <option value="">All statuses</option>
          <option value="APPROVED">APPROVED</option>
          <option value="PENDING">PENDING</option>
          <option value="SUSPENDED">SUSPENDED</option>
          <option value="REJECTED">REJECTED</option>
        </select>
      </label>

      <label className="block text-xs font-medium text-slate-700">
        Capability
        <input
          className={`${inputClass} mt-1`}
          list="contractor-capability-options"
          value={value.capability}
          disabled={disabled}
          placeholder="e.g. SALVAGE"
          onChange={(event) => onChange({ ...value, capability: event.target.value })}
        />
        <datalist id="contractor-capability-options">
          <option value="SALVAGE" />
          <option value="TRANSPORT" />
          <option value="MILLING" />
          <option value="STORAGE" />
          <option value="EXPORT_DOCS" />
        </datalist>
      </label>

      <label className="block text-xs font-medium text-slate-700">
        Language
        <input
          className={`${inputClass} mt-1`}
          value={value.language}
          disabled={disabled}
          placeholder="e.g. pt-BR"
          onChange={(event) => onChange({ ...value, language: event.target.value })}
        />
      </label>

      <label className="block text-xs font-medium text-slate-700">
        Search
        <input
          className={`${inputClass} mt-1`}
          value={value.q}
          disabled={disabled}
          placeholder="Name, legal name or country"
          onChange={(event) => onChange({ ...value, q: event.target.value })}
        />
      </label>

      <div className="flex items-end gap-2">
        <Button type="submit" size="sm" disabled={disabled}>
          Apply filters
        </Button>
        <Button
          type="button"
          size="sm"
          variant="secondary"
          disabled={disabled}
          onClick={onReset}
        >
          Reset
        </Button>
      </div>
    </form>
  );
}
