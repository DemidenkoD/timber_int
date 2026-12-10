import { Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom';
import { RequireAuth } from '@/components/auth/RequireAuth';
import { AppShell } from '@/components/layout/AppShell';
import { LandingRedirect } from '@/components/layout/LandingRedirect';
import { RegionLayout } from '@/components/layout/RegionLayout';
import { RegionRedirect } from '@/components/layout/RegionRedirect';
import { AlertsPage } from '@/pages/AlertsPage';
import { CaseDetailPage } from '@/pages/CaseDetailPage';
import { CasesPage } from '@/pages/CasesPage';
import { CataloguePage } from '@/pages/CataloguePage';
import { ContractorsPage } from '@/pages/ContractorsPage';
import { LoginPage } from '@/pages/LoginPage';
import { MapPage } from '@/pages/MapPage';
import { NotFoundPage } from '@/pages/NotFoundPage';
import {
  GlobalCasesPage,
  GlobalContractorsPage,
} from '@/pages/global/GlobalPlaceholders';
import { GlobalStockpilePage } from '@/pages/stockpile/GlobalStockpilePage';
import { RegionStockpilePage } from '@/pages/stockpile/RegionStockpilePage';
import { GlobalOverviewPage } from '@/pages/global/overview/GlobalOverviewPage';
import { GlobalRegionsPage } from '@/pages/global/regions/GlobalRegionsPage';
import { GlobalUsersPage } from '@/pages/global/users/GlobalUsersPage';
import { AdminLayout } from '@/pages/admin/AdminLayout';
import {
  AdminAuditPage,
  AdminIntegrationsPage,
  AdminOverviewPage,
  AdminRegionsPage,
  AdminThresholdsPage,
  AdminUsersPage,
} from '@/pages/admin/AdminPages';

/**
 * `/r/:code/map` is the pre-D-74 name of the workspace. Redirect it in place so
 * existing deep links keep the data mode and the acquisition-window anchor.
 */
function LegacyMapRedirect() {
  const { regionCode } = useParams();
  const location = useLocation();
  return (
    <Navigate
      to={`/r/${regionCode ?? ''}/workspace${location.search}`}
      replace
    />
  );
}

/** `/r/:code/demands` was the old region Orders screen (D-89). */
function LegacyRegionStockpileRedirect() {
  const { regionCode } = useParams();
  const location = useLocation();
  return (
    <Navigate
      to={`/r/${regionCode ?? ''}/stockpile${location.search}`}
      replace
    />
  );
}

/** `/global/orders` was the old global Orders report (D-89). */
function LegacyGlobalStockpileRedirect() {
  const location = useLocation();
  return <Navigate to={`/global/stockpile${location.search}`} replace />;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />

      <Route element={<RequireAuth />}>
        <Route element={<AppShell />}>
          <Route index element={<LandingRedirect />} />

          <Route path="r/:regionCode" element={<RegionLayout />}>
            <Route index element={<Navigate to="workspace" replace />} />
            <Route path="workspace" element={<MapPage />} />
            <Route path="map" element={<LegacyMapRedirect />} />
            <Route path="alerts" element={<AlertsPage />} />
            <Route path="cases" element={<CasesPage />} />
            <Route path="cases/:caseId" element={<CaseDetailPage />} />
            <Route path="contractors" element={<ContractorsPage />} />
            <Route path="catalogue" element={<CataloguePage />} />
            <Route path="stockpile" element={<RegionStockpilePage />} />
            <Route path="demands" element={<LegacyRegionStockpileRedirect />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>

          <Route path="alerts" element={<RegionRedirect />} />
          <Route path="map" element={<RegionRedirect />} />
          <Route path="cases" element={<RegionRedirect />} />
          <Route path="cases/:caseId" element={<RegionRedirect />} />
          <Route path="contractors" element={<RegionRedirect />} />
          <Route path="catalogue" element={<RegionRedirect />} />
          <Route path="demands" element={<RegionRedirect />} />

          <Route path="global">
            <Route index element={<Navigate to="overview" replace />} />
            <Route path="overview" element={<GlobalOverviewPage />} />
            <Route path="regions" element={<GlobalRegionsPage />} />
            <Route path="cases" element={<GlobalCasesPage />} />
            <Route path="stockpile" element={<GlobalStockpilePage />} />
            <Route path="orders" element={<LegacyGlobalStockpileRedirect />} />
            <Route path="contractors" element={<GlobalContractorsPage />} />
            <Route path="users" element={<GlobalUsersPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>

          <Route path="admin" element={<AdminLayout />}>
            <Route index element={<AdminOverviewPage />} />
            <Route path="regions" element={<AdminRegionsPage />} />
            <Route path="thresholds" element={<AdminThresholdsPage />} />
            <Route path="integrations" element={<AdminIntegrationsPage />} />
            <Route path="users" element={<AdminUsersPage />} />
            <Route path="audit" element={<AdminAuditPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>

          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Route>
    </Routes>
  );
}
