import { NavLink, Outlet } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { HelpTip } from '@/components/ui/HelpTip';
import { CURRENT_MODE, ModeBadge } from '@/components/ui/ModeBadges';
import { cn } from '@/lib/cn';

const sections = [
  { to: '/admin', label: 'Overview', end: true },
  { to: '/admin/regions', label: 'Regions & points', end: false },
  { to: '/admin/thresholds', label: 'Rules & thresholds', end: false },
  { to: '/admin/integrations', label: 'Integrations & jobs', end: false },
  { to: '/admin/users', label: 'Users & roles', end: false },
  { to: '/admin/audit', label: 'Audit', end: false },
] as const;

export function AdminLayout() {
  return (
    <>
      {/*
       * No global freshness badge: each admin panel reports its own data state.
       * A page-wide UNKNOWN would contradict an integrations panel whose
       * providers are all OK, and a page-wide OK would overclaim.
       */}
      <header className="mb-5 border-b border-slate-200 pb-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
              Global administration
            </p>
            <h1 className="mt-1 text-2xl font-semibold tracking-tight text-slate-950 sm:text-[28px]">
              Administration
            </h1>
            <span className="mt-1 flex">
              <HelpTip label="Administration">
                Configuration, integration health, users and audit. Administration
                is global and does not change the selected region. Data state is
                reported per panel; this header makes no global freshness claim.
              </HelpTip>
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <ModeBadge mode={CURRENT_MODE} />
            <Badge
              tone="neutral"
              className="border-dashed"
              title="Administration is global and not scoped to the active region"
            >
              GLOBAL SCOPE
            </Badge>
          </div>
        </div>
      </header>

      <nav aria-label="Administration sections" className="mb-5 overflow-x-auto">
        <div className="flex min-w-max gap-1 rounded-lg border border-slate-200 bg-white p-1 shadow-panel">
          {sections.map((section) => (
            <NavLink
              key={section.to}
              to={section.to}
              end={section.end}
              className={({ isActive }) =>
                cn(
                  'rounded-md px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1',
                  isActive
                    ? 'bg-ink font-semibold text-white shadow-sm'
                    : 'font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-900',
                )
              }
            >
              {section.label}
            </NavLink>
          ))}
        </div>
      </nav>

      <Outlet />
    </>
  );
}
