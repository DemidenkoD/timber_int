import { Outlet, useLocation, useParams, useSearchParams } from 'react-router-dom';
import { DestinationSwitcher } from '@/components/layout/DestinationSwitcher';
import { Footer } from '@/components/layout/Footer';
import { FreshnessStrip } from '@/components/layout/FreshnessStrip';
import { GlobalSectionNav } from '@/components/layout/GlobalSectionNav';
import { SideNav } from '@/components/layout/SideNav';
import { TopBar } from '@/components/layout/TopBar';
import { IntegrationHealthStripContext } from '@/components/ui/integrationHealth';
import { globalSectionFromPath, isGlobalPath } from '@/components/layout/globalNav';
import type { Mode } from '@/lib/api';
import { resolveActiveRegion } from '@/lib/currentRegion';
import { RegionFeedsProvider } from '@/shell/RegionFeedsContext';
import { useAuth } from '@/state/auth';

export function AppShell() {
  const auth = useAuth();
  const { regionCode } = useParams();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const mode: Mode = searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
  const activeRegion = resolveActiveRegion(auth.regions, regionCode);
  const isAdminRoute =
    location.pathname === '/admin' || location.pathname.startsWith('/admin/');
  const isGlobalRoute = isGlobalPath(location.pathname);
  const globalSection = globalSectionFromPath(location.pathname);
  // D-82: the strip is the single health label wherever it is on screen.
  const stripRegion =
    activeRegion && !isAdminRoute && !isGlobalRoute ? activeRegion : null;

  const regionWorkspace = (
    <div
      key={activeRegion?.code ?? 'no-region'}
      id="region-workspace"
      role={activeRegion ? 'tabpanel' : undefined}
      aria-labelledby={
        activeRegion ? `destination-tab-${activeRegion.code}` : undefined
      }
      tabIndex={-1}
      className="focus:outline-none"
    >
      <Outlet />
    </div>
  );

  return (
    <div className="flex min-h-screen flex-col bg-canvas">
      <a
        href="#main-content"
        className="sr-only z-50 rounded-br-md bg-brand-700 px-4 py-2 text-sm font-semibold text-white focus:not-sr-only focus:absolute focus:left-0 focus:top-0"
      >
        Skip to main content
      </a>
      <TopBar />
      <DestinationSwitcher
        regions={auth.regions}
        activeCode={isGlobalRoute ? undefined : activeRegion?.code}
        globalActive={isGlobalRoute}
      />
      <div className="mx-auto flex w-full max-w-[1600px] flex-1 flex-col lg:flex-row">
        {isGlobalRoute ? null : <SideNav activeRegion={activeRegion} />}
        <main
          id="main-content"
          tabIndex={-1}
          className="min-w-0 flex-1 px-3 py-4 focus:outline-none sm:px-6 sm:py-5"
        >
          <IntegrationHealthStripContext.Provider value={stripRegion !== null}>
            {stripRegion ? (
              <RegionFeedsProvider regionCode={stripRegion.code} mode={mode}>
                <FreshnessStrip region={stripRegion} />
                {regionWorkspace}
              </RegionFeedsProvider>
            ) : isGlobalRoute ? (
              <div
                key="global-workspace"
                id="global-workspace"
                role="tabpanel"
                aria-labelledby={
                  auth.regions.length > 0 ? 'destination-tab-global' : undefined
                }
                aria-label={
                  auth.regions.length > 0 ? undefined : 'Global reporting'
                }
                tabIndex={-1}
                className="focus:outline-none"
              >
                <GlobalSectionNav active={globalSection} />
                <Outlet />
              </div>
            ) : (
              regionWorkspace
            )}
          </IntegrationHealthStripContext.Provider>
        </main>
      </div>
      <Footer />
    </div>
  );
}
