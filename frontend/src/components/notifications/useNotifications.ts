import { useCallback, useEffect, useRef, useState } from 'react';
import {
    NOTIFICATIONS_EVENT, fetchNotifications, fetchUnreadNotificationCount, markNotificationsRead,
    type AppNotification, type NotificationStatus,
} from '../../api/notifications';
import { useRealtimeRefresh } from '../../hooks/useRealtimeRefresh';

/** How often the unread count refreshes while the tab is showing: often without Realtime, rarely as a backstop with it. */
const POLL_INTERVAL_MS = 60_000;
const REALTIME_POLL_INTERVAL_MS = 5 * 60_000;

/**
 * The signed-in user's notifications: the unread count, refreshed on each Realtime ping (when the server
 * has a channel for this user), polled while the tab is visible and on coming back to it, and the list
 * for one `status` (open or cleared), loaded each time `isOpen` turns on or the status changes (and on a
 * ping while it's open). Clearing (marking read) is optimistic.
 *
 * `arrivals` are the ones that came in since the page loaded and haven't had their banner yet, newest
 * first. Those already waiting on load, or that arrive while the list is open, only show in the list.
 */
export function useNotifications(token: string | undefined, isOpen: boolean) {
    const [unreadCount, setUnreadCount] = useState(0);
    const [status, setStatus] = useState<NotificationStatus>('open');
    const [notifications, setNotifications] = useState<AppNotification[]>([]);
    const [nextCursor, setNextCursor] = useState<string | null>(null);
    const [loading, setLoading] = useState(false);
    const [loadingMore, setLoadingMore] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [realtimeTopic, setRealtimeTopic] = useState<string | null>(null);
    const [arrivals, setArrivals] = useState<AppNotification[]>([]);
    // When the newest notification already accounted for arrived ('' for none), or null before the first count
    const seenUpToRef = useRef<string | null>(null);
    // Ignores answers for a token that's no longer current (signed out, or another account)
    const tokenRef = useRef(token);
    useEffect(() => { tokenRef.current = token; }, [token]);

    const isOpenRef = useRef(isOpen);
    useEffect(() => {
        isOpenRef.current = isOpen;
        if (isOpen) setArrivals([]);
    }, [isOpen]);

    const refreshCount = useCallback(async () => {
        if (!token || document.visibilityState !== 'visible') return;
        try {
            const { unread_count, latest_unread_at, realtime_topic } = await fetchUnreadNotificationCount(token);
            if (tokenRef.current !== token) return;
            setUnreadCount(unread_count);
            setRealtimeTopic(realtime_topic);

            const seenUpTo = seenUpToRef.current;
            const latest = latest_unread_at ?? '';
            if (seenUpTo !== null && latest <= seenUpTo) return;
            seenUpToRef.current = latest;
            if (seenUpTo === null || isOpenRef.current) return;
            const page = await fetchNotifications(token, 'open');
            if (tokenRef.current !== token || isOpenRef.current) return;
            const arrived = page.notifications.filter(n => n.created_at > seenUpTo);
            setArrivals(current => [...arrived, ...current.filter(c => !arrived.some(n => n.id === c.id))]);
        } catch {
            // The bell keeps its last count; the next poll tries again
        }
    }, [token]);

    // Keeps the poll's effect from restarting (and refetching) when Realtime connects or drops
    const isConnectedRef = useRef(false);

    useEffect(() => {
        if (!token) {
            setUnreadCount(0);
            setNotifications([]);
            setNextCursor(null);
            setRealtimeTopic(null);
            setArrivals([]);
            seenUpToRef.current = null;
            return;
        }
        refreshCount();
        let lastPoll = Date.now();
        // Ticks every minute, but waits out the longer interval while Realtime is connected
        const interval = window.setInterval(() => {
            const wait = isConnectedRef.current ? REALTIME_POLL_INTERVAL_MS : POLL_INTERVAL_MS;
            if (Date.now() - lastPoll < wait) return;
            lastPoll = Date.now();
            refreshCount();
        }, POLL_INTERVAL_MS);
        document.addEventListener('visibilitychange', refreshCount);
        return () => {
            window.clearInterval(interval);
            document.removeEventListener('visibilitychange', refreshCount);
        };
    }, [token, refreshCount]);

    // Each load of the list replaces the last; an answer to an earlier one (another status) is ignored
    const loadIdRef = useRef(0);

    const load = useCallback(async () => {
        if (!token) return;
        const loadId = ++loadIdRef.current;
        setLoading(true);
        setLoadingMore(false);
        setError(null);
        try {
            const page = await fetchNotifications(token, status);
            if (tokenRef.current !== token || loadIdRef.current !== loadId) return;
            setNotifications(page.notifications);
            setNextCursor(page.next_cursor);
            setUnreadCount(page.unread_count);
            // What the list shows needs no banner once it closes
            if (page.latest_unread_at && page.latest_unread_at > (seenUpToRef.current ?? '')) seenUpToRef.current = page.latest_unread_at;
        } catch (e) {
            if (loadIdRef.current === loadId) setError(e instanceof Error ? e.message : "Couldn't load notifications.");
        } finally {
            if (loadIdRef.current === loadId) setLoading(false);
        }
    }, [token, status]);

    /** Shows the other list, emptied first so its skeleton shows while it loads. */
    const changeStatus = useCallback((next: NotificationStatus) => {
        if (next === status) return;
        loadIdRef.current++;
        setStatus(next);
        setNotifications([]);
        setNextCursor(null);
        setError(null);
        setLoading(true);
    }, [status]);

    useEffect(() => {
        if (isOpen) load();
    }, [isOpen, load]);

    const isConnected = useRealtimeRefresh(token ? realtimeTopic : null, NOTIFICATIONS_EVENT, () => {
        if (isOpenRef.current) load();
        else refreshCount();
    });
    useEffect(() => { isConnectedRef.current = isConnected; }, [isConnected]);

    const loadMore = useCallback(async () => {
        if (!token || !nextCursor) return;
        const loadId = loadIdRef.current;
        setLoadingMore(true);
        setError(null);
        try {
            const page = await fetchNotifications(token, status, nextCursor);
            if (tokenRef.current !== token || loadIdRef.current !== loadId) return;
            setNotifications(current => [...current, ...page.notifications]);
            setNextCursor(page.next_cursor);
            setUnreadCount(page.unread_count);
        } catch (e) {
            if (loadIdRef.current === loadId) setError(e instanceof Error ? e.message : "Couldn't load notifications.");
        } finally {
            if (loadIdRef.current === loadId) setLoadingMore(false);
        }
    }, [token, status, nextCursor]);

    // Clearing every loaded row one at a time brings in the next page
    useEffect(() => {
        if (isOpen && notifications.length === 0 && nextCursor && !loading && !loadingMore && !error) loadMore();
    }, [isOpen, notifications.length, nextCursor, loading, loadingMore, error, loadMore]);

    /** Clears the given notifications, or every open one (loaded or not) without `ids`. */
    const clear = useCallback(async (ids?: string[]) => {
        if (!token) return;
        const isTarget = (n: AppNotification) => !n.read_at && (!ids || ids.includes(n.id));
        // One chosen from its banner may not be in the list, which only loads when the panel opens
        const known = [...notifications, ...arrivals.filter(a => !notifications.some(n => n.id === a.id))];
        const newlyRead = known.filter(isTarget).length;
        if (ids && newlyRead === 0) return;
        setNotifications(current => current.filter(n => !isTarget(n)));
        setArrivals(current => current.filter(n => !isTarget(n)));
        if (!ids) setNextCursor(null);
        setUnreadCount(count => ids ? Math.max(0, count - newlyRead) : 0);
        try {
            const { unread_count } = await markNotificationsRead(token, ids);
            if (tokenRef.current === token) setUnreadCount(unread_count);
        } catch {
            // Brings back what wasn't cleared. With the panel closed, the next poll corrects the count
            if (isOpenRef.current) load();
        }
    }, [token, notifications, arrivals, load]);

    /** Takes an arrival's banner away, leaving the notification open in the list. */
    const dismissArrival = useCallback((id: string) => setArrivals(current => current.filter(n => n.id !== id)), []);

    return {
        status, changeStatus, unreadCount, notifications, hasMore: !!nextCursor, loading, loadingMore, error,
        retry: load, loadMore, clear, arrivals, dismissArrival,
    };
}
