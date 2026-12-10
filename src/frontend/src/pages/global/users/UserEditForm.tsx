import type { RegionRecord } from '@/lib/api';
import type { AdminUser } from '@/lib/apiUsers';
import { USER_PERMISSIONS, USER_ROLES } from '@/lib/apiUsers';
import { Button } from '@/components/ui/Button';
import type { EditDraft } from '@/pages/global/users/model';
import { toggleValue } from '@/pages/global/users/model';
import type { LoadFailure } from '@/pages/global/reporting';

interface UserEditFormProps {
  user: AdminUser;
  draft: EditDraft;
  regions: readonly RegionRecord[];
  submitting: boolean;
  failure: LoadFailure | null;
  onChange: (draft: EditDraft) => void;
  onSubmit: () => void;
  onCancel: () => void;
}

const labelClass =
  'mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500';

/**
 * Edit form (D-65). Editable: display name, roles, region scope, permissions
 * and active state. Username and password are shown as immutable facts only;
 * neither is an input and neither is submitted. There is no delete control.
 */
export function UserEditForm({
  user,
  draft,
  regions,
  submitting,
  failure,
  onChange,
  onSubmit,
  onCancel,
}: UserEditFormProps) {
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
      aria-labelledby="user-edit-heading"
      data-testid="user-edit-form"
      className="rounded-lg border border-brand-300 bg-brand-50/40 p-4 shadow-panel"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 id="user-edit-heading" className="text-sm font-semibold text-slate-900">
            Edit @{user.username}
          </h2>
          <p className="mt-0.5 text-xs text-slate-600">
            Username and password are not editable here. There is no delete
            action; deactivate the account instead. Every write is audited by the
            server.
          </p>
        </div>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>

      <form
        className="mt-3 space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit();
        }}
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="user-edit-display-name" className={labelClass}>
              Display name
            </label>
            <input
              id="user-edit-display-name"
              required
              maxLength={128}
              value={draft.displayName}
              onChange={(event) => onChange({ ...draft, displayName: event.target.value })}
              className="min-h-9 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            />
          </div>
          <label className="flex items-center gap-2 self-end pb-1.5 text-xs text-slate-800">
            <input
              type="checkbox"
              checked={draft.active}
              onChange={(event) => onChange({ ...draft, active: event.target.checked })}
              className="h-3.5 w-3.5 rounded border-slate-300 text-brand-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
            />
            Active (deactivating refuses the next request and sign-in)
          </label>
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

        <Button type="submit" size="sm" isLoading={submitting}>
          Save changes
        </Button>
      </form>
    </section>
  );
}
