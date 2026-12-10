import type { RegionRecord } from '@/lib/api';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { USER_PERMISSIONS, USER_ROLES } from '@/lib/apiUsers';
import type { CreateDraft } from '@/pages/global/users/model';
import { toggleValue } from '@/pages/global/users/model';
import type { LoadFailure } from '@/pages/global/reporting';

interface UserCreateFormProps {
  draft: CreateDraft;
  regions: readonly RegionRecord[];
  submitting: boolean;
  failure: LoadFailure | null;
  onChange: (draft: CreateDraft) => void;
  onSubmit: () => void;
}

const inputClass =
  'min-h-9 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600';
const labelClass =
  'mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500';

/**
 * Admin create form (specs/08 §4.9, D-65). An account with no grant starts
 * read-only and the only grant offered is `CASE_OPEN`. The admin-supplied
 * initial password is write-only: it is kept in local form state, submitted
 * once, and never echoed in a success message, list column or summary.
 */
export function UserCreateForm({
  draft,
  regions,
  submitting,
  failure,
  onChange,
  onSubmit,
}: UserCreateFormProps) {
  const adminSelected = draft.roles.includes('admin');

  const toggleRole = (role: (typeof USER_ROLES)[number]['value']) => {
    const roles = toggleValue(draft.roles, role);
    onChange({
      ...draft,
      roles,
      allRegions: roles.includes('admin') ? draft.allRegions : false,
    });
  };

  return (
    <section
      aria-labelledby="user-create-heading"
      className="rounded-lg border border-slate-200/90 bg-white p-4 shadow-panel"
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <h2 id="user-create-heading" className="text-sm font-semibold text-slate-900">
          Create an account
        </h2>
        <HelpTip label="Create an account">
          An account with no grant starts read-only, and the only v0.2 grant is
          CASE_OPEN.
        </HelpTip>
      </div>
      <p className="mt-0.5 max-w-3xl text-xs leading-relaxed text-slate-600">
        Accounts are never deleted. The initial password is hashed server-side and
        is never returned, logged or audited.
      </p>

      <form
        className="mt-3 space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit();
        }}
      >
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          <div>
            <label htmlFor="user-create-username" className={labelClass}>
              Username
            </label>
            <input
              id="user-create-username"
              required
              minLength={3}
              maxLength={64}
              pattern="[a-z0-9][a-z0-9._-]*"
              autoComplete="off"
              value={draft.username}
              onChange={(event) => onChange({ ...draft, username: event.target.value })}
              className={`${inputClass} font-mono`}
            />
            <p className="mt-1 text-[11px] text-slate-500">
              Lowercase letters, digits, dot, underscore or hyphen. This is not a
              password and cannot be changed later in v0.2.
            </p>
          </div>

          <div>
            <label htmlFor="user-create-display-name" className={labelClass}>
              Display name
            </label>
            <input
              id="user-create-display-name"
              required
              maxLength={128}
              value={draft.displayName}
              onChange={(event) => onChange({ ...draft, displayName: event.target.value })}
              className={inputClass}
            />
          </div>

          <div>
            <label htmlFor="user-create-password" className={labelClass}>
              Initial password
            </label>
            <input
              id="user-create-password"
              type="password"
              required
              minLength={8}
              maxLength={128}
              autoComplete="new-password"
              value={draft.password}
              onChange={(event) => onChange({ ...draft, password: event.target.value })}
              aria-describedby="user-create-password-help"
              className={inputClass}
            />
            <p id="user-create-password-help" className="mt-1 text-[11px] text-slate-500">
              Admin-supplied, at least 8 characters. It is sent once and is never
              displayed again, logged or written to an audit summary.
            </p>
          </div>
        </div>

        <fieldset>
          <legend className={labelClass}>Roles (at least one)</legend>
          <div className="flex flex-wrap gap-3">
            {USER_ROLES.map((role) => (
              <label key={role.value} className="inline-flex items-center gap-1.5 text-xs text-slate-800">
                <input
                  type="checkbox"
                  checked={draft.roles.includes(role.value)}
                  onChange={() => toggleRole(role.value)}
                  className="h-3.5 w-3.5 rounded border-slate-300 text-brand-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                />
                {role.label}
              </label>
            ))}
          </div>
        </fieldset>

        <fieldset>
          <legend className={labelClass}>Region scope</legend>
          <label className="mb-1.5 inline-flex items-center gap-1.5 text-xs text-slate-800">
            <input
              type="checkbox"
              checked={draft.allRegions && adminSelected}
              disabled={!adminSelected}
              onChange={(event) => onChange({ ...draft, allRegions: event.target.checked })}
              className="h-3.5 w-3.5 rounded border-slate-300 text-brand-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            />
            All regions (requires the admin role)
          </label>
          <div className="flex flex-wrap gap-3">
            {regions.map((region) => (
              <label key={region.id} className="inline-flex items-center gap-1.5 text-xs text-slate-800">
                <input
                  type="checkbox"
                  checked={draft.regionIds.includes(region.id)}
                  disabled={draft.allRegions && adminSelected}
                  onChange={() =>
                    onChange({
                      ...draft,
                      regionIds: toggleValue(draft.regionIds, region.id),
                    })
                  }
                  className="h-3.5 w-3.5 rounded border-slate-300 text-brand-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                />
                <span className="font-mono text-[11px] font-semibold uppercase tracking-wide">
                  {region.code}
                </span>
                {region.name}
              </label>
            ))}
          </div>
          {regions.length === 0 ? (
            <p className="text-[11px] text-slate-500">
              The LIVE region directory is not loaded, so no region id can be
              offered. No id is guessed.
            </p>
          ) : null}
        </fieldset>

        <fieldset>
          <legend className={labelClass}>Permissions</legend>
          {USER_PERMISSIONS.map((permission) => (
            <label key={permission.value} className="flex items-start gap-2 text-xs text-slate-800">
              <input
                type="checkbox"
                checked={draft.permissions.includes(permission.value)}
                onChange={() =>
                  onChange({
                    ...draft,
                    permissions: toggleValue(draft.permissions, permission.value),
                  })
                }
                className="mt-0.5 h-3.5 w-3.5 rounded border-slate-300 text-brand-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
              />
              <span>
                <span className="font-mono font-semibold">{permission.label}</span>{' '}
                — {permission.description}
              </span>
            </label>
          ))}
        </fieldset>

        {failure ? (
          <p
            role="alert"
            className="rounded-md border border-red-200 bg-red-50/70 px-3 py-2 text-sm text-red-900"
          >
            {failure.message}
          </p>
        ) : null}

        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" isLoading={submitting}>
            Create account
          </Button>
          <span className="text-[11px] text-slate-500">
            One create request is sent. The server decides duplicates (409) and
            invalid role, region or permission values (422).
          </span>
        </div>
      </form>
    </section>
  );
}
