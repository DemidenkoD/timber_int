import { Navigate } from 'react-router-dom';
import { NoPermittedRegion } from '@/components/ui/PageHeader';
import { resolveActiveRegion } from '@/lib/currentRegion';
import { useAuth } from '@/state/auth';

/** `/` → last-used permitted region, or the first permitted region. */
export function LandingRedirect() {
  const auth = useAuth();
  const region = resolveActiveRegion(auth.regions, undefined);
  if (!region) return <NoPermittedRegion />;
  return <Navigate to={`/r/${region.code}/workspace`} replace />;
}
