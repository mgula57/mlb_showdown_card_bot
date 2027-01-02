import { useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import type { AppNotification } from '../../api/notifications';
import { usePageVisible } from '../../hooks/usePageVisible';
import { usePresenceList } from '../../hooks/usePresenceList';
import { NotificationItem } from './NotificationItem';

const SHOW_MS = 7000;
/** Matches `.slide-out` in index.css. */
const EXIT_MS = 300;
const MAX_BANNERS = 3;

type BannerActions = {
    onSelect: (notification: AppNotification) => void;
    /** Takes the banner away without clearing the notification. */
    onDismiss: (id: string) => void;
};

type NotificationBannersProps = BannerActions & {
    /** Newest first. */
    arrivals: AppNotification[];
};

/** Notifications that just arrived, as a stack of banners at the top right, over full-screen pages too. */
export function NotificationBanners({ arrivals, onSelect, onDismiss }: NotificationBannersProps) {
    const items = useMemo(() => arrivals.slice(0, MAX_BANNERS).map(notification => ({ key: notification.id, notification })), [arrivals]);
    const banners = usePresenceList(items, EXIT_MS);

    // Any past the limit stay in the bell, rather than turning up as the newer ones leave
    useEffect(() => {
        arrivals.slice(MAX_BANNERS).forEach(n => onDismiss(n.id));
    }, [arrivals, onDismiss]);

    return createPortal(
        <div
            role="status"
            aria-label="New notifications"
            className="fixed top-15 right-3 z-56 w-80 max-w-[calc(100vw-1.5rem)] flex flex-col gap-2 pointer-events-none"
        >
            {banners.map(({ key, notification, presence }) => (
                <NotificationBanner key={key} notification={notification} isLeaving={presence === 'leaving'} onSelect={onSelect} onDismiss={onDismiss} />
            ))}
        </div>,
        document.body,
    );
}

function NotificationBanner({ notification, isLeaving, onSelect, onDismiss }: BannerActions & { notification: AppNotification; isLeaving: boolean }) {
    const [isHovered, setIsHovered] = useState(false);
    const [isFocused, setIsFocused] = useState(false);
    const isPageVisible = usePageVisible();
    const isHeld = isHovered || isFocused || !isPageVisible;

    useEffect(() => {
        if (isHeld || isLeaving) return;
        const timer = setTimeout(() => onDismiss(notification.id), SHOW_MS);
        return () => clearTimeout(timer);
    }, [isHeld, isLeaving, notification.id, onDismiss]);

    return (
        <div
            inert={isLeaving}
            onPointerEnter={e => { if (e.pointerType === 'mouse') setIsHovered(true); }}
            onPointerLeave={() => setIsHovered(false)}
            onFocus={() => setIsFocused(true)}
            onBlur={() => setIsFocused(false)}
            className={`
                pointer-events-auto p-1 rounded-card border border-(--divider) border-l-3 border-l-(--showdown-blue)
                bg-(--background-secondary) text-(--text-primary) shadow-overlay
                ${isLeaving ? 'slide-out' : 'slide-in'}
            `}
        >
            <NotificationItem notification={notification} onSelect={onSelect} onClear={n => onDismiss(n.id)} clearLabel="Dismiss" />
        </div>
    );
}
