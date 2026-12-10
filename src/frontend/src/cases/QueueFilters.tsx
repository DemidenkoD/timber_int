import type { FormEvent } from 'react';
import { Button } from '@/components/ui/Button';
import { CASE_INPUT_CLASS, CASE_LABEL_CLASS } from './format';
import { CASE_STATUS_OPTIONS, QUEUE_SORT_OPTIONS, type QueueFilterDraft } from './queue';

interface QueueFiltersProps {
  draft: QueueFilterDraft;
  onChange: (next: QueueFilterDraft) => void;
  onApply: () => void;
  onReset: () => void;
  disabled?: boolean;
  currentUserId: string | null;
  onUseMine: () => void;
}

export function QueueFilters({
  draft,
  onChange,
  onApply,
  onReset,
  disabled = false,
  currentUserId,
  onUseMine,
}: QueueFiltersProps) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onApply();
  }

  return (
    <form
      aria-label="Case queue filters"
      className="mb-4 grid gap-3 rounded-md border border-slate-200 bg-slate-50/60 p-3 sm:grid-cols-2 lg:grid-cols-3"
      onSubmit={submit}
    >
      <label className={CASE_LABEL_CLASS}>
        Status
        <select
          className={CASE_INPUT_CLASS}
          value={draft.status}
          disabled={disabled}
          onChange={(event) =>
            onChange({
              ...draft,
              status: event.target.value as QueueFilterDraft['status'],
            })
          }
        >
          <option value="ALL">All statuses</option>
          {CASE_STATUS_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </label>

      <div className="block">
        <label className={CASE_LABEL_CLASS} htmlFor="case-queue-owner">
          Owner user ID
        </label>
        <input
          id="case-queue-owner"
          className={CASE_INPUT_CLASS}
          value={draft.ownerId}
          disabled={disabled}
          placeholder="Any owner"
          autoComplete="off"
          onChange={(event) => onChange({ ...draft, ownerId: event.target.value })}
        />
        <div className="mt-1 flex items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant="secondary"
            disabled={disabled || !currentUserId}
            onClick={onUseMine}
          >
            Only my cases
          </Button>
          {draft.ownerId.trim() ? (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={disabled}
              onClick={() => onChange({ ...draft, ownerId: '' })}
            >
              Any owner
            </Button>
          ) : null}
        </div>
        <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
          The API exposes no user directory, so another owner is entered as the
          user UUID. The server applies the owner filter; no case rows are
          inferred locally.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-2">
        <label className={CASE_LABEL_CLASS}>
          Priority min
          <input
            type="number"
            inputMode="decimal"
            min={0}
            max={100}
            step="any"
            className={CASE_INPUT_CLASS}
            value={draft.priorityMin}
            disabled={disabled}
            placeholder="Any"
            onChange={(event) =>
              onChange({ ...draft, priorityMin: event.target.value })
            }
          />
        </label>
        <label className={CASE_LABEL_CLASS}>
          Priority max
          <input
            type="number"
            inputMode="decimal"
            min={0}
            max={100}
            step="any"
            className={CASE_INPUT_CLASS}
            value={draft.priorityMax}
            disabled={disabled}
            placeholder="Any"
            onChange={(event) =>
              onChange({ ...draft, priorityMax: event.target.value })
            }
          />
        </label>
      </div>

      <label className={CASE_LABEL_CLASS}>
        Created after (local)
        <input
          type="datetime-local"
          className={CASE_INPUT_CLASS}
          value={draft.createdAfter}
          disabled={disabled}
          onChange={(event) =>
            onChange({ ...draft, createdAfter: event.target.value })
          }
        />
      </label>

      <label className={CASE_LABEL_CLASS}>
        Created before (local, exclusive)
        <input
          type="datetime-local"
          className={CASE_INPUT_CLASS}
          value={draft.createdBefore}
          disabled={disabled}
          onChange={(event) =>
            onChange({ ...draft, createdBefore: event.target.value })
          }
        />
      </label>

      <label className={CASE_LABEL_CLASS}>
        Order
        <select
          className={CASE_INPUT_CLASS}
          value={draft.sort}
          disabled={disabled}
          onChange={(event) =>
            onChange({
              ...draft,
              sort: event.target.value as QueueFilterDraft['sort'],
            })
          }
        >
          {QUEUE_SORT_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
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

      <p className="text-[11px] leading-relaxed text-slate-500 sm:col-span-2 lg:col-span-3">
        Priority bounds are inclusive and refer to the deterministic priority
        score (0–100). Creation bounds are interpreted in your browser's local
        timezone and sent as UTC; the lower bound is inclusive and the upper
        bound is exclusive. Invalid combinations are rejected by the server and
        shown as an error.
      </p>
    </form>
  );
}
