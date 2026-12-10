import type { ReactNode } from 'react';
import { Badge } from '@/components/ui/Badge';
import type { SpeciesDetail } from './api';
import { formatDate, formatDateTime } from './format';
import { ApplicabilityBadge, CitesBadge, PresenceBadge } from './status';

function Section({
  id,
  title,
  tone,
  children,
}: {
  id: string;
  title: string;
  tone: 'presence' | 'supply' | 'legal';
  children: ReactNode;
}) {
  const border =
    tone === 'presence'
      ? 'border-sky-200 bg-sky-50/40'
      : tone === 'supply'
        ? 'border-slate-200 bg-slate-50/60'
        : 'border-amber-200 bg-amber-50/40';
  return (
    <section
      aria-labelledby={id}
      className={`rounded-md border px-3 py-3 ${border}`}
    >
      <h4 id={id} className="text-sm font-semibold text-slate-900">
        {title}
      </h4>
      <div className="mt-2 space-y-1.5 text-xs leading-relaxed text-slate-700">
        {children}
      </div>
    </section>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <p>
      <span className="font-semibold text-slate-800">{label}: </span>
      {children}
    </p>
  );
}

function sourceLink(url: string | null, label: string) {
  if (!url) return <span>{label}</span>;
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer noopener"
      className="text-brand-700 underline decoration-brand-300 underline-offset-2"
    >
      {label}
    </a>
  );
}

