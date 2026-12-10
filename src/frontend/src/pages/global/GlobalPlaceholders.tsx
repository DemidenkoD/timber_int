/**
 * Remaining global report exports.
 *
 * `GlobalRegionsPage` is no longer a placeholder: `/global/regions` renders the
 * real per-region activity report from `pages/global/regions/` (T1-48).
 * `GlobalStockpilePage` is routed directly from `pages/stockpile/`; the old
 * Orders placeholder and its table/dialog models were removed with D-89.
 * Every export here is still routed by `App.tsx`; nothing absent from the
 * router is kept as a stand-in, because an unavailable report rendered as an
 * empty one would look like an all-clear.
 */

export { GlobalCasesPage } from '@/pages/global/cases/GlobalCasesPage';
export { GlobalContractorsPage } from '@/pages/global/contractors/GlobalContractorsPage';
