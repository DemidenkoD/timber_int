import { useState } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { ApiError } from '@/lib/api';
import { runCatalogueImport, type ImportReport } from './api';

type ImportFormat = 'CSV' | 'JSON';

const JSON_EXAMPLE = `[
  {
    "scientific_name": "Tectona grandis",
    "common_names": ["Teak"],
    "family": "Lamiaceae",
    "uses": ["furniture"],
    "cites_appendix": null,
    "distributions": [
      {
        "region_code": "IND-WGH",
        "presence_status": "NATIVE",
        "source": "Curated reference",
        "source_url": "https://example.org/reference",
        "accessed_at": "2026-12-06"
      }
    ]
  }
]`;

const CSV_EXAMPLE =
  'scientific_name,common_names,family,uses,cites_appendix,region_code,presence_status,distribution_source,distribution_source_url,distribution_accessed_at\n' +
  'Tectona grandis,Teak,Lamiaceae,furniture,,IND-WGH,NATIVE,Curated reference,https://example.org/reference,2026-12-06';

interface ImportPanelProps {
  canImport: boolean;
  regionName: string;
}

export function ImportPanel({ canImport, regionName }: ImportPanelProps) {
  const [format, setFormat] = useState<ImportFormat>('CSV');
  const [content, setContent] = useState('');
  const [report, setReport] = useState<ImportReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);

  if (!canImport) {
    return (
      <div className="rounded-md border border-dashed border-slate-300 bg-white px-4 py-4 text-xs text-slate-600">
        Import is restricted to administrators and managers. The server enforces
        the same rule; hiding this form is not authorization.
      </div>
    );
  }

  function parseRows(): Record<string, unknown>[] {
    let parsed: unknown;
    try {
      parsed = JSON.parse(content);
    } catch {
      throw new Error('The JSON payload is not valid JSON.');
    }
    if (!Array.isArray(parsed) || parsed.length === 0) {
      throw new Error('The JSON payload must be a non-empty array of rows.');
    }
    if (!parsed.every((row) => row !== null && typeof row === 'object')) {
      throw new Error('Each JSON row must be an object.');
    }
    return parsed as Record<string, unknown>[];
  }

  async function run(dryRun: boolean) {
    setError(null);
    setBusy(true);
    try {
      const payload =
        format === 'JSON'
          ? { format, dry_run: dryRun, rows: parseRows() }
          : { format, dry_run: dryRun, csv: content };
      const result = await runCatalogueImport(payload);
      setReport(result);
      setConfirmed(false);
    } catch (caught) {
      setReport(null);
      if (caught instanceof ApiError) {
        setError(`${caught.message} (request ${caught.requestId})`);
      } else if (caught instanceof Error) {
        setError(caught.message);
      } else {
        setError('The import request failed.');
      }
    } finally {
      setBusy(false);
    }
  }

  const rejected = report?.summary.rejected ?? 0;

  return (
    <div className="space-y-4">
      <div className="rounded-md border border-sky-200 bg-sky-50/60 px-3 py-2 text-xs leading-relaxed text-sky-950">
        Curated CSV or JSON only. A dry run validates every row and writes
        nothing. Commit is transactional: if any row is rejected, no row is
        written. Exact occurrence coordinates are never accepted; only broad
        region-level presence is stored. The active tab ({regionName}) does not
        silently add or rewrite a region in the file.
      </div>

      <div className="grid gap-3 sm:grid-cols-[10rem_1fr]">
        <label className="block text-xs font-medium text-slate-700">
          Format
          <select
            className="mt-1 h-9 w-full rounded-md border border-slate-300 bg-white px-2.5 text-sm"
            value={format}
            disabled={busy}
            onChange={(event) => {
              setFormat(event.target.value as ImportFormat);
              setReport(null);
              setError(null);
            }}
          >
            <option value="CSV">CSV</option>
            <option value="JSON">JSON</option>
          </select>
        </label>
        <label className="block text-xs font-medium text-slate-700">
          Curated {format} payload
          <textarea
            className="mt-1 min-h-[10rem] w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 font-mono text-xs text-slate-900 shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            value={content}
            disabled={busy}
            placeholder={format === 'CSV' ? CSV_EXAMPLE : JSON_EXAMPLE}
            onChange={(event) => setContent(event.target.value)}
            spellCheck={false}
          />
        </label>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          onClick={() => void run(true)}
          disabled={busy || content.trim().length === 0}
          isLoading={busy}
        >
          Run dry run
        </Button>
        <Button
          size="sm"
          variant="secondary"
          onClick={() => void run(false)}
          disabled={busy || content.trim().length === 0 || !confirmed}
        >
          Commit import
        </Button>
        <label className="flex items-center gap-2 text-xs text-slate-700">
          <input
            type="checkbox"
            checked={confirmed}
            disabled={busy}
            onChange={(event) => setConfirmed(event.target.checked)}
          />
          I understand a commit writes accepted rows
        </label>
      </div>

      {error ? (
        <div
          role="alert"
          className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-900"
        >
          {error}
        </div>
      ) : null}

      {report ? (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-700">
            <Badge tone={report.dry_run ? 'info' : 'neutral'}>
              {report.dry_run ? 'DRY RUN — NOTHING WRITTEN' : 'COMMITTED'}
            </Badge>
            <span>
              Rows {report.summary.rows} · accepted {report.summary.accepted} ·
              rejected {report.summary.rejected}
            </span>
            {report.dry_run ? (
              <span>
                Would create {report.summary.created}, update{' '}
                {report.summary.updated}, leave {report.summary.unchanged}{' '}
                unchanged.
              </span>
            ) : (
              <span>
                Created {report.summary.created}, updated{' '}
                {report.summary.updated}, unchanged {report.summary.unchanged}.
              </span>
            )}
          </div>

          {rejected > 0 ? (
            <p className="text-xs font-medium text-amber-800">
              {rejected} row(s) rejected. A commit refuses the whole payload.
            </p>
          ) : null}

          <div className="max-h-72 overflow-auto rounded-md border border-slate-200">
            <table className="w-full min-w-[640px] border-collapse text-left text-xs">
              <thead className="sticky top-0 bg-slate-50">
                <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                  <th scope="col" className="px-2 py-1.5 font-semibold">Row</th>
                  <th scope="col" className="px-2 py-1.5 font-semibold">Species</th>
                  <th scope="col" className="px-2 py-1.5 font-semibold">Status</th>
                  <th scope="col" className="px-2 py-1.5 font-semibold">Action</th>
                  <th scope="col" className="px-2 py-1.5 font-semibold">Reason</th>
                </tr>
              </thead>
              <tbody>
                {report.rows.map((row) => (
                  <tr key={row.row} className="border-b border-slate-100 align-top">
                    <td className="px-2 py-1.5 font-mono text-slate-700">{row.row}</td>
                    <td className="px-2 py-1.5 italic text-slate-800">
                      {row.scientific_name ?? 'UNKNOWN'}
                    </td>
                    <td className="px-2 py-1.5">
                      <Badge tone={row.status === 'ACCEPTED' ? 'success' : 'danger'}>
                        {row.status}
                      </Badge>
                    </td>
                    <td className="px-2 py-1.5 text-slate-700">
                      {row.action ?? '—'}
                    </td>
                    <td className="px-2 py-1.5 text-slate-700">
                      {row.reason ?? '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </div>
  );
}
