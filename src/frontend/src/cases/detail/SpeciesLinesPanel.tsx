import { useEffect, useState, type FormEvent } from 'react';
import { Button } from '@/components/ui/Button';
import type { CaseDetailResponse } from '@/lib/api';
import { updateSpeciesLines, type SpeciesLineInput } from '@/lib/apiCases';
import { FeedbackNotice, type Feedback } from '@/cases/FeedbackNotice';
import {
  CASE_INPUT_CLASS,
  formatNumber,
  optionalNumber,
} from '@/cases/format';
import { mutationFailure } from '@/cases/mutations';

interface EditableSpeciesLine {
  key: string;
  id: string | null;
  speciesId: string;
  expected: string;
  acquired: string;
}

function initialEditableLines(detail: CaseDetailResponse): EditableSpeciesLine[] {
  return detail.species_lines.map((line) => ({
    key: line.id,
    id: line.id,
    speciesId: line.species.id,
    expected:
      line.expected_volume_m3 === null ? '' : String(line.expected_volume_m3),
    acquired:
      line.acquired_volume_m3 === null ? '' : String(line.acquired_volume_m3),
  }));
}

/**
 * Multi-species itemisation (D-63, D-89). A save replaces the whole set with
 * one `PUT` and the case `version`; a 409 re-reads the case and says the version
 * moved. There is no per-line order link and no over-order warning. A line's
 * acquired volume is the case's stock contribution.
 */
