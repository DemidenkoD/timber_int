import { useId, useRef, useState } from 'react';
import { Button } from '@/components/ui/Button';
import { ClipboardIcon } from '@/components/ui/icons';
import type { Mode } from '@/lib/api';
import { ChangeLogPanel } from '@/changes/ChangeLogPanel';
import { hasChangeLogRole, sectionLabel } from '@/changes/model';
import type { ChangeSection } from '@/changes/types';
import { useAuth } from '@/state/auth';

export interface SectionChangeLogProps {
  section: ChangeSection;
  mode: Mode;
}

/**
 * Section footer trigger for the global change log (specs/08 §4.11, D-94).
 *
 * ADMIN/MANAGER only in the UI; a SPECIALIST never sees the button. Hiding it
 * is convenience, not authorization — the panel fetches and renders the
 * server's 403 as a permission result. No new route or destination is added.
 */
export function SectionChangeLog({ section, mode }: SectionChangeLogProps) {
  const auth = useAuth();
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const headingId = useId();

  if (!hasChangeLogRole(auth.user?.roles)) return null;

  const close = () => {
    setOpen(false);
    triggerRef.current?.focus();
  };

  return (
    <footer
      aria-labelledby={headingId}
      data-testid={`section-change-log-${section}`}
      className="mt-6 rounded-lg border border-slate-200/90 bg-white px-4 py-3.5 shadow-panel sm:px-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2
            id={headingId}
            className="text-sm font-semibold tracking-tight text-slate-900"
          >
            {sectionLabel(section)} change log
          </h2>
          <p className="mt-0.5 max-w-prose text-[11px] leading-relaxed text-slate-500">
            Read-only audit stream for this section. ADMIN and MANAGER only and
            global scope; the server enforces the gate and returns 403 to other
            roles. Authentication and session events are excluded.
          </p>
        </div>
        <Button
          ref={triggerRef}
          size="sm"
          variant="secondary"
          leadingIcon={<ClipboardIcon />}
          aria-haspopup="dialog"
          aria-expanded={open}
          onClick={() => setOpen(true)}
        >
          Change log
        </Button>
      </div>
      {open ? (
        <ChangeLogPanel section={section} mode={mode} onClose={close} />
      ) : null}
    </footer>
  );
}
