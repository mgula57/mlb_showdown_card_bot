import { useCallback, useEffect, useRef, useState } from 'react';
import { deleteComment, fetchComments, postComment, type Comment, type CommentPage, type CommentSubject } from '../api/comments';
import { LEAGUE_CHAT_CHANGED_EVENT, leagueChatTopic, markLeagueChatRead } from '../api/leagues';
import { usePageVisible } from './usePageVisible';
import { usePolling } from './usePolling';
import { useRealtimeRefresh } from './useRealtimeRefresh';

// REALTIME PINGS DRIVE UPDATES; THE POLL IS ONLY A BACKSTOP, FAST WHILE THE CHANNEL IS DOWN
const BACKSTOP_POLL_MS = 20000;
const DISCONNECTED_POLL_MS = 3000;

type Messages = {
    /** Oldest first. */
    list: Comment[];
    /** For the page before the oldest one here, or null at the start of the chat. */
    earlierCursor: string | null;
};

const sentAt = (message: Comment) => Date.parse(message.created_at);

/** What's loaded, brought up to date with the newest page: new messages added, deleted ones gone. Earlier pages
 *  stay, unless so much was sent since that they no longer join up. */
function withLatest(current: Messages | null, page: CommentPage): Messages {
    const latest = [...page.comments].reverse();
    const fresh = { list: latest, earlierCursor: page.next_cursor };
    if (!current || !page.next_cursor || latest.length === 0) return fresh;
    const latestIds = new Set(latest.map(message => message.id));
    if (!current.list.some(message => latestIds.has(message.id))) return fresh;
    const earlier = current.list.filter(message => sentAt(message) < sentAt(latest[0]));
    return earlier.length > 0 ? { list: [...earlier, ...latest], earlierCursor: current.earlierCursor } : fresh;
}

/**
 * A league's chat, kept current while `isActive` (it's on screen) and this browser tab is in view, which also
 * counts as reading it: the server is told each time a newer message shows, and so is `onRead`.
 */
export function useLeagueChat(leagueId: string, token: string, isActive: boolean, onRead: () => void) {
    const isLive = usePageVisible() && isActive;
    const [messages, setMessages] = useState<Messages | null>(null);
    const [isLoadingEarlier, setIsLoadingEarlier] = useState(false);
    const [earlierError, setEarlierError] = useState<string | null>(null);

    const refreshRef = useRef<() => void>(() => {});
    const isConnected = useRealtimeRefresh(isLive ? leagueChatTopic(leagueId) : null, LEAGUE_CHAT_CHANGED_EVENT, () => refreshRef.current());
    const subject: CommentSubject = { type: 'league', id: leagueId };
    const { data: page, error, refresh } = usePolling<CommentPage | null>(
        () => (isLive ? fetchComments(subject, token) : Promise.resolve(null)),
        !isLive ? null : isConnected ? BACKSTOP_POLL_MS : DISCONNECTED_POLL_MS,
        [leagueId, isLive],
    );
    useEffect(() => { refreshRef.current = refresh; }, [refresh]);

    useEffect(() => {
        if (page) setMessages(current => withLatest(current, page));
    }, [page]);

    const newestId = messages?.list.at(-1)?.id;
    const readIdRef = useRef<string | undefined>(undefined);
    const onReadRef = useRef(onRead);
    useEffect(() => { onReadRef.current = onRead; }, [onRead]);
    useEffect(() => {
        if (!isLive || !newestId || readIdRef.current === newestId) return;
        readIdRef.current = newestId;
        markLeagueChatRead(token, leagueId, newestId)
            .then(() => onReadRef.current())
            // Tried again with the next message, or the next time the chat is opened
            .catch(() => { readIdRef.current = undefined; });
    }, [isLive, newestId, leagueId, token]);

    const loadEarlier = useCallback(async () => {
        const cursor = messages?.earlierCursor;
        if (!cursor || isLoadingEarlier) return;
        setIsLoadingEarlier(true);
        setEarlierError(null);
        try {
            const earlier = await fetchComments({ type: 'league', id: leagueId }, token, cursor);
            // Dropped if the list started over in the meantime
            setMessages(current => (current?.earlierCursor === cursor
                ? { list: [...[...earlier.comments].reverse(), ...current.list], earlierCursor: earlier.next_cursor }
                : current));
        } catch (err) {
            setEarlierError(err instanceof Error ? err.message : "Couldn't load earlier messages.");
        } finally {
            setIsLoadingEarlier(false);
        }
    }, [messages?.earlierCursor, isLoadingEarlier, leagueId, token]);

    /** Throws on failure, so the composer can keep the text and show why. */
    async function send(body: string) {
        const sent = await postComment(subject, body, token);
        setMessages(current => (!current || current.list.some(message => message.id === sent.id)
            ? current
            : { ...current, list: [...current.list, sent] }));
        // Replaces any load that started before it was sent, which would take it off again
        refresh();
    }

    async function remove(message: Comment) {
        await deleteComment(message.id, token);
        setMessages(current => current && { ...current, list: current.list.filter(({ id }) => id !== message.id) });
        refresh();
    }

    return {
        /** Oldest first. Null until they load. */
        messages: messages?.list ?? null,
        error, refresh,
        hasEarlier: !!messages?.earlierCursor,
        isLoadingEarlier, earlierError, loadEarlier, send, remove,
    };
}
