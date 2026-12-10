import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, NavLink, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { AiBadge, ModeBadge } from '@/components/ui/ModeBadges';
import { NotificationBell } from '@/components/notifications/NotificationBell';
import {
  ChevronDownIcon,
  LogOutIcon,
  SlidersIcon,
  TreeMark,
} from '@/components/ui/icons';
import { resolveActiveRegion } from '@/lib/currentRegion';
import { useAuth, userDisplayName } from '@/state/auth';
import { cn } from '@/lib/cn';

function useDismissable<T extends HTMLElement>(
  open: boolean,
  close: () => void,
) {
  const ref = useRef<T | null>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (
        ref.current &&
        event.target instanceof Node &&
        !ref.current.contains(event.target)
      ) {
        close();
      }
    };
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') close();
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open, close]);

  return ref;
}

function formatRole(role: string): string {
  return role
    .toLowerCase()
    .split(/[_\s-]+/)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

function formatRoles(roles: readonly string[] | undefined): string {
  if (!roles || roles.length === 0) return 'No role';
  return roles.map(formatRole).join(' · ');
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return '?';
  const first = parts[0]?.charAt(0) ?? '';
  const last = parts.length > 1 ? (parts[parts.length - 1]?.charAt(0) ?? '') : '';
  return `${first}${last}`.toUpperCase();
}

export function TopBar() {
  const auth = useAuth();
  const navigate = useNavigate();
  const { regionCode } = useParams();
  const [searchParams] = useSearchParams();
  const activeMode = searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
  const [userOpen, setUserOpen] = useState(false);
  const userButtonRef = useRef<HTMLButtonElement | null>(null);

  const closeUser = useCallback(() => setUserOpen(false), []);
  const userRef = useDismissable<HTMLDivElement>(userOpen, closeUser);

  useEffect(() => {
    if (!userOpen) return;
    const onEscape = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') {
        userButtonRef.current?.focus();
      }
    };
    document.addEventListener('keydown', onEscape);
    return () => document.removeEventListener('keydown', onEscape);
  }, [userOpen]);

  const activeRegion = resolveActiveRegion(auth.regions, regionCode);
  const displayName = userDisplayName(auth.user);
  const homeHref = activeRegion ? `/r/${activeRegion.code}/workspace` : '/';
  const regionsLabel =
    auth.regions.length === 1 ? '1 region' : `${auth.regions.length} regions`;

  const signOut = async () => {
    setUserOpen(false);
    await auth.logout();
    navigate('/login', { replace: true });
  };

  return (
    <header className="border-b border-white/10 bg-ink text-white">
      <div className="mx-auto flex min-h-14 max-w-[1600px] flex-wrap items-center justify-between gap-3 px-3 py-1.5 sm:px-6">
        <Link
          to={homeHref}
          className="flex items-center gap-2.5 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-300 focus-visible:ring-offset-2 focus-visible:ring-offset-ink"
          aria-label="Timber Intelligence home"
        >
          <span className="grid h-9 w-9 place-items-center rounded-md bg-brand-700 text-brand-50 ring-1 ring-brand-500/50">
            <TreeMark width={22} height={22} />
          </span>
          <span className="leading-tight">
            <span className="block text-sm font-semibold tracking-[0.02em]">
              Timber Intelligence
            </span>
            <span className="block text-[10px] font-medium uppercase tracking-[0.16em] text-slate-400">
              Acquisition desk · Phase 1
            </span>
          </span>
        </Link>

        <div className="flex min-w-0 flex-wrap items-center justify-end gap-2 sm:gap-3">
          <nav aria-label="Global" className="flex items-center">
            <NavLink
              to="/admin"
              end={false}
              className={({ isActive }) =>
                cn(
                  'inline-flex min-h-9 items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-300 focus-visible:ring-offset-2 focus-visible:ring-offset-ink',
                  isActive
                    ? 'bg-white/15 font-semibold text-white ring-1 ring-white/25'
                    : 'text-slate-200 hover:bg-white/10 hover:text-white',
                )
              }
            >
              <SlidersIcon className="shrink-0 opacity-85" />
              <span>Administration</span>
            </NavLink>
          </nav>

          <div className="flex items-center gap-1.5">
            <div role="group" aria-label="Data mode" className="flex">
              <ModeBadge mode={activeMode} />
            </div>
            <div role="group" aria-label="AI mode" className="flex">
              <AiBadge onDark />
            </div>
          </div>

          <NotificationBell activeRegionCode={activeRegion?.code} />

          <div className="relative" ref={userRef}>
            <button
              ref={userButtonRef}
              type="button"
              className="inline-flex min-h-9 items-center gap-2 rounded-md px-1.5 py-1 text-slate-200 transition-colors hover:bg-white/10 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-300 focus-visible:ring-offset-2 focus-visible:ring-offset-ink"
              aria-haspopup="menu"
              aria-expanded={userOpen}
              aria-controls="user-menu"
              aria-label={`User menu for ${displayName}`}
              onClick={() => {
                setUserOpen((open) => !open);
              }}
            >
              <span
                aria-hidden="true"
                className="grid h-7 w-7 place-items-center rounded-full bg-slate-700 text-[11px] font-semibold text-white ring-1 ring-white/20"
              >
                {initials(displayName)}
              </span>
              <span className="hidden text-left lg:block">
                <span className="block max-w-40 truncate text-xs font-medium">
                  {displayName}
                </span>
                <span className="block text-[10px] uppercase tracking-wider text-slate-400">
                  {auth.user ? formatRoles(auth.user.roles) : 'No session'}
                </span>
              </span>
              <ChevronDownIcon className="text-slate-400" />
            </button>
            {userOpen ? (
              <div
                id="user-menu"
                role="menu"
                aria-label="User menu"
                className="animate-panel-in absolute right-0 z-50 mt-2 w-64 origin-top-right rounded-lg border border-slate-200 bg-white p-2 text-slate-900 shadow-xl"
              >
                <div className="border-b border-slate-100 px-2 pb-2">
                  <p className="truncate text-sm font-semibold">{displayName}</p>
                  <p className="truncate text-xs text-slate-500">
                    {auth.user ? `@${auth.user.username}` : 'No username available'}
                  </p>
                  <p className="mt-1 text-[11px] uppercase tracking-wide text-slate-500">
                    {formatRoles(auth.user?.roles)} · {regionsLabel}
                  </p>
                </div>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => void signOut()}
                  className={cn(
                    'mt-1 flex w-full items-center gap-2 rounded-md px-2 py-2 text-left text-sm text-slate-700',
                    'hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600',
                  )}
                >
                  <LogOutIcon />
                  Sign out
                </button>
              </div>
            ) : null}
          </div>
        </div>
      </div>
    </header>
  );
}
