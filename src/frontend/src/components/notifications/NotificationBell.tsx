import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { getNotifications, type Mode } from '@/lib/api';
import { BellIcon } from '@/components/ui/icons';
import { cn } from '@/lib/cn';
import { NotificationsPanel } from '@/components/notifications/NotificationsPanel';

interface NotificationBellProps {
  activeRegionCode?: string;
}

/**
 * Top-bar notification control. The badge is `unread_total` from
 * `GET /notifications?unread_only=true`; it starts UNKNOWN and is only replaced
 * by a server value. Opening the panel does not start a poll: the panel
 * refreshes on open and via its explicit Refresh button.
 */
export function NotificationBell({ activeRegionCode }: NotificationBellProps) {
  const [searchParams] = useSearchParams();
  const mode: Mode = searchParams.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
  const [open, setOpen] = useState(false);
  const [unread, setUnread] = useState<number | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const buttonRef = useRef<HTMLButtonElement | null>(null);

  const closePanel = useCallback(() => {
    setOpen(false);
    buttonRef.current?.focus();
  }, []);

  useEffect(() => {
    let cancelled = false;
    const refreshBadge = () => {
      getNotifications({ unreadOnly: true, pageSize: 1, mode })
        .then((response) => {
          if (!cancelled) setUnread(response.unread_total);
        })
        .catch(() => {
          if (!cancelled) setUnread(null);
        });
    };

    refreshBadge();

    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        refreshBadge();
      }
    };
    document.addEventListener('visibilitychange', onVisibilityChange);

    return () => {
      cancelled = true;
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
  }, [mode]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (
        containerRef.current &&
        event.target instanceof Node &&
        !containerRef.current.contains(event.target)
      ) {
        closePanel();
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closePanel();
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open, closePanel]);

  const handleUnreadTotal = useCallback((total: number) => {
    setUnread(total);
  }, []);

  const badge = unread !== null && unread > 0 ? (unread > 99 ? '99+' : String(unread)) : null;
  const unreadLabel =
    unread === null ? 'unread count unknown' : `${unread} unread`;

  return (
    <div className="relative" ref={containerRef}>
      <button
        ref={buttonRef}
        type="button"
        className="inline-flex h-9 items-center gap-2 rounded-md px-2 text-slate-200 transition-colors hover:bg-white/10 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-300 focus-visible:ring-offset-2 focus-visible:ring-offset-ink"
        aria-label={`Notifications, ${unreadLabel}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? 'notifications-panel' : undefined}
        onClick={() => {
          if (open) closePanel();
          else setOpen(true);
        }}
      >
        <span className="relative inline-flex">
          <BellIcon />
          {badge ? (
            <span
              data-testid="notification-badge"
              aria-hidden="true"
              className={cn(
                'absolute -right-2 -top-2 grid min-w-[1.1rem] place-items-center rounded-full px-1',
                'bg-amber-400 font-mono text-[10px] font-bold leading-4 text-slate-950',
              )}
            >
              {badge}
            </span>
          ) : null}
        </span>
        <span className="hidden text-xs font-medium lg:inline">Notifications</span>
      </button>

      {open ? (
        <NotificationsPanel
          activeRegionCode={activeRegionCode}
          mode={mode}
          onClose={closePanel}
          onUnreadTotalChange={handleUnreadTotal}
        />
      ) : null}
    </div>
  );
}
