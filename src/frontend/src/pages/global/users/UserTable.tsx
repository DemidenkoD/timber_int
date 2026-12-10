import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { formatDateTime } from '@/lib/format';
import type { AdminUser } from '@/lib/apiUsers';
import {
  permissionsText,
  regionScopeText,
  rolesText,
  sortUsers,
} from '@/pages/global/users/model';

interface UserTableProps {
  users: readonly AdminUser[];
  onEdit: (user: AdminUser) => void;
}

/**
 * Admin user list (specs/08 §4.9, D-65). There is no password or hash column
 * and no delete action. The only row action is Edit; deactivation is a field on
 * the edit form.
 */
export function UserTable({ users, onEdit }: UserTableProps) {
  return (
    <div
      className="table-scroll focus-visible:outline-none"
      tabIndex={0}
      role="region"
      aria-label="User accounts table, scrollable"
    >
      <table aria-label="User accounts" className="w-full border-collapse text-sm">
        <caption className="sr-only">
          User accounts with roles, region scope, active state and grants.
          Passwords and hashes are never returned by the API. There is no delete
          action; deactivate an account instead.
        </caption>
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50 text-xs text-slate-700">
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Username
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Display name
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Roles
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Region scope
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Active
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Grants
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Effective grants
            </th>
            <th scope="col" className="px-2.5 py-2 text-left font-semibold">
              Created
            </th>
            <th scope="col" className="px-2.5 py-2 text-right font-semibold">
              Actions
            </th>
          </tr>
        </thead>
        <tbody>
          {sortUsers(users).map((user) => (
            <tr
              key={user.id}
              data-testid={`user-row-${user.username}`}
              className="border-b border-slate-100 align-top hover:bg-slate-50/70"
            >
              <th scope="row" className="px-2.5 py-2 text-left font-mono text-xs font-semibold">
                {user.username}
              </th>
              <td className="px-2.5 py-2 text-xs text-slate-800">{user.display_name}</td>
              <td className="px-2.5 py-2 text-xs text-slate-700">{rolesText(user.roles)}</td>
              <td className="px-2.5 py-2 text-xs text-slate-700">{regionScopeText(user)}</td>
              <td className="whitespace-nowrap px-2.5 py-2 text-xs">
                {user.active ? (
                  <Badge tone="success">Active</Badge>
                ) : (
                  <Badge tone="neutral">Inactive</Badge>
                )}
              </td>
              <td className="px-2.5 py-2 text-xs text-slate-700">
                {user.permissions.length === 0 ? (
                  <span className="text-slate-500">{permissionsText(user.permissions)}</span>
                ) : (
                  <span className="font-mono text-[11px]">{permissionsText(user.permissions)}</span>
                )}
              </td>
              <td className="px-2.5 py-2 text-xs text-slate-700">
                {user.effective_permissions.length === 0 ? (
                  <span className="text-slate-500">None</span>
                ) : (
                  <span className="font-mono text-[11px]">
                    {permissionsText(user.effective_permissions)}
                  </span>
                )}
              </td>
              <td className="whitespace-nowrap px-2.5 py-2 text-xs text-slate-600">
                {formatDateTime(user.created_at)}
              </td>
              <td className="whitespace-nowrap px-2.5 py-2 text-right">
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => onEdit(user)}
                  aria-label={`Edit ${user.username}`}
                >
                  Edit
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
