import { Navigate, useLocation } from 'react-router-dom';
import { NoPermittedRegion } from '@/components/ui/PageHeader';
import { resolveActiveRegion } from '@/lib/currentRegion';
import { useAuth } from '@/state/auth';

/**
 * Bare operational links (`/alerts`, `/cases/:id`, …) are deep-linkable and
 * resolve to the same screen under the active region without a reload.
 */
export function RegionRedirect() {
  const auth = useAuth();
  const location = useLocation();
  const region = resolveActiveRegion(auth.regions, undefined);

  if (!region) return <NoPermittedRegion />;

  const suffix =
    location.pathname === '/'
      ? '/workspace'
      : location.pathname === '/map'
        ? '/workspace'
        : location.pathname;
  return <Navigate to={`/r/${region.code}${suffix}${location.search}`} replace />;
}
