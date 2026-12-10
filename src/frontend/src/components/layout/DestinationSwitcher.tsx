import { Fragment, useRef, type KeyboardEvent } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { CheckIcon } from '@/components/ui/icons';
import { globalHref, modeFromSearch } from '@/components/layout/globalNav';
import type { RegionDefinition } from '@/lib/regions';
import { cn } from '@/lib/cn';

interface DestinationSwitcherProps {
  regions: RegionDefinition[];
  /**
   * Active region code, or `undefined` when the Global destination is selected.
   */
  activeCode: string | undefined;
  /** True while the Global reporting panel is the rendered destination. */
  globalActive: boolean;
}

/** The region landing surface. Legacy `/map` links redirect onto it (D-74). */
const REGION_LANDING = '/workspace';
const GLOBAL_PANEL_ID = 'global-workspace';
const REGION_PANEL_ID = 'region-workspace';

/**
 * Current sub-path of a region, normalised for the destination switcher:
 * `/map` is the pre-D-74 name of the workspace and `/cases/:id` collapses to
 * the list, so switching regions keeps the operator on the same surface.
 */
function regionSubPath(pathname: string): string {
  const match = /^\/r\/[^/]+(\/.*)?$/.exec(pathname);
  let suffix = match?.[1] && match[1].length > 1 ? match[1] : REGION_LANDING;
  if (suffix === '/map' || suffix.startsWith('/map/')) suffix = REGION_LANDING;
  if (/^\/cases\/[^/]+/.test(suffix)) suffix = '/cases';
  return suffix;
}

function regionPath(pathname: string, code: string, search: string): string {
  const suffix = regionSubPath(pathname);
  const sourceParams = new URLSearchParams(search);
  const nextParams = new URLSearchParams();
  const mode = sourceParams.get('mode');
  if (mode === 'REPLAY') nextParams.set('mode', 'REPLAY');
  const at = sourceParams.get('at');
  // The acquisition-window anchor only exists on the workspace map.
  if (at && suffix === REGION_LANDING) nextParams.set('at', at);
  const query = nextParams.toString();
  return `/r/${code}${suffix}${query ? `?${query}` : ''}`;
}

interface Destination {
  id: string;
  label: string;
  code?: string;
  href: string;
  selected: boolean;
}

/**
 * One persistent destination switcher (specs/08 §2-§3, D-73).
 *
 * Global is the first tab, followed by every permitted region. `Global` opens
 * the read-only `/global/overview` reporting panel (keeping `?mode=REPLAY`);
 * a region tab opens that region's current sub-path, defaulting to the
 * workspace landing. Only permitted regions are rendered.
 *
 * Implements the WAI-ARIA tabs pattern with automatic activation: arrows move
 * selection, Home/End jump to first/last, the selected entry carries a check
 * icon and underline as well as colour, and `aria-controls` names the panel
 * that currently exists (`global-workspace` or `region-workspace`).
 */
export function DestinationSwitcher({
  regions,
  activeCode,
  globalActive,
}: DestinationSwitcherProps) {
  const navigate = useNavigate();
  const location = useLocation();
  const refs = useRef<Array<HTMLButtonElement | null>>([]);

  if (regions.length === 0) return null;

  const destinations: Destination[] = [
    {
      id: 'global',
      label: 'Global',
      href: globalHref('overview', modeFromSearch(location.search)),
      selected: globalActive,
    },
    ...regions.map((region) => ({
      id: region.code,
      label: region.tabLabel,
      code: region.code,
      href: regionPath(location.pathname, region.code, location.search),
      selected: !globalActive && region.code === activeCode,
    })),
  ];

  const selectedIndex = destinations.findIndex((destination) => destination.selected);
  const focusIndex = selectedIndex >= 0 ? selectedIndex : 0;

  const select = (destination: Destination) => {
    navigate(destination.href);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    let nextIndex: number | undefined;
    switch (event.key) {
      case 'ArrowRight':
        nextIndex = (index + 1) % destinations.length;
        break;
      case 'ArrowLeft':
        nextIndex = (index - 1 + destinations.length) % destinations.length;
        break;
      case 'Home':
        nextIndex = 0;
        break;
      case 'End':
        nextIndex = destinations.length - 1;
        break;
      default:
        return;
    }
    event.preventDefault();
    const next = destinations[nextIndex];
    if (!next) return;
    refs.current[nextIndex]?.focus();
    select(next);
  };

  return (
    <nav aria-label="Destination switcher" className="border-b border-slate-200/90 bg-white">
      <div className="mx-auto max-w-[1600px] px-3 sm:px-6">
        <div
          role="tablist"
          aria-label="Destinations"
          aria-orientation="horizontal"
          className="flex scroll-px-3 items-stretch gap-1 overflow-x-auto"
        >
          {destinations.map((destination, index) => {
            // Region tabs share the one region panel id while it exists, so a
            // non-selected region tab still names a real panel; on the global
            // destination that panel is absent and the reference is dropped.
            const controlsId =
              destination.id === 'global'
                ? globalActive
                  ? GLOBAL_PANEL_ID
                  : undefined
                : globalActive
                  ? undefined
                  : REGION_PANEL_ID;
            const region = destination.code
              ? regions.find((item) => item.code === destination.code)
              : undefined;
            return (
              <Fragment key={destination.id}>
                {index === 1 ? (
                  <span
                    aria-hidden="true"
                    className="mx-1 w-px shrink-0 self-stretch bg-slate-200"
                  />
                ) : null}
                <button
                  ref={(node) => {
                    refs.current[index] = node;
                  }}
                  type="button"
                  role="tab"
                  id={`destination-tab-${destination.id}`}
                  aria-selected={destination.selected}
                  aria-controls={controlsId}
                  tabIndex={index === focusIndex ? 0 : -1}
                  onClick={() => select(destination)}
                  onKeyDown={(event) => onKeyDown(event, index)}
                  title={
                    region
                      ? `${region.name} — ${region.scopeNote}`
                      : 'Global — reporting across your permitted regions, plus the global stockpile plan'
                  }
                  className={cn(
                    'group relative flex shrink-0 items-center gap-2 border-b-2 px-3 py-2.5 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1',
                    destination.selected
                      ? 'border-brand-600 bg-brand-50/40 font-semibold text-slate-950'
                      : 'border-transparent font-medium text-slate-600 hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900',
                  )}
                >
                  {destination.selected ? (
                    <CheckIcon className="text-brand-700" />
                  ) : (
                    <span
                      aria-hidden="true"
                      className="h-3.5 w-3.5 rounded-full border border-slate-300"
                    />
                  )}
                  <span className="whitespace-nowrap">{destination.label}</span>
                  <span
                    className={cn(
                      'hidden font-mono text-[10px] uppercase tracking-wider sm:inline',
                      destination.selected ? 'text-slate-600' : 'text-slate-500',
                    )}
                  >
                    {destination.code ?? 'global'}
                  </span>
                </button>
              </Fragment>
            );
          })}
        </div>
      </div>
    </nav>
  );
}
