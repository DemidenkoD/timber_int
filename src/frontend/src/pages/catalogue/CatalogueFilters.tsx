import type { FormEvent } from 'react';
import { Button } from '@/components/ui/Button';
import type { FilterDraft } from './filters';

interface CatalogueFiltersProps {
  value: FilterDraft;
  onChange: (next: FilterDraft) => void;
  onSubmit: () => void;
  onReset: () => void;
  disabled?: boolean;
}

const inputClass =
  'min-h-9 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1';

export function CatalogueFilters({
  value,
  onChange,
  onSubmit,
  onReset,
  disabled = false,
}: CatalogueFiltersProps) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSubmit();
  }

  return (
    <form
      className="mb-4 grid gap-3 rounded-md border border-slate-200 bg-slate-50/60 p-3 sm:grid-cols-2 lg:grid-cols-6"
      onSubmit={submit}
      aria-label="Timber catalogue filters"
    >
      <label className="block text-xs font-medium text-slate-700">
        Search
        <input
          className={`${inputClass} mt-1`}
          value={value.q}
          disabled={disabled}
          placeholder="Scientific or common name, family"
          onChange={(event) => onChange({ ...value, q: event.target.value })}
        />
      </label>

      <label className="block text-xs font-medium text-slate-700">
        Presence here
        <select
          className={`${inputClass} mt-1`}
          value={value.presence_status}
          disabled={disabled}
          onChange={(event) =>
            onChange({
              ...value,
              presence_status: event.target.value as FilterDraft['presence_status'],
            })
          }
        >
          <option value="">All recorded presence</option>
          <option value="NATIVE">NATIVE</option>
          <option value="INTRODUCED">INTRODUCED</option>
          <option value="CULTIVATED">CULTIVATED</option>
          <option value="UNCERTAIN">UNCERTAIN</option>
          <option value="UNKNOWN">UNKNOWN</option>
        </select>
      </label>

      <label className="block text-xs font-medium text-slate-700">
        CITES appendix
        <select
          className={`${inputClass} mt-1`}
          value={value.cites_appendix}
          disabled={disabled}
          onChange={(event) =>
            onChange({
              ...value,
              cites_appendix: event.target.value as FilterDraft['cites_appendix'],
            })
          }
        >
          <option value="">All listings</option>
          <option value="I">I</option>
          <option value="II">II</option>
          <option value="III">III</option>
        </select>
      </label>

      <label className="block text-xs font-medium text-slate-700">
        Conservation status
        <input
          className={`${inputClass} mt-1`}
          value={value.conservation_status}
          disabled={disabled}
          placeholder="e.g. Vulnerable"
          onChange={(event) =>
            onChange({ ...value, conservation_status: event.target.value })
          }
        />
      </label>

      <label className="block text-xs font-medium text-slate-700">
        Intended use
        <input
          className={`${inputClass} mt-1`}
          value={value.use}
          disabled={disabled}
          placeholder="e.g. furniture"
          onChange={(event) => onChange({ ...value, use: event.target.value })}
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
