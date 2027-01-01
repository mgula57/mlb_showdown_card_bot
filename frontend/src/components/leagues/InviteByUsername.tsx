import { useEffect, useState } from 'react';
import { FaCheck, FaPaperPlane, FaSpinner } from 'react-icons/fa6';
import { findUserToInvite, inviteUserToSlot, type InvitableUser } from '../../api/leagues';
import { usePolling } from '../../hooks/usePolling';
import FormInput from '../customs/FormInput';
import { InlineError } from '../shared/InlineError';
import { UserAvatar } from '../shared/UserAvatar';
import { buttonClass } from '../shared/buttonStyles';
import { errorMessage } from './leagueUi';

/** The shortest a username can be. */
const MIN_LENGTH = 3;
const LOOKUP_DELAY_MS = 350;

type Props = { leagueId: string; slotId: string; token: string };

/** Invites someone by their exact username: who it belongs to shows as it's typed, and inviting them sends a
 *  notification that opens the team's invite. */
export function InviteByUsername({ leagueId, slotId, token }: Props) {
    const [value, setValue] = useState('');
    // What's being looked up, once typing pauses
    const [username, setUsername] = useState('');
    const [invited, setInvited] = useState<string[]>([]);
    const [isSending, setIsSending] = useState(false);
    const [sendError, setSendError] = useState<string | null>(null);

    const typed = value.trim();
    useEffect(() => {
        const timer = window.setTimeout(() => setUsername(typed.length >= MIN_LENGTH ? typed : ''), LOOKUP_DELAY_MS);
        return () => window.clearTimeout(timer);
    }, [typed]);

    const { data: found, error } = usePolling<{ username: string; user: InvitableUser | null } | null>(
        async () => (username ? { username, user: (await findUserToInvite(token, leagueId, slotId, username)).user } : null),
        null, [leagueId, slotId, username],
    );
    const result = found && found.username === typed ? found : null;
    const user = result?.user;
    const isInvited = !!user && invited.includes(user.username);

    async function invite({ username: name }: InvitableUser) {
        setIsSending(true);
        setSendError(null);
        try {
            await inviteUserToSlot(token, leagueId, slotId, name);
            setInvited(names => [...names, name]);
        } catch (err) {
            setSendError(errorMessage(err));
        } finally {
            setIsSending(false);
        }
    }

    return (
        <div className="w-full flex flex-col gap-2">
            <FormInput label="Invite by username" value={value} onChange={next => { setValue(next ?? ''); setSendError(null); }} placeholder="Their exact username" />
            {/* Keeps its height, so the modal doesn't jump while typing */}
            <div aria-live="polite" className="min-h-8 flex items-center gap-2 text-[12px] text-(--text-secondary)">
                {user ? (
                    <>
                        <UserAvatar name={user.username} avatarUrl={user.avatar_url} primaryColor={user.primary_color} size={28} />
                        <div className="flex-1 min-w-0">
                            <div className="text-[13px] font-bold text-(--text-primary) truncate">{user.username}</div>
                            {(user.problem || user.is_in_league) && <div className="text-[11px] text-(--text-tertiary)">{user.problem ?? 'Already in this league'}</div>}
                        </div>
                        {!user.problem && (
                            <button type="button" onClick={() => invite(user)} disabled={isSending || isInvited} className={buttonClass('primary', 'sm')}>
                                {isSending ? <FaSpinner className="animate-spin" /> : isInvited ? <FaCheck /> : <FaPaperPlane className="text-[11px]" />} {isInvited ? 'Invited' : 'Invite'}
                            </button>
                        )}
                    </>
                ) : result ? `Nobody goes by "${typed}".`
                    : typed.length >= MIN_LENGTH && !(error && username === typed) ? <><FaSpinner className="animate-spin" /> Looking them up</>
                    : !typed && "They'll get a notification that opens the invite."}
            </div>
            {(sendError ?? (username === typed && error)) && <InlineError size="md">{sendError ?? error}</InlineError>}
        </div>
    );
}
