import { findRegion, type RegionDefinition } from '@/lib/regions';
import { readLastRegion } from '@/lib/storage';

/**
 * Resolve the region that global chrome should mark as selected. A valid route
 * parameter wins, then the last-used region, then the first permitted region.
 */
export function resolveActiveRegion(
  regions: RegionDefinition[],
  routeCode: string | undefined,
): RegionDefinition | undefined {
  const fromRoute = findRegion(routeCode);
  if (fromRoute && regions.some((region) => region.code === fromRoute.code)) {
    return fromRoute;
  }
  const fromStorage = findRegion(readLastRegion() ?? undefined);
  if (fromStorage && regions.some((region) => region.code === fromStorage.code)) {
    return fromStorage;
  }
  return regions[0];
}