export function SpeciesLinesPanel({
  detail,
  terminal,
  refreshing,
  onRefresh,
}: {
  detail: CaseDetailResponse;
  terminal: boolean;
  refreshing: boolean;
  onRefresh: () => void;
}) {
  const [rows, setRows] = useState<EditableSpeciesLine[]>(() =>
    initialEditableLines(detail),
  );
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [nextKey, setNextKey] = useState(0);

  useEffect(() => {
    setRows(initialEditableLines(detail));
  }, [detail]);

  function changeRow(key: string, patch: Partial<EditableSpeciesLine>) {
    setRows((current) =>
      current.map((row) => (row.key === key ? { ...row, ...patch } : row)),
    );
  }

  function addRow() {
    setNextKey((value) => value + 1);
    setRows((current) => [
      ...current,
      {
        key: `new-${nextKey}`,
        id: null,
        speciesId: '',
        expected: '',
        acquired: '',
      },
    ]);
  }

  function removeRow(key: string) {
    setRows((current) => current.filter((row) => row.key !== key));
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (terminal || pending) return;
    const missing = rows.some((row) => row.speciesId.trim().length === 0);
    if (missing) {
      setFeedback({
        tone: 'error',
        message:
          'Every species line needs a species id. No request was sent, so nothing was written.',
        code: 'CLIENT_VALIDATION',
      });
      return;
    }
    const lines: SpeciesLineInput[] = rows.map((row) => ({
      ...(row.id ? { id: row.id } : {}),
      species_id: row.speciesId.trim(),
      expected_volume_m3: optionalNumber(row.expected) ?? null,
      acquired_volume_m3: optionalNumber(row.acquired) ?? null,
    }));

    setPending(true);
    setFeedback(null);
    try {
      const updated = await updateSpeciesLines(
        detail.id,
        { version: detail.version, lines },
        detail.mode,
      );
      setFeedback({
        tone: 'success',
        message: `The server replaced the species line set at version ${updated.version}. A line's acquired volume is its stock contribution; the case version was bumped.`,
      });
      onRefresh();
    } catch (error) {
      const failure = mutationFailure(error, detail.version, 'species-lines write');
      setFeedback(failure.feedback);
      if (failure.stale) onRefresh();
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-4">
      <FeedbackNotice feedback={feedback} />

      {detail.species_lines.length === 0 ? (
        <p className="rounded-md border border-slate-200 bg-slate-50/70 px-3 py-2 text-xs text-slate-700">
          No species line is recorded for this case. An empty itemisation is
          explicit and is not an all-clear.
        </p>
      ) : (
        <div className="table-scroll" role="region" aria-label="Case species lines table" tabIndex={0}>
          <table className="w-full min-w-[640px] border-collapse text-left text-sm" aria-label="Case species lines">
            <caption className="sr-only">
              Species lines for this case. There is no order link; expected and
              acquired volumes are null when not stated, never zero. The line's
              acquired volume is the case's stock contribution.
            </caption>
            <thead>
              <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                <th scope="col" className="px-2 py-2 font-semibold">Species</th>
                <th scope="col" className="px-2 py-2 text-right font-semibold">Expected</th>
                <th scope="col" className="px-2 py-2 text-right font-semibold">Acquired</th>
              </tr>
            </thead>
            <tbody>
              {detail.species_lines.map((line) => (
                <tr
                  key={line.id}
                  data-testid={`species-line-${line.id}`}
                  className="border-b border-slate-100 align-top last:border-0"
                >
                  <th scope="row" className="px-2 py-2 text-left font-medium">
                    <span className="italic text-slate-900">
                      {line.species.scientific_name}
                    </span>
                    {line.species.common_names?.[0] ? (
                      <span className="mt-0.5 block text-xs font-normal text-slate-600">
                        {line.species.common_names[0]}
                      </span>
                    ) : null}
                  </th>
                  <td className="px-2 py-2 text-right font-mono text-sm">
                    {line.expected_volume_m3 === null
                      ? 'Not stated'
                      : `${formatNumber(line.expected_volume_m3)} ${line.unit}`}
                  </td>
                  <td className="px-2 py-2 text-right font-mono text-sm">
                    {line.acquired_volume_m3 === null
                      ? 'Not recorded'
                      : `${formatNumber(line.acquired_volume_m3)} ${line.unit}`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {terminal ? (
        <p className="rounded-md border border-dashed border-slate-300 bg-white px-3 py-2 text-xs leading-relaxed text-slate-600">
          This case is {detail.status}: species lines are immutable history. A
          line write returns 409 CASE_TERMINAL, so no editor is shown.
        </p>
      ) : (
        <form className="space-y-3" onSubmit={save} aria-label="Replace species lines">
          <p className="text-[11px] leading-relaxed text-slate-500">
            The whole set is replaced atomically with the case version{' '}
            <span className="font-mono">{detail.version}</span>. A stale version
            is refused with 409 and nothing is written; the server&apos;s 422
            message (including SPECIES_NOT_PRESENT_IN_REGION) is shown verbatim.
            There is no per-line order target and no over-order warning.
          </p>
          <div className="table-scroll" role="region" aria-label="Species line editor table" tabIndex={0}>
            <table className="w-full min-w-[560px] border-collapse text-left text-sm" aria-label="Edit species lines">
              <caption className="sr-only">
                Editable species line set. Saving replaces every line of the
                case. Species ids are UUIDs.
              </caption>
              <thead>
                <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                  <th scope="col" className="px-2 py-2 font-semibold">Species id</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Expected m³</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Acquired m³</th>
                  <th scope="col" className="px-2 py-2 text-right font-semibold">
                    <span className="sr-only">Remove</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row, index) => (
                  <tr key={row.key} className="border-b border-slate-100 align-top last:border-0">
                    <td className="px-2 py-2">
                      <label className="sr-only" htmlFor={`species-${row.key}`}>
                        Line {index + 1} species id
                      </label>
                      <input
                        id={`species-${row.key}`}
                        className={`${CASE_INPUT_CLASS} mt-0 font-mono text-xs`}
                        value={row.speciesId}
                        disabled={pending || refreshing}
                        autoComplete="off"
                        onChange={(event) =>
                          changeRow(row.key, { speciesId: event.target.value })
                        }
                      />
                    </td>
                    <td className="px-2 py-2">
                      <label className="sr-only" htmlFor={`expected-${row.key}`}>
                        Line {index + 1} expected volume
                      </label>
                      <input
                        id={`expected-${row.key}`}
                        type="number"
                        inputMode="decimal"
                        min={0}
                        step="0.001"
                        className={`${CASE_INPUT_CLASS} mt-0`}
                        value={row.expected}
                        disabled={pending || refreshing}
                        onChange={(event) =>
                          changeRow(row.key, { expected: event.target.value })
                        }
                      />
                    </td>
                    <td className="px-2 py-2">
                      <label className="sr-only" htmlFor={`acquired-${row.key}`}>
                        Line {index + 1} acquired volume
                      </label>
                      <input
                        id={`acquired-${row.key}`}
                        type="number"
                        inputMode="decimal"
                        min={0}
                        step="0.001"
                        className={`${CASE_INPUT_CLASS} mt-0`}
                        value={row.acquired}
                        disabled={pending || refreshing}
                        onChange={(event) =>
                          changeRow(row.key, { acquired: event.target.value })
                        }
                      />
                    </td>
                    <td className="px-2 py-2 text-right">
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        disabled={pending || refreshing}
                        onClick={() => removeRow(row.key)}
                      >
                        Remove
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" size="sm" variant="secondary" onClick={addRow} disabled={pending || refreshing}>
              Add species line
            </Button>
            <Button type="submit" size="sm" disabled={pending || refreshing} isLoading={pending}>
              Save species lines
            </Button>
            <span className="font-mono text-[11px] text-slate-500">
              version {detail.version}
            </span>
          </div>
        </form>
      )}
    </div>
  );
}
