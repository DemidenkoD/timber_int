import { useEffect } from 'react';
import { Navigate, Outlet, useParams } from 'react-router-dom';
import { NoPermittedRegion } from '@/components/ui/PageHeader';
import { findRegion } from '@/lib/regions';
import { writeLastRegion } from '@/lib/storage';
import { useAuth } from '@/state/auth';
import { ActiveRegionContext } from '@/state/region';

export function RegionLayout() {
  const auth = useAuth();
  const { regionCode } = useParams();
  const permitted = auth.regions;
  const region = findRegion(regionCode);
  const allowed =
    region && permitted.some((item) => item.code === region.code) ? region : undefined;

  useEffect(() => {
    if (allowed) writeLastRegion(allowed.code);
  }, [allowed]);

  if (permitted.length === 0) {
    return <NoPermittedRegion />;
  }

  if (!allowed) {
    const first = permitted[0];
    if (!first) return <NoPermittedRegion />;
    return <Navigate to={`/r/${first.code}/workspace`} replace />;
  }

  return (
    <ActiveRegionContext.Provider value={{ region: allowed, regions: permitted }}>
      <Outlet />
    </ActiveRegionContext.Provider>
  );
}
