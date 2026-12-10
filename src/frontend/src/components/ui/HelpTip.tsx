import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { cn } from '@/lib/cn';

interface HelpTipProps {
  /**
   * Heading text this popover explains. The button's accessible name is
   * `About ${label}`, so two tips on one screen need distinct labels.
   */
  label: string;
  /** The explanation. Rendered as text only — never as HTML. */
  children: ReactNode;
  className?: string;
}

/**
 * Progressive disclosure for explanations (D-79).
 *
 * A small circular `?` button opens one short popover with the prose that used
 * to sit permanently under a heading. State is never put here: `UNKNOWN`,
 * `STALE`, `PARTIAL`, `FAILED`, counts, failure messages, coverage gaps,
 * permission reasons, scope/mode labels, attribution and live-region lines stay
 * on the surface. If a paragraph mixes explanation and state, split it — the
 * state sentence stays visible and only the explanation moves.
 *
 * This is a disclosure, not a tooltip: it opens on click, Enter or Space (a
 * native button fires click for both keys) and closes on Escape, on outside
 * pointer-down and when focus leaves the button + popover group. It is not a
 * modal and does not trap focus, so it carries no `role="tooltip"` claim and
 * keeps `aria-expanded` / `aria-controls` instead.
 *
 * The popover is rendered only while it is open (D-86). It used to stay mounted
 * and toggle `hidden`, which left explanation text in the DOM where text
 * queries could resolve to invisible nodes — the source of real E2E flakiness.
 * Nothing behind `?` is state (D-79), so unmounting it while closed loses no
 * information, and `aria-controls` is only set while the target exists.
 */
export function HelpTip({ label, children, className }: HelpTipProps) {
  const baseId = useId();
  const helpId = `${baseId}-help`;
  const [open, setOpen] = useState(false);
  const [alignRight, setAlignRight] = useState(false);
  const containerRef = useRef<HTMLSpanElement | null>(null);
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);

  // Clamp against the viewport: the popover opens under the button and flips to
  // right-alignment when the left-aligned box would run past the right edge.
  // The popover mounts in the same commit that sets `open`, so this layout
  // effect runs after its ref is attached and can measure it before paint.
  useLayoutEffect(() => {
    if (!open) return;
    const popover = popoverRef.current;
    if (!popover) return;
    const rect = popover.getBoundingClientRect();
    setAlignRight(rect.right > window.innerWidth - 8);
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;

    const onPointerDown = (event: PointerEvent) => {
      const container = containerRef.current;
      if (
        container &&
        event.target instanceof Node &&
        !container.contains(event.target)
      ) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      // Capture phase + stopPropagation: one Escape closes only this tip, never
      // an enclosing dialog as well. A second Escape reaches the dialog.
      event.stopPropagation();
      event.preventDefault();
      setOpen(false);
      buttonRef.current?.focus();
    };

    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, [open]);

  return (
    <span
      ref={containerRef}
      className={cn('relative inline-flex shrink-0 align-middle', className)}
    >
      <button
        ref={buttonRef}
        type="button"
        aria-label={`About ${label}`}
        aria-expanded={open}
        aria-controls={open ? helpId : undefined}
        onClick={() => setOpen((value) => !value)}
        onBlur={(event) => {
          // Focus moving anywhere outside the button + popover closes the tip.
          const next = event.relatedTarget;
          if (!(next instanceof Node) || !containerRef.current?.contains(next)) {
            setOpen(false);
          }
        }}
        className="grid h-[18px] w-[18px] shrink-0 place-items-center rounded-full border border-slate-400 bg-white font-semibold leading-none text-slate-600 transition-colors hover:border-slate-600 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1"
      >
        <span aria-hidden="true" className="text-[10px]">
          ?
        </span>
      </button>
      {open ? (
        <div
          ref={popoverRef}
          id={helpId}
          data-testid="help-tip"
          className={cn(
            'absolute top-full z-30 mt-1.5 w-max max-w-[min(26rem,calc(100vw-2rem))] rounded-md border border-slate-300 bg-white p-2.5 text-[11px] normal-case leading-relaxed tracking-normal text-slate-700 shadow-lg',
            alignRight ? 'right-0' : 'left-0',
          )}
        >
          {children}
        </div>
      ) : null}
    </span>
  );
}
