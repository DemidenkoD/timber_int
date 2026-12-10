import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from 'react';
import { Link } from 'react-router-dom';
import {
  ApiError,
  getNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  type Mode,
  type NotificationCategory,
  type NotificationList,
  type NotificationRecord,
} from '@/lib/api';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PartialState,
} from '@/components/states';
import { CloseIcon, RefreshIcon } from '@/components/ui/icons';
import { cn } from '@/lib/cn';
import {
  formatNotificationTime,
  notificationCategoryLabel,
  notificationEntityLabel,
  notificationHref,
  notificationLabel,
} from '@/components/notifications/labels';

const PAGE_SIZE = 10;

type PanelState =
  | { kind: 'loading' }
  | { kind: 'loaded'; data: NotificationList }
  | { kind: 'error'; message: string; requestId?: string; status?: number };

interface Notice {
  tone: 'neutral' | 'error';
  text: string;
}

interface NotificationsPanelProps {
  activeRegionCode?: string;
  mode?: Mode;
  onClose: () => void;
  /** Called after every successful server response with the authoritative count. */
  onUnreadTotalChange: (total: number) => void;
}

const CATEGORY_FILTERS: Array<{
  key: NotificationCategory | 'ALL';
  label: string;
}> = [
  { key: 'ALL', label: 'All' },
  { key: 'ALERTS', label: 'Alerts' },
  { key: 'CASES', label: 'Cases' },
  { key: 'APPROVALS', label: 'Approvals' },
  { key: 'DATA_HEALTH', label: 'Data health' },
  { key: 'DEADLINES', label: 'Deadlines' },
];

function failureOf(error: unknown): {
  message: string;
  requestId?: string;
  status?: number;
} {
  if (error instanceof ApiError) {
    return {
      message: error.message,
      requestId: error.requestId,
      status: error.status,
    };
  }
  return { message: 'Notifications could not be loaded.' };
}

/**
 * Notifications are global chrome (D-36): no region filter, no real-time
 * subscription. The list is fetched when the panel opens, after every
 * successful mutation, and on the explicit Refresh action.
 */
