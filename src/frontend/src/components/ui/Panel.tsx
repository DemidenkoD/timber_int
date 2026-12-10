import type { ReactNode } from 'react';
import { HelpTip } from '@/components/ui/HelpTip';
import { cn } from '@/lib/cn';

interface PanelProps {
  title: string;
  /**
   * Short, always-visible state or label line (counts, `UNKNOWN`, `STALE`,
   * failure text). Do not put an explanation here — use `help` (D-79).
   */
  description?: string;
  /**
   * Explanation of how the panel works, rendered in a `?` popover beside the
   * card title (D-79). State lines stay in `description`; they are never hidden.
   */
  help?: ReactNode;
  children: ReactNode;
  className?: string;
  id?: string;
  actions?: ReactNode;
  tone?: 'default' | 'official';
}

export function Panel({
  title,
  description,
  help,
  children,
  className,
  id,
  actions,
  tone = 'default',
}: PanelProps) {
  const headingId = id ? `${id}-heading` : undefined;
  return (
    <section
      id={id}
      aria-labelledby={headingId}
      className={cn(
        'rounded-lg border bg-white shadow-panel',
        tone === 'official'
          ? 'border-amber-300 border-l-4 border-l-amber-500'
          : 'border-slate-200/90',
        className,
      )}
    >
      <div
        className={cn(
          'flex flex-wrap items-start justify-between gap-3 rounded-t-lg border-b px-4 py-3 sm:px-5',
          tone === 'official'
            ? 'border-amber-200/80 bg-amber-50/60'
            : 'border-slate-200/80 bg-slate-50/70',
        )}
      >
        <div>
          <div className="flex flex-wrap items-center gap-1.5">
            <h2
              id={headingId}
              className="text-sm font-semibold tracking-tight text-slate-900"
            >
              {title}
            </h2>
            {help ? <HelpTip label={title}>{help}</HelpTip> : null}
          </div>
          {description ? (
            <p className="mt-0.5 text-xs leading-relaxed text-slate-500">{description}</p>
          ) : null}
        </div>
        {actions ? <div className="flex items-center gap-2">{actions}</div> : null}
      </div>
      <div className="px-4 py-3.5 sm:px-5">{children}</div>
    </section>
  );
}
