import { useState } from 'react';
import { FaPlus, FaSpinner, FaUserMinus } from 'react-icons/fa6';
import { setCommissioner, type CommissionerRole, type LeagueState } from '../../api/leagues';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { UserAvatar } from '../shared/UserAvatar';
import { buttonClass } from '../shared/buttonStyles';
import { COMMISSIONER_ROLE_LABEL, commissionerRole, errorMessage, managersOf } from './leagueUi';
import { ManagerPicker } from './ManagerPicker';

const SECONDARY_SM = buttonClass('secondary', 'sm');

type Props = {
    state: LeagueState;
    token: string;
    userId?: string;
    onStateChange: (state: LeagueState) => void;
};

/** Who runs the league. The head commissioner names co-commissioners and can hand one the league; a co-commissioner can step down. */
export function LeagueCommissioners({ state, token, userId, onStateChange }: Props) {
    const { league, slots, is_head_commissioner: isHead } = state;
    const [isAdding, setIsAdding] = useState(false);
    // The co-commissioner about to be handed the league
    const [handingTo, setHandingTo] = useState<string | null>(null);
    const [busy, setBusy] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);

    const managers = managersOf(slots);
    const others = new Map([...managers].filter(([id]) => !commissionerRole(league, id)).map(([id, slot]) => [id, slot.display_name]));

    async function setRole(memberId: string, role: CommissionerRole | null) {
        setBusy(memberId);
        setError(null);
        try {
            onStateChange(await setCommissioner(token, league.league_id, memberId, role));
            setIsAdding(false);
            setHandingTo(null);
        } catch (err) {
            setError(errorMessage(err));
        } finally {
            setBusy(null);
        }
    }

    return (
        <section className="flex flex-col gap-2 min-w-0">
            <Heading level="panel" as="h2">Commissioners</Heading>
            <p className="text-[12px] text-(--text-secondary)">Co-commissioners can do everything here except choose who the commissioners are.</p>
            <div className="flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden">
                {[league.commissioner_user_id, ...league.co_commissioner_user_ids].map(memberId => {
                    const manager = managers.get(memberId);
                    const role = commissionerRole(league, memberId);
                    if (!manager || !role) return null;
                    const isMe = memberId === userId;
                    return (
                        <div key={memberId} className="flex flex-col gap-2 px-3 py-2 bg-(--background-secondary)">
                            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                                <UserAvatar name={manager.display_name} avatarUrl={manager.avatar_url} size={32} />
                                <div className="flex-1 min-w-0">
                                    <div className="text-[13px] font-bold text-(--text-primary) truncate">{manager.display_name}</div>
                                    <div className="text-[11px] text-(--text-tertiary)">{COMMISSIONER_ROLE_LABEL[role]}{isMe && ' · You'}</div>
                                </div>
                                {role === 'co' && isHead && (
                                    <button type="button" onClick={() => setHandingTo(memberId)} disabled={busy !== null} className={SECONDARY_SM}>Make head</button>
                                )}
                                {role === 'co' && (isHead || isMe) && (
                                    <button type="button" onClick={() => setRole(memberId, null)} disabled={busy !== null} className={SECONDARY_SM} title={isMe ? undefined : 'Make them an ordinary member'}>
                                        {busy === memberId && handingTo !== memberId ? <FaSpinner className="animate-spin" /> : <FaUserMinus />} {isMe ? 'Step down' : 'Remove'}
                                    </button>
                                )}
                            </div>
                            {handingTo === memberId && isHead && (
                                <div className="flex flex-wrap items-center gap-2">
                                    <p className="basis-full text-[12px] text-(--text-secondary)">
                                        Hand the league to {manager.display_name}? You'll be a co-commissioner, and only they can undo it.
                                    </p>
                                    <button type="button" onClick={() => setRole(memberId, 'head')} disabled={busy !== null} className={buttonClass('primary', 'sm')}>
                                        {busy === memberId && <FaSpinner className="animate-spin" />} Hand over league
                                    </button>
                                    <button type="button" onClick={() => setHandingTo(null)} disabled={busy !== null} className={SECONDARY_SM}>Cancel</button>
                                </div>
                            )}
                        </div>
                    );
                })}
            </div>
            {isHead && (isAdding ? (
                <ManagerPicker
                    people={others}
                    confirmLabel="Add"
                    note="They can run drafts, sims, rules, joining and everyone's teams alongside you."
                    isBusy={busy !== null}
                    onConfirm={memberId => setRole(memberId, 'co')}
                    onCancel={() => setIsAdding(false)}
                />
            ) : others.size > 0 ? (
                <button type="button" onClick={() => setIsAdding(true)} disabled={busy !== null} className={`${SECONDARY_SM} self-start`}>
                    <FaPlus className="text-[10px]" /> Add co-commissioner
                </button>
            ) : managers.size === 1 && (
                <p className="text-[12px] text-(--text-tertiary)">Once someone else joins, you can make them a co-commissioner.</p>
            ))}
            {error && <InlineError size="md">{error}</InlineError>}
        </section>
    );
}