export function NotificationsPanel({
  activeRegionCode,
  mode = 'LIVE',
  onClose,
  onUnreadTotalChange,
}: NotificationsPanelProps) {
  const [page, setPage] = useState(1);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [categoryFilter, setCategoryFilter] = useState<
    NotificationCategory | 'ALL'
  >('ALL');
  const [reloadKey, setReloadKey] = useState(0);
  const [state, setState] = useState<PanelState>({ kind: 'loading' });
  const [pendingIds, setPendingIds] = useState<ReadonlySet<string>>(new Set());
  const [markingAll, setMarkingAll] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    headingRef.current?.focus();
  }, []);

  useEffect(() => {
    let cancelled = false;
    setState({ kind: 'loading' });
    getNotifications({ page, pageSize: PAGE_SIZE, unreadOnly, mode })
      .then((data) => {
        if (cancelled) return;
        setState({ kind: 'loaded', data });
        onUnreadTotalChange(data.unread_total);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setState({ kind: 'error', ...failureOf(error) });
      });
    return () => {
      cancelled = true;
    };
  }, [page, unreadOnly, mode, reloadKey, onUnreadTotalChange]);

  const loadUnreadTotal = useCallback(async (): Promise<number | null> => {
    try {
      const badge = await getNotifications({
        unreadOnly: true,
        pageSize: 1,
        mode,
      });
      onUnreadTotalChange(badge.unread_total);
      setState((prev) =>
        prev.kind === 'loaded'
          ? {
              kind: 'loaded',
              data: { ...prev.data, unread_total: badge.unread_total },
            }
          : prev,
      );
      return badge.unread_total;
    } catch {
      // The badge keeps its last server value; it is never guessed.
      return null;
    }
  }, [mode, onUnreadTotalChange]);

  const markRead = async (notification: NotificationRecord) => {
    if (notification.read_at) return;
    setPendingIds((prev) => new Set(prev).add(notification.id));
    setNotice(null);

    try {
      const updated = await markNotificationRead(notification.id, mode);
      setState((prev) => {
        if (prev.kind !== 'loaded') return prev;
        return {
          kind: 'loaded',
          data: {
            ...prev.data,
            items: prev.data.items.map((item) =>
              item.id === notification.id
                ? {
                    ...item,
                    read_at: updated.read_at,
                    unread: updated.unread,
                  }
                : item,
            ),
          },
        };
      });
      // `unread_total` is server-owned; refresh the badge/list count instead of
      // decrementing a client copy.
      await loadUnreadTotal();
      setNotice({ tone: 'neutral', text: 'Marked as read.' });
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        setState((prev) => {
          if (prev.kind !== 'loaded') return prev;
          return {
            kind: 'loaded',
            data: {
              ...prev.data,
              items: prev.data.items.filter(
                (item) => item.id !== notification.id,
              ),
              count: Math.max(0, prev.data.count - 1),
            },
          };
        });
        setNotice({
          tone: 'neutral',
          text: 'That notification is no longer available, so it was removed from the list.',
        });
        await loadUnreadTotal();
      } else {
        setNotice({
          tone: 'error',
          text:
            error instanceof ApiError
              ? error.message
              : 'The notification could not be marked as read.',
        });
      }
    } finally {
      setPendingIds((prev) => {
        const next = new Set(prev);
        next.delete(notification.id);
        return next;
      });
    }
  };

  const markAll = async () => {
    setMarkingAll(true);
    setNotice(null);
    try {
      const result = await markAllNotificationsRead(mode);
      const current = state.kind === 'loaded' ? state.data : null;
      if (current) {
        setState({
          kind: 'loaded',
          data: {
            ...current,
            unread_total: result.unread_total,
            items: current.items.map((item) => ({
              ...item,
              read_at: item.read_at ?? result.read_at,
              unread: false,
            })),
          },
        });
        onUnreadTotalChange(result.unread_total);
      }
      setNotice({
        tone: 'neutral',
        text:
          result.updated === 0
            ? 'No unread notifications remained.'
            : `Marked ${result.updated} notification(s) as read.`,
      });
    } catch (error) {
      setNotice({
        tone: 'error',
        text:
          error instanceof ApiError
            ? error.message
            : 'Notifications could not be marked as read.',
      });
    } finally {
      setMarkingAll(false);
    }
  };

  const trapFocus = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'Tab') return;
    const dialog = dialogRef.current;
    if (!dialog) return;
    const focusable = dialog.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    );
    if (focusable.length === 0) {
      event.preventDefault();
      return;
    }
    const first = focusable[0]!;
    const last = focusable[focusable.length - 1]!;
    const active = document.activeElement;
    if (event.shiftKey && (active === first || active === dialog)) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && active === last) {
      event.preventDefault();
      first.focus();
    }
  };

  const data = state.kind === 'loaded' ? state.data : null;
  const visibleItems = useMemo(() => {
    if (!data) return [];
    if (categoryFilter === 'ALL') return data.items;
    return data.items.filter((item) => item.category === categoryFilter);
  }, [data, categoryFilter]);
  const totalPages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;
  const unread = data?.unread_total ?? null;

  const headerBadge = useMemo(() => {
    if (unread === null) {
      return (
        <Badge tone="neutral" className="border-dashed">
          UNKNOWN
        </Badge>
      );
    }
    return (
      <Badge tone={unread > 0 ? 'warning' : 'success'}>
        {unread} unread
      </Badge>
    );
  }, [unread]);

  return (
    <div
      ref={dialogRef}
      id="notifications-panel"
      role="dialog"
      aria-modal="true"
      aria-label="Notifications"
      onKeyDown={trapFocus}
      className="animate-panel-in absolute right-0 z-50 mt-2 flex max-h-[70vh] w-[min(23rem,calc(100vw-1.5rem))] origin-top-right flex-col rounded-lg border border-slate-200 bg-white text-slate-900 shadow-xl"
    >
      <div className="flex items-start justify-between gap-2 border-b border-slate-100 px-4 py-3">
        <div>
          <div className="flex items-center gap-1.5">
            <h2
              ref={headingRef}
              tabIndex={-1}
              className="text-sm font-semibold focus:outline-none"
            >
              Notifications
            </h2>
            <HelpTip label="Notifications">
              Not a live stream — refreshed when opened or on demand.
            </HelpTip>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {headerBadge}
          <button
            type="button"
            onClick={onClose}
            aria-label="Close notifications"
            className="rounded p-1 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          >
            <CloseIcon />
          </button>
        </div>
      </div>

      <div className="space-y-2 border-b border-slate-100 px-4 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant="secondary"
            leadingIcon={<RefreshIcon />}
            onClick={() => setReloadKey((value) => value + 1)}
            isLoading={state.kind === 'loading'}
          >
            Refresh
          </Button>
          <button
            type="button"
            aria-pressed={unreadOnly}
            onClick={() => {
              setUnreadOnly((prev) => !prev);
              setPage(1);
            }}
            className={cn(
              'inline-flex min-h-8 items-center rounded-md border px-2.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600',
              unreadOnly
                ? 'border-brand-700 bg-brand-700 text-white'
                : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50',
            )}
          >
            Unread only
          </button>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={() => void markAll()}
            disabled={
              state.kind !== 'loaded' ||
              data === null ||
              data.unread_total === 0 ||
              markingAll
            }
            isLoading={markingAll}
          >
            Mark all read
          </Button>
        </div>

        <div
          role="group"
          aria-label="Filter notifications by category"
          className="flex flex-wrap gap-1"
        >
          {CATEGORY_FILTERS.map((cat) => {
            const active = categoryFilter === cat.key;
            return (
              <button
                key={cat.key}
                type="button"
                aria-pressed={active}
                onClick={() => setCategoryFilter(cat.key)}
                className={cn(
                  'rounded-full border px-2 py-0.5 text-[11px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600',
                  active
                    ? 'border-ink bg-ink text-white'
                    : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100',
                )}
              >
                {cat.label}
              </button>
            );
          })}
        </div>
      </div>

      {notice ? (
        <p
          role={notice.tone === 'error' ? 'alert' : 'status'}
          className={cn(
            'mx-4 mt-3 rounded-md border px-3 py-2 text-xs',
            notice.tone === 'error'
              ? 'border-red-200 bg-red-50 text-red-900'
              : 'border-slate-200 bg-slate-50 text-slate-700',
          )}
        >
          {notice.text}
        </p>
      ) : null}

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        {state.kind === 'loading' ? <LoadingState label="notifications" /> : null}
        {state.kind === 'error' ? (
          state.status === 404 ? (
            <PartialState
              title="Notifications endpoint is not available in this build"
              description="GET /notifications returned 404. The badge stays UNKNOWN; this is not an empty notification box."
              missing={['Notifications endpoint', 'Unread count']}
            />
          ) : (
            <ErrorState
              title="Notifications unavailable"
              message={state.message}
              requestId={state.requestId}
              onRetry={() => setReloadKey((value) => value + 1)}
            />
          )
        ) : null}
        {state.kind === 'loaded' && visibleItems.length === 0 ? (
          <EmptyState
            title="No notifications"
            description={
              data && data.items.length > 0
                ? 'No notifications on this page match the selected category filter.'
                : 'The API returned an empty page for this account and mode. This is a genuine empty response, not an all-clear for the region.'
            }
          />
        ) : null}
        {state.kind === 'loaded' && visibleItems.length > 0 ? (
          <ul className="space-y-2" aria-label="Notification list">
            {visibleItems.map((notification) => {
              const label = notificationLabel(notification.type);
              const pending = pendingIds.has(notification.id);
              return (
                <li
                  key={notification.id}
                  className={cn(
                    'rounded-md border px-3 py-2 transition-colors',
                    notification.unread
                      ? 'border-brand-200 border-l-2 border-l-brand-600 bg-brand-50/40'
                      : 'border-slate-200 bg-white',
                  )}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p
                        className={cn(
                          'text-sm',
                          notification.unread
                            ? 'font-semibold text-slate-950'
                            : 'font-medium text-slate-700',
                        )}
                      >
                        {label}
                      </p>
                      <p className="mt-0.5 text-[11px] text-slate-500">
                        {notificationCategoryLabel(notification.category)} ·{' '}
                        {notificationEntityLabel(notification.entity_type)}
                      </p>
                    </div>
                    <span
                      className={cn(
                        'mt-1 h-2 w-2 shrink-0 rounded-full',
                        notification.unread ? 'bg-brand-600' : 'bg-slate-300',
                      )}
                      aria-hidden="true"
                    />
                  </div>
                  <p className="mt-1 font-mono text-[10px] text-slate-500">
                    {formatNotificationTime(notification.created_at)}
                  </p>
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <Link
                      to={notificationHref(notification, activeRegionCode)}
                      onClick={onClose}
                      className="text-xs font-medium text-brand-700 underline underline-offset-4 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                    >
                      Open
                      <span className="sr-only"> {label}</span>
                    </Link>
                    {notification.read_at ? (
                      <span className="text-[11px] text-slate-500">Read</span>
                    ) : (
                      <button
                        type="button"
                        onClick={() => void markRead(notification)}
                        disabled={pending}
                        aria-busy={pending || undefined}
                        aria-label={`Mark read: ${label}`}
                        className="rounded text-[11px] font-medium text-slate-700 underline underline-offset-4 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 disabled:cursor-not-allowed disabled:text-slate-400"
                      >
                        {pending ? 'Marking…' : 'Mark read'}
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        ) : null}
      </div>

      {state.kind === 'loaded' ? (
        <div className="flex items-center justify-between gap-2 border-t border-slate-100 px-4 py-2">
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={page <= 1 || state.kind !== 'loaded'}
            onClick={() => setPage((value) => Math.max(1, value - 1))}
          >
            Newer
          </Button>
          <span className="text-[11px] text-slate-500">
            Page {state.data.page} of {totalPages} · {state.data.total} total
          </span>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={page >= totalPages}
            onClick={() => setPage((value) => value + 1)}
          >
            Older
          </Button>
        </div>
      ) : null}
    </div>
  );
}
