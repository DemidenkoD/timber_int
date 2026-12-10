import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { UnknownState } from '@/components/states';

export function NotFoundPage() {
  return (
    <div className="mx-auto max-w-2xl py-8">
      <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-panel">
        <Badge tone="warning">404</Badge>
        <h1 className="mt-3 text-2xl font-semibold tracking-tight text-slate-950">
          Page not found
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          This route does not exist. Navigation remains available; no data has
          been assumed or fabricated.
        </p>
        <div className="mt-4">
          <UnknownState
            title="No screen for this address"
            description="Check the link or return to the region workspace."
          />
        </div>
        <Link
          to="/"
          className="mt-4 inline-flex h-9 items-center rounded-md border border-slate-300 bg-white px-3 text-sm font-medium text-slate-800 shadow-sm hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-2"
        >
          Return to workspace
        </Link>
      </div>
    </div>
  );
}
