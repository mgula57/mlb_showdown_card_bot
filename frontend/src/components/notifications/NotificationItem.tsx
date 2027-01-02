import type { IconType } from 'react-icons';
import { FaBaseball, FaCheck, FaClock, FaFlagCheckered, FaTrophy, FaXmark } from 'react-icons/fa6';
import type { AppNotification, NotificationKind, NotificationSubjectType } from '../../api/notifications';
import { relativeTime } from '../../functions/formatters';
import { UserAvatar } from '../shared/UserAvatar';

/** One notification as a sentence: the actor's name (when a person did it), `lead`, the subject's name, `tail`. */
type Sentence = { actor: boolean; lead: string; tail?: string };

const SUBJECT_NOUN: Record<NotificationSubjectType, string> = {
    release: 'release', team: 'team', league: 'league', live_game: 'game', sim_lobby: 'sim lobby', league_invite: 'league',
};

function sentence(kind: NotificationKind, subjectType: NotificationSubjectType): Sentence {
    const noun = SUBJECT_NOUN[subjectType];
    switch (kind) {
        case 'comment_reply': return { actor: true, lead: `replied to your comment on the ${noun}` };
        case 'subject_comment': return { actor: true, lead: `commented on your ${noun}` };
        case 'release_remix': return { actor: true, lead: 'remixed your release' };
        case 'league_join': return { actor: true, lead: 'joined your league' };
        case 'league_full': return { actor: true, lead: 'took the last seat in' };
        case 'league_request': return { actor: true, lead: 'asked to join your league' };
        case 'league_request_approved': return { actor: true, lead: 'let you into' };
        case 'league_request_declined': return { actor: true, lead: 'declined your request to join' };
        case 'league_draft_start': return { actor: true, lead: 'started the draft in' };
        case 'league_draft_cancelled': return { actor: true, lead: 'cancelled the draft in' };
        case 'league_rules_changed': return { actor: true, lead: 'changed the rules in' };
        case 'league_season_start': return { actor: true, lead: 'started the season in' };
        case 'league_lineups_due': return { actor: true, lead: 'set a roster deadline in' };
        case 'league_all_ready': return { actor: false, lead: 'Every team is ready in' };
        case 'league_games_played': return { actor: true, lead: 'simmed games in' };
        case 'league_on_the_clock': return { actor: false, lead: "You're on the clock in" };
        case 'league_removed': return { actor: true, lead: 'removed you from' };
        case 'league_team_assigned': return { actor: true, lead: 'gave you a team to manage in' };
        case 'league_invite': return { actor: true, lead: 'invited you to take over a team in' };
        case 'league_co_commissioner': return { actor: true, lead: 'made you a co-commissioner of' };
        case 'league_head_commissioner': return { actor: true, lead: 'made you head commissioner of' };
        case 'league_cpu_takeover': return { actor: true, lead: 'had the CPU take over your drafting in' };
        case 'league_regular_season_end': return { actor: false, lead: 'The regular season is over in' };
        case 'league_season_complete': return { actor: false, lead: 'The season is over in' };
        case 'league_chat_message': return { actor: true, lead: 'posted in the chat of' };
        case 'live_game_accepted': return { actor: true, lead: 'accepted your invite to' };
        case 'live_game_final': return { actor: false, lead: 'Final:' };
        case 'lobby_join': return { actor: true, lead: 'joined your sim lobby' };
        case 'lobby_start': return { actor: true, lead: 'started the sim lobby' };
        case 'lobby_finished': return { actor: false, lead: 'The sim lobby', tail: ' finished' };
    }
}

/** The mark beside a notification nobody in particular sent (a sim finished something, your pick is up). */
const KIND_ICON: Partial<Record<NotificationKind, IconType>> = {
    league_on_the_clock: FaClock,
    league_all_ready: FaCheck,
    league_regular_season_end: FaFlagCheckered,
    league_season_complete: FaTrophy,
    live_game_final: FaBaseball,
    lobby_finished: FaFlagCheckered,
};

type NotificationItemProps = {
    notification: AppNotification;
    onSelect: (notification: AppNotification) => void;
    /** Clears it without opening it. Only offered while it's unread. */
    onClear: (notification: AppNotification) => void;
    /** What the X says it does. */
    clearLabel?: string;
};

/** One notification, as a row in the panel or a banner: who, what and where, the comment's opening words, and when. */
export function NotificationItem({ notification, onSelect, onClear, clearLabel = 'Clear' }: NotificationItemProps) {
    const isUnread = !notification.read_at;
    const { actor, lead, tail } = sentence(notification.kind, notification.subject_type);
    const Icon = KIND_ICON[notification.kind] ?? FaTrophy;
    const subjectName = notification.subject_name ?? `your ${SUBJECT_NOUN[notification.subject_type]}`;
    return (
        <div className="flex items-start rounded-control transition-colors hover:bg-(--background-tertiary)">
            <button
                type="button"
                onClick={() => onSelect(notification)}
                className="flex-1 min-w-0 flex gap-2.5 p-2 text-left rounded-control cursor-pointer"
            >
                {actor ? (
                    <UserAvatar
                        name={notification.actor_username}
                        avatarUrl={notification.actor_avatar_url}
                        primaryColor={notification.actor_primary_color}
                        size={28}
                    />
                ) : (
                    <span aria-hidden className="w-7 h-7 shrink-0 flex items-center justify-center rounded-plate bg-(--background-tertiary) text-(--text-secondary)">
                        <Icon className="w-3.5 h-3.5" />
                    </span>
                )}
                <div className="flex-1 min-w-0">
                    <p className={`text-[13px] leading-snug ${isUnread ? 'text-(--text-primary)' : 'text-(--text-secondary)'}`}>
                        {actor && <span className="font-semibold">{notification.actor_username ?? 'Someone'} </span>}
                        {`${lead} `}
                        <span className="font-semibold">{subjectName}</span>
                        {tail}
                    </p>
                    {notification.comment_excerpt && (
                        <p className="mt-0.5 text-[13px] leading-snug text-(--text-tertiary) line-clamp-2 wrap-break-word">
                            “{notification.comment_excerpt}”
                        </p>
                    )}
                    <p className="mt-1 text-xs text-(--text-tertiary)">{relativeTime(notification.created_at)}</p>
                </div>
            </button>
            {isUnread && (
                <button
                    type="button"
                    onClick={() => onClear(notification)}
                    aria-label={`${clearLabel} notification`}
                    title={clearLabel}
                    className="m-1 w-7 h-7 shrink-0 flex items-center justify-center rounded-control cursor-pointer text-(--text-tertiary) transition-colors hover:text-(--text-primary)"
                >
                    <FaXmark className="w-3.5 h-3.5" />
                </button>
            )}
        </div>
    );
}
