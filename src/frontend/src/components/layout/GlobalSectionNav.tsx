import { Link, useLocation } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import {
  globalNavLinks,
  hasStockpileWriteRole,
  modeFromSearch,
  type GlobalSectionId,
} from '@/components/layout/globalNav';
import { cn } from '@/lib/cn';
import { useAuth } from '@/state/auth';

interface GlobalSectionNavProps {
  /**
   * The active global section, or `undefined` for an unrecognised `/global/*`
   * path. The section vocabulary is stable even when the path is not.
   */
  active: GlobalSectionId | undefined;
}

/**
 * Local navigation inside the global reporting panel (specs/08 §2, D-73).
 *
 * The destination switcher above the panel owns Global-vs-region selection;
 * these entries only move between the sections of the already-selected Global
 * destination, so they are ordinary links with `aria-current="page"` rather
 * than a second tablist. The destinations come from
 * `globalNavLinks(mode, roles)`, so the admin-only Users entry exists only for
 * an admin and every link preserves the `LIVE`/`REPLAY` mode.
 */
export function GlobalSectionNav({ active }: GlobalSectionNavProps) {
  const auth = useAuth();
  const location = useLocation();
  const mode = modeFromSearch(location.search);
  const links = globalNavLinks(mode, auth.user?.roles);
  // The global panel is read-only except for the stockpile, whose desired
  // edits and movements are ADMIN/MANAGER-global (specs/08 §2, D-89/D-90).
  const stockpileWriter =
    active === 'stockpile' && hasStockpileWriteRole(auth.user?.roles);

  return (
    <nav
      aria-label="Global sections"
      className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-slate-200/90 pb-2.5"
    >
      <span className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className="grid h-5 w-5 place-items-center rounded bg-brand-800 text-[10px] font-bold text-white"
        >
          G
        </span>
        <span className="text-[11px] font-semibold uppercase tracking-[0.14em] text-brand-950">
          Global reporting
        </span>
        <Badge
          tone={stockpileWriter ? 'warning' : 'info'}
          className={
            stockpileWriter
              ? undefined
              : 'border-brand-300 bg-white/80 text-brand-900'
          }
        >
          {stockpileWriter ? 'ADMIN/MANAGER edits' : 'Read-only'}
        </Badge>
      </span>

      <div className="flex scroll-px-3 flex-wrap items-center gap-1">
        {links.map((link) => {
          const current = link.id === active;
          return (
            <Link
              key={link.id}
              to={link.href}
              id={`global-section-${link.id}`}
              aria-current={current ? 'page' : undefined}
              className={cn(
                'inline-flex min-h-8 shrink-0 items-center rounded-md px-2.5 py-1.5 text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-700 focus-visible:ring-offset-2 focus-visible:ring-offset-brand-50',
                current
                  ? 'bg-white font-semibold text-brand-900 shadow-sm ring-1 ring-brand-300'
                  : 'font-medium text-slate-600 hover:bg-white/80 hover:text-slate-900',
              )}
            >
              {link.label}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
