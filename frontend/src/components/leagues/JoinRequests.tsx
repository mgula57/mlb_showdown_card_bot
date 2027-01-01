import { useState } from 'react';
import { FaCheck, FaSpinner, FaXmark } from 'react-icons/fa6';
import { answerLeagueRequest, type LeagueJoinRequest, type LeagueState } from '../../api/leagues';
import { relativeTime } from '../../functions/formatters';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { UserAvatar } from '../shared/UserAvatar';
import { buttonClass } from '../shared/buttonStyles';
import { errorMessage } from './leagueUi';

type Props = {
    state: LeagueState;
    token: string;
    onStateChange: (state: LeagueState) => void;
};

/** People waiting on the commissioner. Declined ones stay listed, so a no can be taken back. */
export function JoinRequests({ state, token, onStateChange }: Props) {
    const { league, join_requests: requests, slots } = state;
    const hasSeat = slots.length < league.settings.team_count;
    // Whose request is being answered
    const [busy, setBusy] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);

    async function answer(request: LeagueJoinRequest, approve: boolean) {
        setBusy(request.user_id);
        setError(null);
        try {
            onStateChange(await answerLeagueRequest(token, league.league_id, request.user_id, approve));
        } catch (err) {
            setError(errorMessage(err));
        } finally {
            setBusy(null);
        }
    }

    return (
        <section className="flex flex-col gap-2">
            <Heading level="panel" as="h2">Requests to join</Heading>
            <div className="flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden">
                {requests.map(request => {
                    const isDeclined = request.status === 'declined';
                    const showsUsername = request.username && request.username !== request.display_name;
                    return (
                        <div key={request.user_id} className="flex items-center gap-3 px-3 py-2 bg-(--background-secondary)">
                            <UserAvatar name={request.display_name} avatarUrl={request.avatar_url} size={32} />
                            <div className="flex-1 min-w-0">
                                <div className="text-[13px] font-bold text-(--text-primary) truncate">{request.display_name}</div>
                                <div className="text-[11px] text-(--text-tertiary) truncate">
                                    {[showsUsername && request.username, isDeclined ? 'Declined' : `Asked ${relativeTime(request.requested_at)}`].filter(Boolean).join(' · ')}
                                </div>
                            </div>
                            {!isDeclined && (
                                <button type="button" onClick={() => answer(request, false)} disabled={busy !== null} className={buttonClass('secondary', 'sm')} title="Decline">
                                    <FaXmark /> <span className="hidden sm:inline">Decline</span>
                                </button>
                            )}
                            <button
                                type="button"
                                onClick={() => answer(request, true)}
                                disabled={busy !== null || !hasSeat}
                                className={buttonClass(isDeclined ? 'secondary' : 'primary', 'sm')}
                                title={hasSeat ? 'Approve' : 'No open seats'}
                            >
                                {busy === request.user_id ? <FaSpinner className="animate-spin" /> : <FaCheck />} Approve
                            </button>
                        </div>
                    );
                })}
            </div>
            {error && <InlineError size="md">{error}</InlineError>}
            {!hasSeat && <span className="text-[11px] text-(--text-tertiary)">The league is full. Remove a member to approve someone else.</span>}
        </section>
    );
}
