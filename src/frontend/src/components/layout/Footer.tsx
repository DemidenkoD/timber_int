const linkClass =
  'underline underline-offset-2 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-2';

export function Footer() {
  return (
    <footer className="border-t border-slate-200/90 bg-white">
      <div className="mx-auto grid max-w-[1600px] gap-4 px-3 py-5 text-[11px] leading-relaxed text-slate-500 sm:px-6 lg:grid-cols-[1.4fr_1fr] lg:gap-8">
        <div className="space-y-1.5">
          <p>
            <span className="font-semibold text-slate-700">Attribution.</span>{' '}
            Weather data by{' '}
            <a
              href="https://open-meteo.com/"
              target="_blank"
              rel="noreferrer noopener"
              className={linkClass}
            >
              Open-Meteo.com
            </a>{' '}
            (CC BY 4.0). Map data ©{' '}
            <a
              href="https://openfreemap.org/"
              target="_blank"
              rel="noreferrer noopener"
              className={linkClass}
            >
              OpenFreeMap
            </a>{' '}
            · ©{' '}
            <a
              href="https://www.openstreetmap.org/copyright"
              target="_blank"
              rel="noreferrer noopener"
              className={linkClass}
            >
              OpenStreetMap contributors
            </a>
            . Map overlay, when enabled: “Weather data © OpenWeather”.
          </p>
          <p>
            Official warnings: INMET, SMN, NDMA SACHET, CMA via the WMO SWIC
            mirror, MET Malaysia and GDACS where accessible. Coverage gaps are
            shown as <span className="font-semibold text-slate-700">UNKNOWN</span>,
            never as an all-clear. Species references: POWO/WCVP and Species+ with
            access dates shown on records.
          </p>
        </div>
        <p className="text-slate-500 lg:border-l lg:border-slate-200/80 lg:pl-6">
          Fictional demonstration platform. Contractors, people, demands,
          documents and communications are synthetic. Region geometry is an
          operational approximation. Phase 1 is deterministic and makes no AI
          provider calls.
        </p>
      </div>
    </footer>
  );
}
