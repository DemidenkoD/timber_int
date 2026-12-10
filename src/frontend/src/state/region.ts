import { createContext, useContext } from 'react';
import type { RegionDefinition } from '@/lib/regions';

export interface ActiveRegionValue {
  region: RegionDefinition;
  regions: RegionDefinition[];
}

export const ActiveRegionContext = createContext<ActiveRegionValue | undefined>(undefined);

export function useActiveRegion(): ActiveRegionValue {
  const context = useContext(ActiveRegionContext);
  if (!context) {
    throw new Error('useActiveRegion must be used within a region route');
  }
  return context;
}
