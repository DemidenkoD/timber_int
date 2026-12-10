import type { ReactNode } from 'react';
import { Badge } from '@/components/ui/Badge';
import type { ContractorDetail } from '@/pages/contractors/api';
import { formatDateTime } from '@/pages/contractors/format';
import { ApprovalBadge } from '@/pages/contractors/status';

function displayValue(value: unknown): string {
  if (value === null || value === undefined) return 'UNKNOWN';
  if (typeof value === 'string') return value.length > 0 ? value : 'UNKNOWN';
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return JSON.stringify(value);
}

function DetailItem({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
        {label}
      </dt>
      <dd className="mt-0.5 text-sm text-slate-800">{children}</dd>
    </div>
  );
}

export function ContractorDetailPanel({ detail }: { detail: ContractorDetail }) {
  const cooperation = Object.entries(detail.cooperation_history);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-base font-semibold text-slate-950">{detail.name}</h3>
        <ApprovalBadge status={detail.approval_status} />
        <Badge tone="neutral">Fictional record</Badge>
      </div>

      <div className="rounded-md border border-sky-200 bg-sky-50/60 px-3 py-2 text-xs leading-relaxed text-sky-950">
        <span className="font-semibold">Eligibility is data, not a recommendation.</span>{' '}
        Approval and coverage are stored facts. This directory does not rank,
        shortlist or authorise outreach, and coverage is never availability.
      </div>

      <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <DetailItem label="Legal name">
          {detail.legal_name ?? 'UNKNOWN'}
        </DetailItem>
        <DetailItem label="Country">{detail.country}</DetailItem>
        <DetailItem label="Languages">
          {detail.languages.length === 0 ? 'UNKNOWN' : detail.languages.join(', ')}
        </DetailItem>
        <DetailItem label="Created">{formatDateTime(detail.created_at)}</DetailItem>
        <DetailItem label="Last updated">{formatDateTime(detail.updated_at)}</DetailItem>
        <DetailItem label="Contacts logged">{detail.contacts.length}</DetailItem>
      </dl>

      <section aria-labelledby="contractor-coverage-heading">
        <h4
          id="contractor-coverage-heading"
          className="text-sm font-semibold text-slate-900"
        >
          Region coverage
        </h4>
        {detail.coverage.length === 0 ? (
          <p className="mt-1 text-sm text-slate-600">
            Coverage UNKNOWN. No region coverage is recorded for this contractor.
          </p>
        ) : (
          <ul className="mt-1 space-y-1 text-sm text-slate-700">
            {detail.coverage.map((coverage) => (
              <li key={coverage.region_id}>
                <span className="font-mono text-xs">{coverage.region_code}</span>{' '}
                {coverage.region_name} — <Badge tone="neutral">{coverage.coverage_level}</Badge>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="grid gap-5 lg:grid-cols-2">
        <section aria-labelledby="contractor-capabilities-heading">
          <h4
            id="contractor-capabilities-heading"
            className="text-sm font-semibold text-slate-900"
          >
            Capabilities
          </h4>
          {detail.capabilities.length === 0 ? (
            <p className="mt-1 text-sm text-slate-600">
              Capabilities UNKNOWN. No capability is recorded.
            </p>
          ) : (
            <ul className="mt-1 space-y-1 text-sm text-slate-700">
              {detail.capabilities.map((capability) => (
                <li key={capability.capability}>
                  {capability.capability}{' '}
                  <Badge tone={capability.verified ? 'success' : 'warning'}>
                    {capability.verified ? 'VERIFIED' : 'UNVERIFIED'}
                  </Badge>
                  {capability.evidence_ref ? (
                    <span className="ml-1 text-xs text-slate-500">
                      evidence {capability.evidence_ref}
                    </span>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </section>

        <section aria-labelledby="contractor-qualifications-heading">
          <h4
            id="contractor-qualifications-heading"
            className="text-sm font-semibold text-slate-900"
          >
            Qualifications
          </h4>
          {detail.qualifications.length === 0 ? (
            <p className="mt-1 text-sm text-slate-600">
              No verified qualification recorded. Unknown is not a negative
              finding; shortlist eligibility is checked per case.
            </p>
          ) : (
            <ul className="mt-1 space-y-1 text-sm text-slate-700">
              {detail.qualifications.map((qualification, index) => (
                <li key={`${qualification.type}-${index}`}>
                  {qualification.type}{' '}
                  <Badge tone={qualification.verified ? 'success' : 'warning'}>
                    {qualification.verified ? 'VERIFIED' : 'UNVERIFIED'}
                  </Badge>
                  {qualification.evidence_ref ? (
                    <span className="ml-1 text-xs text-slate-500">
                      evidence {qualification.evidence_ref}
                    </span>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <section aria-labelledby="contractor-contact-details-heading">
          <h4
            id="contractor-contact-details-heading"
            className="text-sm font-semibold text-slate-900"
          >
            Fictional contact details
          </h4>
          {detail.contact_details ? (
            <dl className="mt-1 space-y-1 text-sm text-slate-700">
              {detail.contact_details.email ? (
                <div>
                  <dt className="inline font-medium">Email: </dt>
                  <dd className="inline">{detail.contact_details.email}</dd>
                </div>
              ) : null}
              {detail.contact_details.phone ? (
                <div>
                  <dt className="inline font-medium">Phone: </dt>
                  <dd className="inline">{detail.contact_details.phone}</dd>
                </div>
              ) : null}
              {detail.contact_details.website ? (
                <div>
                  <dt className="inline font-medium">Website: </dt>
                  <dd className="inline">{detail.contact_details.website}</dd>
                </div>
              ) : null}
              {detail.contact_details.address ? (
                <div>
                  <dt className="inline font-medium">Address: </dt>
                  <dd className="inline">{detail.contact_details.address}</dd>
                </div>
              ) : null}
            </dl>
          ) : (
            <p className="mt-1 text-sm text-slate-600">
              Contact details UNKNOWN — no fictional contact details are recorded.
            </p>
          )}
        </section>

        <section aria-labelledby="contractor-cooperation-heading">
          <h4
            id="contractor-cooperation-heading"
            className="text-sm font-semibold text-slate-900"
          >
            Cooperation history
          </h4>
          {cooperation.length === 0 ? (
            <p className="mt-1 text-sm text-slate-600">
              Cooperation history UNKNOWN — no recorded engagements.
            </p>
          ) : (
            <dl className="mt-1 space-y-1 text-sm text-slate-700">
              {cooperation.map(([key, value]) => (
                <div key={key}>
                  <dt className="inline font-medium">{key}: </dt>
                  <dd className="inline">{displayValue(value)}</dd>
                </div>
              ))}
            </dl>
          )}
        </section>
      </div>

      <section aria-labelledby="contractor-notes-heading">
        <h4 id="contractor-notes-heading" className="text-sm font-semibold text-slate-900">
          Notes
        </h4>
        <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed text-slate-700">
          {detail.notes ?? 'No notes recorded.'}
        </p>
      </section>

      <section aria-labelledby="contractor-log-heading">
        <h4 id="contractor-log-heading" className="text-sm font-semibold text-slate-900">
          Contact log
        </h4>
        <p className="mt-1 text-xs leading-relaxed text-slate-500">
          Contact attempts are recorded manually; the platform sends no email,
          SMS or call. Reply text is untrusted external data — it is displayed
          as text, never rendered as HTML and never treated as an instruction.
        </p>
        {detail.contacts.length === 0 ? (
          <p className="mt-2 rounded-md border border-dashed border-slate-300 bg-slate-50/70 px-3 py-2 text-sm text-slate-600">
            No contact attempts recorded. This is not evidence that no contact
            occurred.
          </p>
        ) : (
          <ol className="mt-2 space-y-2">
            {detail.contacts.map((contact) => (
              <li
                key={contact.id}
                className="rounded-md border border-slate-200 bg-white px-3 py-2"
              >
                <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                  <Badge tone="neutral">{contact.channel}</Badge>
                  <Badge tone="neutral">{contact.direction}</Badge>
                  <span>{formatDateTime(contact.occurred_at)}</span>
                  <Badge tone="warning" className="border-dashed">
                    UNTRUSTED DATA
                  </Badge>
                </div>
                <p className="mt-1 text-sm font-medium text-slate-800">
                  {contact.summary}
                </p>
                {contact.body ? (
                  <p className="mt-1 whitespace-pre-wrap break-words text-sm text-slate-700">
                    {contact.body}
                  </p>
                ) : (
                  <p className="mt-1 text-xs text-slate-500">No reply text recorded.</p>
                )}
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}
