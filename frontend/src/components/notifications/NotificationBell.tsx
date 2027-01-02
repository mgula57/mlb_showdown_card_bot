import { useState } from 'react';
import { createPortal } from 'react-dom';
import { useNavigate } from 'react-router-dom';
import { FaRegBell, FaSpinner } from 'react-icons/fa6';
import { notificationPath, type AppNotification, type NotificationStatus } from '../../api/notifications';
import { useAuth } from '../auth/AuthContext';
import { buttonClass } from '../shared/buttonStyles';
import { CornerCount } from '../shared/CornerCount';
import { EmptyState } from '../shared/EmptyState';
import { InlineError } from '../shared/InlineError';
import { RetryableError } from '../shared/RetryableError';
import { RightPanel } from '../shared/RightPanel';
import { Tabs, type TabItem } from '../shared/Tabs';
import { CommentSkeleton } from '../shared/comments/CommentItem';
import { requestOpenComments } from '../shared/comments/openRequest';
import { NotificationBanners } from './NotificationBanners';
import { NotificationItem } from './NotificationItem';
import { useNotifications } from './useNotifications';

const STATUS_TABS: TabItem<NotificationStatus>[] = [
    { id: 'open', label: 'Open' },
    { id: 'cleared', label: 'Cleared' },
];

/** The header bell for signed-in users: the unread count on the button, and the notifications in a
 *  `RightPanel`, tabbed between open (unread) and cleared (read). New ones arriving also get a banner. Choosing one clears it and opens what it's about (with its comments, for a comment). */
export function NotificationBell() {
    const { session } = useAuth();
    const token = session?.access_token;
    const [isOpen, setIsOpen] = useState(false);
    const navigate = useNavigate();
    const inbox = useNotifications(token, isOpen);

    if (!token) return null;

    const handleSelect = (notification: AppNotification) => {
        inbox.clear([notification.id]);
        const { subject_type: type } = notification;
        if (notification.comment_id && (type === 'release' || type === 'team')) {
            requestOpenComments({ type, id: notification.subject_id });
        }
        setIsOpen(false);
        navigate(notificationPath(notification));
    };

    // Always opens on what's new, whichever tab was showing last
    const handleToggle = () => {
        if (!isOpen) inbox.changeStatus('open');
        setIsOpen(!isOpen);
    };

    const renderList = () => {
        const isEmpty = inbox.notifications.length === 0;
        if (isEmpty && !inbox.error && (inbox.loading || inbox.hasMore)) {
            return (
                <div className="flex flex-col gap-5 p-2">
                    {Array.from({ length: 4 }, (_, i) => <CommentSkeleton key={i} />)}
                </div>
            );
        }
        if (inbox.error && isEmpty) {
            return <RetryableError onRetry={inbox.retry}>{inbox.error}</RetryableError>;
        }
        if (isEmpty && inbox.status === 'cleared') {
            return <EmptyState size="panel" title="Nothing cleared yet.">Notifications you open or clear move here.</EmptyState>;
        }
        if (isEmpty) {
            return <EmptyState size="panel" title="All caught up.">Replies, remixes, league picks and finished games show up here.</EmptyState>;
        }
        return (
            <div className="flex flex-col gap-3">
                <ul className="flex flex-col gap-1 -mx-2">
                    {inbox.notifications.map(notification => (
                        <li key={notification.id}>
                            <NotificationItem notification={notification} onSelect={handleSelect} onClear={n => inbox.clear([n.id])} />
                        </li>
                    ))}
                </ul>
                {inbox.error && <InlineError size="sm">{inbox.error}</InlineError>}
                {inbox.hasMore && (
                    <button type="button" onClick={inbox.loadMore} disabled={inbox.loadingMore} className={buttonClass('secondary', 'sm', 'self-center')}>
                        {inbox.loadingMore && <FaSpinner className="animate-spin text-[11px]" />}
                        Show more
                    </button>
                )}
            </div>
        );
    };

    const label = inbox.unreadCount > 0 ? `Notifications, ${inbox.unreadCount} unread` : 'Notifications';
    return (
        <>
            <button
                type="button"
                onClick={handleToggle}
                aria-label={label}
                aria-expanded={isOpen}
                title="Notifications"
                className="relative inline-flex items-center justify-center w-8 h-8 rounded-control cursor-pointer text-(--text-secondary) transition-colors hover:text-(--text-primary) hover:bg-(--background-secondary)"
            >
                <FaRegBell className="w-4 h-4" />
                <CornerCount count={inbox.unreadCount} flushTop />
            </button>
            {/* Out of the header, whose sticky stacking context would trap the panel under other overlays */}
            {createPortal(
                <RightPanel isOpen={isOpen} onClose={() => setIsOpen(false)} title="Notifications">
                    <div className="mb-3 flex items-center justify-between gap-3 border-b border-(--divider)">
                        <Tabs tabs={STATUS_TABS} value={inbox.status} onChange={inbox.changeStatus} size="sm" hideBorder />
                        {inbox.status === 'open' && inbox.notifications.length > 0 && (
                            <button type="button" onClick={() => inbox.clear()} className={buttonClass('ghost', 'sm')}>
                                Clear all
                            </button>
                        )}
                    </div>
                    {renderList()}
                </RightPanel>,
                document.body,
            )}
            <NotificationBanners arrivals={inbox.arrivals} onSelect={handleSelect} onDismiss={inbox.dismissArrival} />
        </>
    );
}
