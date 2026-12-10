import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { TreeMark } from '@/components/ui/icons';
import { useAuth } from '@/state/auth';

function BootScreen() {
  return (
    <div className="grid min-h-screen place-items-center bg-ink px-4 text-white">
      <div role="status" aria-live="polite" className="max-w-sm text-center">
        <div className="mx-auto grid h-14 w-14 place-items-center rounded-xl bg-brand-700 text-brand-50 ring-1 ring-brand-500/50">
          <TreeMark width={32} height={32} />
        </div>
        <p className="mt-4 text-sm font-semibold tracking-wide">
          Timber Intelligence
        </p>
        <p className="mt-2 text-xs uppercase tracking-[0.18em] text-slate-400">
          Restoring session
        </p>
        <div className="mx-auto mt-4 h-1 w-40 overflow-hidden rounded bg-white/10">
          <div className="h-full w-1/2 animate-pulse rounded bg-brand-400" />
        </div>
        <p className="mt-4 text-xs text-slate-400">
          No operational data is shown until the session is verified.
        </p>
      </div>
    </div>
  );
}

export function RequireAuth() {
  const auth = useAuth();
  const location = useLocation();

  if (auth.status === 'booting') return <BootScreen />;
  if (auth.status === 'anonymous') {
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: `${location.pathname}${location.search}` }}
      />
    );
  }
  return <Outlet />;
}
