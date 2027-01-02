import { useMemo, useRef } from 'react';
import { FaSpinner } from 'react-icons/fa6';
import type { Comment } from '../../../api/comments';
import type { LeagueState } from '../../../api/leagues';
import { useLeagueChat } from '../../../hooks/useLeagueChat';
import { useMediaQuery } from '../../../hooks/useMediaQuery';
import { buttonClass } from '../../shared/buttonStyles';
import { CommentComposer } from '../../shared/comments/CommentComposer';
import { CommentSkeleton } from '../../shared/comments/CommentItem';
import { EmptyState } from '../../shared/EmptyState';
import { InlineError } from '../../shared/InlineError';
import { RetryableError } from '../../shared/RetryableError';
import { COMMISSIONER_ROLE_LABEL, commissionerRole, managersOf } from '../leagueUi';
import { ChatMessage, type ChatSender } from './ChatMessage';

/** How soon after their last message someone's next one runs on from it. */
const CONTINUES_WITHIN_MS = 5 * 60 * 1000;

const isContinuation = (message: Comment, previous: Comment | undefined): boolean =>
    !!previous && previous.user_id === message.user_id && Date.parse(message.created_at) - Date.parse(previous.created_at) < CONTINUES_WITHIN_MS;

type Props = {
    state: LeagueState;
    token: string;
    userId?: string;
    /** It's on screen. While it isn't, nothing loads and nothing counts as read. */
    isActive: boolean;
    /** The newest message has been seen. */
    onRead: () => void;
};

/** A league's chat, for its members: messages oldest to newest, with the composer under them. Fills the height
 *  of whatever it's in (the Chat tab, or the draft room) and scrolls inside it. */
export function LeagueChat({ state, token, userId, isActive, onRead }: Props) {
    const { league, slots, teams, is_commissioner: isCommissioner } = state;
    const chat = useLeagueChat(league.league_id, token, isActive, onRead);
    const scrollRef = useRef<HTMLDivElement>(null);
    // On a touch keyboard, Enter is the only way to start a new line
    const hasKeyboard = useMediaQuery('(pointer: fine)');

    const senderOf = useMemo(() => {
        const managers = managersOf(slots);
        return (message: Comment): ChatSender => {
            const role = commissionerRole(league, message.user_id);
            return {
                name: managers.get(message.user_id ?? '')?.display_name ?? message.username ?? 'Former manager',
                teams: teams.filter(team => team.user_id && team.user_id === message.user_id).map(team => team.name).join(', ') || null,
                role: role && COMMISSIONER_ROLE_LABEL[role],
                isMe: !!userId && message.user_id === userId,
            };
        };
    }, [league, slots, teams, userId]);

    async function send(body: string) {
        await chat.send(body);
        scrollRef.current?.scrollTo({ top: 0 });
    }

    const { messages } = chat;
    return (
        <div className="h-full flex flex-col min-h-0">
            {/* Reversed, so it starts at the newest message and stays there as more arrive or the space changes */}
            <div ref={scrollRef} className="flex-1 min-h-0 overflow-y-auto overscroll-contain flex flex-col-reverse">
                {messages === null ? (
                    <div className="p-4">
                        {chat.error ? (
                            <RetryableError onRetry={chat.refresh}>{chat.error}</RetryableError>
                        ) : (
                            <div className="flex flex-col gap-4" aria-label="Loading messages">
                                {Array.from({ length: 4 }, (_, i) => <CommentSkeleton key={i} />)}
                            </div>
                        )}
                    </div>
                ) : messages.length === 0 ? (
                    <EmptyState size="panel" title="Talk some trash." className="my-auto">No messages yet. Only this league's managers can read the chat.</EmptyState>
                ) : (
                    <div className="flex flex-col p-4">
                        {chat.hasEarlier && (
                            <button type="button" onClick={chat.loadEarlier} disabled={chat.isLoadingEarlier} className={buttonClass('secondary', 'sm', 'self-center mb-4')}>
                                {chat.isLoadingEarlier && <FaSpinner className="animate-spin text-[11px]" />}
                                Show earlier messages
                            </button>
                        )}
                        {chat.earlierError && <div className="mb-4"><InlineError size="sm">{chat.earlierError}</InlineError></div>}
                        <ol role="log" aria-label="Messages" className="flex flex-col">
                            {messages.map((message, index) => {
                                const sender = senderOf(message);
                                return (
                                    <ChatMessage
                                        key={message.id}
                                        message={message}
                                        sender={sender}
                                        isContinued={isContinuation(message, messages[index - 1])}
                                        onDelete={sender.isMe || isCommissioner ? chat.remove : undefined}
                                    />
                                );
                            })}
                        </ol>
                    </div>
                )}
            </div>
            <div className="shrink-0 border-t border-(--divider) p-3">
                {messages !== null && chat.error && <div className="mb-2"><InlineError size="sm">{chat.error}</InlineError></div>}
                <CommentComposer onSubmit={send} placeholder="Message the league…" submitLabel="Send" busyLabel="Sending…" rows={2} submitsOnEnter={hasKeyboard} />
            </div>
        </div>
    );
}
