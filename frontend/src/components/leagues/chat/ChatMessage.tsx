import type { Comment } from '../../../api/comments';
import { formatShortDate, relativeTime } from '../../../functions/formatters';
import { InlineDeleteConfirm } from '../../shared/comments/InlineDeleteConfirm';
import { COMMENT_ACTION_CLASS, useInlineDelete } from '../../shared/comments/useInlineDelete';
import { InlineError } from '../../shared/InlineError';
import { Plate } from '../../shared/Plate';
import { UserAvatar } from '../../shared/UserAvatar';

/** Who sent a message, as the league knows them. */
export type ChatSender = {
    name: string;
    /** The team or teams they manage. Null before they have one, or once they've left. */
    teams: string | null;
    /** "Commissioner", for whoever runs the league. */
    role: string | null;
    isMe: boolean;
};

type Props = {
    message: Comment;
    sender: ChatSender;
    /** Follows straight on from the same person's last message, so it doesn't say who again. */
    isContinued: boolean;
    /** Missing when the viewer can't delete it. */
    onDelete?: (message: Comment) => Promise<void>;
};

const AVATAR_SIZE = 28;

/** One message in a league's chat. Delete shows on hover or focus, and always on a touch screen. */
export function ChatMessage({ message, sender, isContinued, onDelete }: Props) {
    const deletion = useInlineDelete(async () => onDelete?.(message));
    return (
        <li className={`group flex gap-2.5 ${isContinued ? 'mt-1' : 'mt-4 first:mt-0'}`}>
            {isContinued
                ? <span aria-hidden style={{ width: AVATAR_SIZE }} className="shrink-0" />
                : <UserAvatar name={sender.name} avatarUrl={message.avatar_url} primaryColor={message.primary_color} size={AVATAR_SIZE} className="mt-0.5" />}
            <div className="flex-1 min-w-0">
                {!isContinued && (
                    <div className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[12px]">
                        <span className={`font-semibold ${sender.isMe ? 'text-(--showdown-blue)' : 'text-(--text-primary)'}`}>{sender.name}</span>
                        {sender.role && <Plate variant="outline" size="sm">{sender.role}</Plate>}
                        {sender.teams && <span className="text-(--text-secondary) truncate">{sender.teams}</span>}
                        <span aria-hidden className="text-(--text-tertiary)">·</span>
                        <time dateTime={message.created_at} title={formatShortDate(message.created_at)} className="text-(--text-tertiary)">
                            {relativeTime(message.created_at)}
                        </time>
                    </div>
                )}
                <div className="flex items-start gap-2">
                    <p className="flex-1 min-w-0 text-[13px] text-(--text-primary) whitespace-pre-wrap wrap-break-word leading-snug">{message.body}</p>
                    {onDelete && !deletion.isConfirming && (
                        <button
                            type="button"
                            onClick={deletion.ask}
                            className={`${COMMENT_ACTION_CLASS} shrink-0 pointer-fine:opacity-0 group-hover:opacity-100 focus-visible:opacity-100`}
                        >
                            Delete
                        </button>
                    )}
                </div>
                {deletion.isConfirming && (
                    <div className="flex items-center gap-3 min-h-6"><InlineDeleteConfirm state={deletion} question="Delete this message?" /></div>
                )}
                {deletion.error && <InlineError size="sm">{deletion.error}</InlineError>}
            </div>
        </li>
    );
}
