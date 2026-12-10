import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { PageHeader } from '@/components/ui/PageHeader';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PartialState,
} from '@/components/states';
import { modeFromSearch } from '@/components/layout/globalNav';
import {
  createAdminUser,
  fetchAdminUsers,
  updateAdminUser,
  USER_ROLES,
  type AdminUser,
  type AdminUserListResponse,
  type UserRoleValue,
} from '@/lib/apiUsers';
import { UserCreateForm } from '@/pages/global/users/UserCreateForm';
import { UserEditForm } from '@/pages/global/users/UserEditForm';
import { UserTable } from '@/pages/global/users/UserTable';
import {
  EMPTY_CREATE_DRAFT,
  accountCreatedNotice,
  createPayload,
  editDraftFrom,
  isAdminUser,
  updatePayload,
  type CreateDraft,
  type EditDraft,
} from '@/pages/global/users/model';
import { useRegionDirectory } from '@/pages/global/useRegionDirectory';
import {
  headerStatus,
  isAbort,
  toFailure,
  type LoadFailure,
  type Loadable,
} from '@/pages/global/reporting';
import { useAuth } from '@/state/auth';

const PAGE_SIZE = 25;

const CLIENT_ROLE_FAILURE: LoadFailure = {
  message: 'Select at least one role before creating the account.',
  code: 'CLIENT_VALIDATION',
};

const CLIENT_FIELD_FAILURE: LoadFailure = {
  message: 'Username, display name and initial password are required.',
  code: 'CLIENT_VALIDATION',
};

/**
 * Admin Users (T1-38, specs/08 §4.9, D-65).
 *
 * The same screen is the global Users tab and the Administration > Users
 * surface. The UI gate below is convenience only: the server enforces ADMIN on
 * every read and write. There is no delete action and no password reset; the
 * admin-supplied initial password is submitted once and never echoed.
 */
