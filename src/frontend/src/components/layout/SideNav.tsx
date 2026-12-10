import { NavLink, useSearchParams } from 'react-router-dom';
import {
  AlertIcon,
  BookIcon,
  BriefcaseIcon,
  ClipboardIcon,
  MapIcon,
  UsersIcon,
} from '@/components/ui/icons';
import type { RegionDefinition } from '@/lib/regions';
import { cn } from '@/lib/cn';

interface SideNavProps {
  activeRegion: RegionDefinition | undefined;
}

function navClass({ isActive }: { isActive: boolean }): string {
  return cn(
    'flex items-center gap-2.5 whitespace-nowrap rounded-md px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1',
    isActive
      ? 'border-l-2 border-brand-600 bg-brand-50/80 font-semibold text-brand-950 ring-1 ring-inset ring-brand-200/80'
      : 'border-l-2 border-transparent font-medium text-slate-600 hover:bg-slate-100/80 hover:text-slate-900',
  );
}

export function SideNav({ activeRegion }: SideNavProps) {
  const [searchParams] = useSearchParams();
  const base = activeRegion ? `/r/${activeRegion.code}` : null;
  const modeQuery = searchParams.get('mode') === 'REPLAY' ? '?mode=REPLAY' : '';

  return (
    <aside className="border-b border-slate-200/90 bg-white lg:sticky lg:top-0 lg:min-h-[calc(100vh-6.5rem)] lg:w-60 lg:shrink-0 lg:self-start lg:border-b-0 lg:border-r">
      <nav
        aria-label="Primary"
        className="flex gap-1 overflow-x-auto p-2 lg:flex-col lg:gap-0.5 lg:p-3"
      >
        <p className="hidden px-3 pb-1 pt-1.5 text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500 lg:block">
          Region workspace
        </p>
        {base ? (
          <>
            <NavLink to={`${base}/workspace${modeQuery}`} className={navClass}>
              <MapIcon className="shrink-0 opacity-75" />
              <span>Workspace</span>
            </NavLink>
            <NavLink to={`${base}/alerts${modeQuery}`} className={navClass}>
              <AlertIcon className="shrink-0 opacity-75" />
              <span>Alerts</span>
            </NavLink>
            <NavLink to={`${base}/stockpile${modeQuery}`} className={navClass}>
              <ClipboardIcon className="shrink-0 opacity-75" />
              <span>Stockpile</span>
            </NavLink>
            <NavLink to={`${base}/cases${modeQuery}`} className={navClass}>
              <BriefcaseIcon className="shrink-0 opacity-75" />
              <span>Opportunities</span>
            </NavLink>
            <NavLink to={`${base}/contractors${modeQuery}`} className={navClass}>
              <UsersIcon className="shrink-0 opacity-75" />
              <span>Contractors</span>
            </NavLink>
            <NavLink to={`${base}/catalogue${modeQuery}`} className={navClass}>
              <BookIcon className="shrink-0 opacity-75" />
              <span>Timber catalogue</span>
            </NavLink>
          </>
        ) : (
          <p className="px-3 py-2 text-xs text-slate-500">No region selected.</p>
        )}
      </nav>
    </aside>
  );
}
