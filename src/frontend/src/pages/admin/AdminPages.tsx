import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { ArrowRightIcon } from '@/components/ui/icons';

const adminSections = [
  {
    to: '/admin/regions',
    title: 'Regions & points',
    detail: 'Geometry, active flag and monitoring-point configuration.',
    surface: 'CONFIG',
  },
  {
    to: '/admin/thresholds',
    title: 'Rules & thresholds',
    detail: 'Per-region wind, gust, precipitation and weather-code thresholds.',
    surface: 'READ-ONLY',
  },
  {
    to: '/admin/integrations',
    title: 'Integrations & jobs',
    detail: 'Provider status, last run, records, errors and schedule.',
    surface: 'TELEMETRY',
  },
  {
    to: '/admin/users',
    title: 'Users & roles',
    detail: 'Accounts, roles, region scope, active state and CASE_OPEN grants.',
    surface: 'ADMIN ONLY',
  },
  {
    to: '/admin/audit',
    title: 'Audit',
    detail: 'Append-only trail of human actions, system rules and AI events.',
    surface: 'READ-ONLY',
  },
] as const;

export function AdminOverviewPage() {
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {adminSections.map((section) => (
        <Link
          key={section.to}
          to={section.to}
          className="group rounded-lg border border-slate-200/90 bg-white p-4 shadow-panel transition-all hover:border-brand-300 hover:shadow-panel-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-2"
        >
          <div className="flex items-start justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-900">{section.title}</h2>
            <Badge
              tone="neutral"
              className={section.surface === 'ADMIN ONLY' ? 'border-dashed' : undefined}
            >
              {section.surface}
            </Badge>
          </div>
          <p className="mt-1 text-xs leading-relaxed text-slate-500">{section.detail}</p>
          <p className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-brand-700 underline underline-offset-4 group-hover:text-brand-900">
            <span>Open section</span>
            <ArrowRightIcon className="transition-transform motion-safe:group-hover:translate-x-0.5" />
          </p>
        </Link>
      ))}
    </div>
  );
}

export { AdminRegionsPage } from './RegionsPage';
export { AdminThresholdsPage } from './ThresholdsPage';
export { AdminIntegrationsPage } from './IntegrationsPage';
export { AdminAuditPage } from './AuditPage';
/** One screen, two entry points: the global Users tab and Administration. */
export { GlobalUsersPage as AdminUsersPage } from '@/pages/global/users/GlobalUsersPage';