export function GlobalUsersPage() {
  const directory = useRegionDirectory('LIVE');
  const auth = useAuth();
  const adminGate = isAdminUser(auth.user);
  const [searchParams] = useSearchParams();
  const mode = modeFromSearch(searchParams.toString());
  const overviewHref = mode === 'REPLAY' ? '/global/overview?mode=REPLAY' : '/global/overview';
  const editFocusRef = useRef<HTMLDivElement | null>(null);

  const [q, setQ] = useState('');
  const [qDraft, setQDraft] = useState('');
  const [activeFilter, setActiveFilter] = useState<'all' | 'active' | 'inactive'>('all');
  const [roleFilter, setRoleFilter] = useState<UserRoleValue | ''>('');
  const [page, setPage] = useState(1);
  const [reload, setReload] = useState(0);
  const [list, setList] = useState<Loadable<AdminUserListResponse>>({
    kind: adminGate ? 'loading' : 'idle',
  });

  const [createDraft, setCreateDraft] = useState<CreateDraft>({ ...EMPTY_CREATE_DRAFT });
  const [creating, setCreating] = useState(false);
  const [createFailure, setCreateFailure] = useState<LoadFailure | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [editing, setEditing] = useState<AdminUser | null>(null);
  const [editDraft, setEditDraft] = useState<EditDraft | null>(null);
  const [updating, setUpdating] = useState(false);
  const [editFailure, setEditFailure] = useState<LoadFailure | null>(null);

  // The edit form opens above the list, so move focus to it and let the region
  // role announce the change for keyboard and screen-reader users.
  useEffect(() => {
    if (editing) editFocusRef.current?.focus();
  }, [editing]);

  useEffect(() => {
    if (!adminGate) return;
    let cancelled = false;
    const controller = new AbortController();
    setList({ kind: 'loading' });

    fetchAdminUsers(
      {
        q: q || undefined,
        active: activeFilter === 'all' ? undefined : activeFilter === 'active',
        role: roleFilter || undefined,
        page,
        pageSize: PAGE_SIZE,
      },
      controller.signal,
    )
      .then((data) => {
        if (!cancelled) setList({ kind: 'loaded', data });
      })
      .catch((error: unknown) => {
        if (cancelled || isAbort(error)) return;
        setList({ kind: 'error', failure: toFailure(error) });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [adminGate, q, activeFilter, roleFilter, page, reload]);

  const handleCreate = async () => {
    const payload = createPayload(createDraft);
    setCreateFailure(null);
    if (!payload.username || !payload.display_name || !payload.password) {
      setCreateFailure(CLIENT_FIELD_FAILURE);
      return;
    }
    if (payload.roles.length === 0) {
      setCreateFailure(CLIENT_ROLE_FAILURE);
      return;
    }
    setCreating(true);
    try {
      const created = await createAdminUser(payload);
      // Clear the write-only field as soon as the request resolves. The notice
      // names the account only; the password is never rendered or logged.
      setCreateDraft({ ...EMPTY_CREATE_DRAFT });
      setNotice(accountCreatedNotice(created));
      setPage(1);
      setReload((value) => value + 1);
    } catch (error: unknown) {
      setCreateFailure(toFailure(error));
    } finally {
      setCreating(false);
    }
  };

  const startEdit = (user: AdminUser) => {
    setEditing(user);
    setEditDraft(editDraftFrom(user));
    setEditFailure(null);
    setNotice(null);
  };

  const cancelEdit = () => {
    setEditing(null);
    setEditDraft(null);
    setEditFailure(null);
  };

  const handleUpdate = async () => {
    if (!editing || !editDraft) return;
    setEditFailure(null);
    if (editDraft.roles.length === 0) {
      setEditFailure(CLIENT_ROLE_FAILURE);
      return;
    }
    setUpdating(true);
    try {
      const updated = await updateAdminUser(editing.id, updatePayload(editDraft));
      setNotice(`Account @${updated.username} updated. The change is audited.`);
      cancelEdit();
      setReload((value) => value + 1);
    } catch (error: unknown) {
      setEditFailure(toFailure(error));
    } finally {
      setUpdating(false);
    }
  };

  const header = (
    <PageHeader
      eyebrow="Global administration · admin only"
      title="Users"
      description="Accounts are never deleted; the initial password is never displayed again."
      help="Create and edit accounts, roles, region scope, active state and the CASE_OPEN grant. The server is the authority for every read and write."
      status={adminGate ? headerStatus(list) : 'UNKNOWN'}
      actions={
        <>
          <Badge tone="neutral" className="border-dashed">
            Global accounts · no data mode
          </Badge>
          <Badge tone="neutral" className="border-dashed">
            Server-enforced admin
          </Badge>
        </>
      }
    />
  );

  if (!adminGate) {
    return (
      <div data-testid="global-users-page">
        {header}
        <section
          role="alert"
          aria-labelledby="users-denied-heading"
          className="rounded-lg border border-red-200 bg-red-50/60 px-4 py-4"
        >
          <h2 id="users-denied-heading" className="text-sm font-semibold text-red-950">
            Administrator access required
          </h2>
          <p className="mt-1 max-w-prose text-sm leading-relaxed text-red-900">
            Your account does not hold the admin role, so no user record is
            loaded or displayed. This is an explicit denial, not an empty
            directory.
          </p>
          <p className="mt-2 text-xs leading-relaxed text-red-900">
            UI hiding is not authorization: <code>GET /admin/users</code>,{' '}
            <code>POST /admin/users</code> and <code>PATCH /admin/users/…</code>{' '}
            are enforced server-side for every request.
          </p>
          <p className="mt-3">
            <Link
              to={overviewHref}
              className="text-sm font-medium text-brand-800 underline decoration-brand-300 underline-offset-2 hover:text-brand-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1"
            >
              Open the global Overview
            </Link>
          </p>
        </section>
      </div>
    );
  }

  const data = list.kind === 'loaded' ? list.data : null;
  const totalPages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  return (
    <div data-testid="global-users-page">
      {header}

      <p className="mb-3 rounded-md border border-slate-200/90 bg-white px-3 py-2 text-[11px] leading-relaxed text-slate-600">
        This screen is the global Users tab and the Administration &gt; Users
        surface. Visibility is not authorization: the API is the authority for
        every account read and write.
      </p>

      {notice ? (
        <p
          role="status"
          data-testid="user-notice"
          className="mb-3 rounded-md border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-sm text-emerald-950"
        >
          {notice}
        </p>
      ) : null}

      <div className="space-y-4">
        <UserCreateForm
          draft={createDraft}
          regions={directory.records}
          submitting={creating}
          failure={createFailure}
          onChange={setCreateDraft}
          onSubmit={() => void handleCreate()}
        />

        {editing && editDraft ? (
          <div
            ref={editFocusRef}
            tabIndex={-1}
            role="region"
            aria-label={`Edit account ${editing.username}`}
            data-testid="user-edit-focus"
            className="focus:outline-none"
          >
            <UserEditForm
              user={editing}
              draft={editDraft}
              regions={directory.records}
              submitting={updating}
              failure={editFailure}
              onChange={setEditDraft}
              onSubmit={() => void handleUpdate()}
              onCancel={cancelEdit}
            />
          </div>
        ) : null}

        <section
          aria-labelledby="user-list-heading"
          className="rounded-lg border border-slate-200/90 bg-white shadow-panel"
        >
          <div className="flex flex-wrap items-end justify-between gap-2 border-b border-slate-200/80 bg-slate-50/70 px-4 py-2.5">
            <div>
              <h2 id="user-list-heading" className="text-sm font-semibold text-slate-900">
                Accounts
              </h2>
              <p className="mt-0.5 text-xs text-slate-600">
                No password or hash is ever returned. No delete action exists;
                deactivate through Edit.
              </p>
            </div>
            <form
              className="flex items-end gap-2"
              onSubmit={(event) => {
                event.preventDefault();
                setPage(1);
                setQ(qDraft.trim());
              }}
            >
              <div>
                <label
                  htmlFor="users-q"
                  className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                >
                  Search
                </label>
                <input
                  id="users-q"
                  value={qDraft}
                  onChange={(event) => setQDraft(event.target.value)}
                  placeholder="Username or display name"
                  className="min-h-8 w-52 rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                />
              </div>
              <div>
                <label
                  htmlFor="users-active"
                  className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                >
                  State
                </label>
                <select
                  id="users-active"
                  value={activeFilter}
                  onChange={(event) => {
                    setPage(1);
                    setActiveFilter(event.target.value as 'all' | 'active' | 'inactive');
                  }}
                  className="min-h-8 rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                >
                  <option value="all">All</option>
                  <option value="active">Active</option>
                  <option value="inactive">Inactive</option>
                </select>
              </div>
              <div>
                <label
                  htmlFor="users-role"
                  className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                >
                  Role
                </label>
                <select
                  id="users-role"
                  value={roleFilter}
                  onChange={(event) => {
                    setPage(1);
                    setRoleFilter(event.target.value as UserRoleValue | '');
                  }}
                  className="min-h-8 rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                >
                  <option value="">All roles</option>
                  {USER_ROLES.map((role) => (
                    <option key={role.value} value={role.value}>
                      {role.label}
                    </option>
                  ))}
                </select>
              </div>
              <Button type="submit" size="sm" variant="secondary">
                Search
              </Button>
            </form>
          </div>

          <div className="px-4 py-3.5">
            {list.kind === 'loading' ? (
              <LoadingState label="user accounts" />
            ) : list.kind === 'error' ? (
              <div className="space-y-3">
                <ErrorState
                  title={
                    list.failure.status === 403
                      ? 'User directory access denied'
                      : 'User accounts could not be loaded'
                  }
                  message={list.failure.message}
                  requestId={list.failure.requestId}
                  onRetry={
                    list.failure.status === 403
                      ? undefined
                      : () => setReload((value) => value + 1)
                  }
                />
                {list.failure.status === 403 ? (
                  <p className="text-xs leading-relaxed text-slate-600">
                    The server denied this read before returning any account.
                    This is an explicit denial, not an empty directory.{' '}
                    <Link
                      to={overviewHref}
                      className="font-medium text-brand-800 underline decoration-brand-300 underline-offset-2 hover:text-brand-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1"
                    >
                      Open the global Overview
                    </Link>
                  </p>
                ) : null}
              </div>
            ) : data ? (
              <div className="space-y-3">
                {data.items.length > 0 ? (
                  <UserTable users={data.items} onEdit={startEdit} />
                ) : (
                  <EmptyState
                    title="No user account matches these filters"
                    description="The server returned no account. An empty list here is a filtered read, not proof that no account exists; clear the filters to check the full directory."
                  />
                )}
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200/90 bg-white px-3 py-2 text-xs text-slate-700">
                  <p>
                    {data.total === 0
                      ? 'No accounts'
                      : `Rows ${data.page === 1 ? 1 : (data.page - 1) * data.page_size + 1}–${Math.min(
                          data.total,
                          data.page * data.page_size,
                        )} of ${data.total}`}{' '}
                    · page {data.page} of {totalPages}
                  </p>
                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={data.page <= 1}
                      onClick={() => setPage((value) => Math.max(1, value - 1))}
                    >
                      Previous page
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={data.page >= totalPages}
                      onClick={() => setPage((value) => value + 1)}
                    >
                      Next page
                    </Button>
                  </div>
                </div>
              </div>
            ) : null}

            {directory.failure ? (
              <PartialState
                title="Region directory unavailable"
                description={`${directory.failure.message} Region ids cannot be offered for a new account scope; no id is guessed.`}
              />
            ) : null}
          </div>
        </section>

        <p className="rounded-md border border-slate-200/90 bg-white px-3 py-2 text-[11px] leading-relaxed text-slate-600">
          Every account write is audited as <code>user.created</code> or{' '}
          <code>user.updated</code> with the actor and changed fields. The initial
          password is never part of the audit payload.
        </p>
      </div>
    </div>
  );
}