export function SpeciesDetailPanel({ detail }: { detail: SpeciesDetail }) {
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-base font-semibold italic text-slate-950">
          {detail.scientific_name}
        </h3>
        <PresenceBadge status={detail.presence.status} />
        <CitesBadge appendix={detail.cites_appendix} />
        <Badge tone="neutral">Catalogue record</Badge>
      </div>

      <p className="text-sm leading-relaxed text-slate-700">
        {detail.description ?? 'Description UNKNOWN.'}
      </p>

      <div className="rounded-md border border-sky-200 bg-sky-50/60 px-3 py-2 text-xs leading-relaxed text-sky-950">
        <span className="font-semibold">
          Catalogue presence ≠ supply ≠ legal eligibility.
        </span>{' '}
        The three blocks below are separate stored facts. A catalogue record
        never authorises a purchase, harvest or export, and an absent record is
        not evidence that a species is absent from the region.
      </div>

      <div className="grid gap-3 lg:grid-cols-3">
        <Section id="species-presence" title="1. Broad catalogue presence" tone="presence">
          <Field label="Region">
            {detail.presence.region_code} — {detail.presence.region_name}
          </Field>
          <Field label="Status">{detail.presence.status}</Field>
          <Field label="Recorded">{detail.presence.recorded ? 'Yes' : 'No record'}</Field>
          <Field label="Source">{detail.presence.source ?? 'UNKNOWN'}</Field>
          <Field label="Source link">
            {detail.presence.source_url
              ? sourceLink(detail.presence.source_url, 'Open source')
              : 'UNKNOWN'}
          </Field>
          <Field label="Accessed">{formatDate(detail.presence.accessed_at)}</Field>
          <Field label="Last reviewed">
            {formatDate(detail.presence.last_reviewed_at)}
          </Field>
          <p className="border-t border-sky-200 pt-1.5 text-[11px] text-slate-600">
            {detail.presence.note}
          </p>
        </Section>

        <Section id="species-supply" title="2. Commercial supply" tone="supply">
          <Field label="Assessment status">
            <Badge tone="neutral" className="border-dashed">
              {detail.supply.status}
            </Badge>
          </Field>
          <p className="text-[11px] text-slate-600">{detail.supply.note}</p>
        </Section>

        <Section
          id="species-legal"
          title="3. Legal eligibility"
          tone="legal"
        >
          <Field label="Assessment status">
            <Badge tone="neutral" className="border-dashed">
              {detail.legal_eligibility.status}
            </Badge>
          </Field>
          <p className="text-[11px] text-slate-600">
            {detail.legal_eligibility.note}
          </p>
        </Section>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <section aria-labelledby="species-uses">
          <h4 id="species-uses" className="text-sm font-semibold text-slate-900">
            Intended uses and family
          </h4>
          <dl className="mt-2 grid grid-cols-2 gap-2 text-xs text-slate-700">
            <dt className="text-slate-500">Family</dt>
            <dd>{detail.family ?? 'UNKNOWN'}</dd>
            <dt className="text-slate-500">Uses</dt>
            <dd>{detail.uses.length === 0 ? 'UNKNOWN' : detail.uses.join(', ')}</dd>
            <dt className="text-slate-500">Common names</dt>
            <dd>
              {detail.common_names.length === 0
                ? 'UNKNOWN'
                : detail.common_names.join(', ')}
            </dd>
            <dt className="text-slate-500">Last reviewed</dt>
            <dd>{formatDateTime(detail.last_reviewed_at)}</dd>
          </dl>
        </section>

        <section aria-labelledby="species-conservation-sources">
          <h4
            id="species-conservation-sources"
            className="text-sm font-semibold text-slate-900"
          >
            Conservation references
          </h4>
          {detail.conservation_status ? (
            <p className="mt-2 text-xs text-slate-700">
              {detail.conservation_status}
            </p>
          ) : (
            <p className="mt-2 text-xs text-slate-600">
              Conservation status UNKNOWN. No status is inferred from an absent
              value.
            </p>
          )}
          {detail.conservation_sources.length === 0 ? (
            <p className="mt-2 text-xs text-slate-500">No source recorded.</p>
          ) : (
            <ul className="mt-2 space-y-1.5 text-xs text-slate-700">
              {detail.conservation_sources.map((source) => (
                <li key={`${source.source}-${source.accessed_at ?? 'unknown'}`}>
                  {sourceLink(source.source_url, source.source)} — accessed{' '}
                  {formatDate(source.accessed_at)}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <section aria-labelledby="species-regulatory">
        <h4
          id="species-regulatory"
          className="text-sm font-semibold text-slate-900"
        >
          Regulatory and trade references (informational)
        </h4>
        <p className="mt-1 text-xs text-slate-600">
          Informational and dated only. Applicability is not a legal
          determination and unknown applicability must not be read as approval.
        </p>
        {detail.regulatory_references.length === 0 ? (
          <p className="mt-2 text-xs text-slate-500">
            No regulatory reference recorded. This is not proof of
            non-applicability.
          </p>
        ) : (
          <div className="mt-2 overflow-x-auto">
            <table className="w-full min-w-[720px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                  <th scope="col" className="px-2 py-1.5 font-semibold">Jurisdiction</th>
                  <th scope="col" className="px-2 py-1.5 font-semibold">Restriction</th>
                  <th scope="col" className="px-2 py-1.5 font-semibold">Applicability</th>
                  <th scope="col" className="px-2 py-1.5 font-semibold">Source date</th>
                  <th scope="col" className="px-2 py-1.5 font-semibold">Reviewed</th>
                  <th scope="col" className="px-2 py-1.5 font-semibold">Scope</th>
                </tr>
              </thead>
              <tbody>
                {detail.regulatory_references.map((reference) => (
                  <tr key={reference.id} className="border-b border-slate-100 align-top">
                    <td className="px-2 py-1.5 text-slate-800">
                      {reference.jurisdiction}
                    </td>
                    <td className="px-2 py-1.5 text-slate-700">
                      {reference.restriction_type.replaceAll('_', ' ')}
                    </td>
                    <td className="px-2 py-1.5">
                      <ApplicabilityBadge status={reference.applicability_status} />
                    </td>
                    <td className="px-2 py-1.5 text-slate-700">
                      {formatDate(reference.source_date)}
                    </td>
                    <td className="px-2 py-1.5 text-slate-700">
                      {formatDate(reference.reviewed_at)}
                    </td>
                    <td className="px-2 py-1.5 text-slate-700">
                      {reference.scope ?? 'UNKNOWN'}
                      {reference.source_url ? (
                        <span className="mt-1 block">
                          {sourceLink(reference.source_url, 'Open source')}
                        </span>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
