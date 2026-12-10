import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { PageHeader } from '@/components/ui/PageHeader';
import type { DataStatus } from '@/components/states/data-status';
import type { Mode } from '@/lib/api';
import type { RegionDefinition } from '@/lib/regions';

export function CaseBackLink({
  regionCode,
  mode,
}: {
  regionCode: string;
  mode: Mode;
}) {
  return (
    <Link
      to={`/r/${regionCode}/cases${mode === 'REPLAY' ? '?mode=REPLAY' : ''}`}
      className="inline-flex items-center text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-2"
    >
      ← Back to case queue
    </Link>
  );
}

/**
 * Header shell for the loading, error and unknown-id states. The success state
 * uses `CaseDetailHeader`; both keep the same route chrome and back link.
 */
export function CaseDetailStateScreen({
  eyebrow,
  description,
  region,
  status,
  mode,
  backLink,
  children,
}: {
  eyebrow: string;
  description: string;
  region: RegionDefinition;
  status: DataStatus;
  mode: Mode;
  backLink?: ReactNode;
  children: ReactNode;
}) {
  return (
    <>
      <PageHeader
        eyebrow={eyebrow}
        title="Case detail"
        description={description}
        region={region}
        status={status}
        mode={mode}
      />
      {children}
      {backLink ? <p className="mt-4">{backLink}</p> : null}
    </>
  );
}
