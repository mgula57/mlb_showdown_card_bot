import { useState } from 'react';
import { FaCheck, FaCopy, FaLink, FaPlay, FaRobot, FaSpinner, FaUserMinus, FaXmark } from 'react-icons/fa6';
import {
    answerLeagueRequest, removeLeagueMember, setMemberCpuControl, startDraft, startWithEnteredTeams, updateLeague,
    type LeagueAccess, type LeagueJoinRequest, type LeagueMember, type LeagueState,
} from '../../api/leagues';
import { errorMessage, isDraftLeague, leagueTeamIdentity } from './leagueUi';
import { CpuFillField } from './CpuFillField';
import { LeagueAccessFields } from './LeagueAccessFields';
import { LeagueRules } from './LeagueRules';
import { LeagueTeamEntry } from './LeagueTeamEntry';
import { SeatAvatar } from './SeatAvatar';
import { relativeTime } from '../../functions/formatters';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { SoftNotice } from '../shared/SoftNotice';
import { TeamChip } from '../shared/TeamChip';
import { UserAvatar } from '../shared/UserAvatar';
import { buttonClass } from '../shared/buttonStyles';

const SECONDARY_SM = buttonClass('secondary', 'sm');

type Props = {
    state: LeagueState;
    token: string;
    userId?: string;
    onStateChange: (state: LeagueState) => void;
    /** The draft (or, without one, the season) started - the caller refetches and moves to it. */
    onStarted: () => void;
    /** The caller left the league. */
    onLeft: () => void;
};

/** Who's in the league, how to invite more, and (commissioner) who can join, answering requests,
 *  CPU teams and starting the draft. Without a draft, managers enter their teams here before each
 *  season instead, and the commissioner starts it. Visitors to a public league just see who's in and the rules. */
export function LeagueMembersTab({ state, token, userId, onStateChange, onStarted, onLeft }: Props) {
    const { league, members, join_requests: joinRequests, is_commissioner: isCommissioner } = state;
    const [busy, setBusy] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [copied, setCopied] = useState<'code' | 'link' | null>(null);
    const [savingAccess, setSavingAccess] = useState<Partial<LeagueAccess> | null>(null);

    const isOpen = league.status === 'open';
    const openSeats = league.settings.team_count - members.length;
    const cpuFill = !!league.settings.cpu_fill;
    const hasEnoughTeams = members.length >= 2 || (isOpen && cpuFill && openSeats > 0);
    // Without a draft, every season starts from the teams entered here
    const isDraft = isDraftLeague(league.settings);
    const isEnteringTeams = !isDraft && (!state.season || state.season.status === 'complete');
    const entryByMember = new Map(state.entries.map(entry => [entry.member_id, entry]));
    const me = members.find(member => member.member_id === state.my_member_id) ?? null;
    const waitingOn = isEnteringTeams
        ? members.filter(member => member.user_id && !member.is_cpu_controlled && !entryByMember.has(member.member_id))
        : [];
    const canStart = hasEnoughTeams && waitingOn.length === 0;
    const nextSeasonNumber = (state.season?.season_number ?? 0) + 1;
    const cpuFillNote = `${openSeats === 1 ? 'A CPU team takes' : 'CPU teams take'} the ${openSeats === 1 ? 'open seat' : `${openSeats} open seats`} when you start.`;

    function startNote(): string {
        if (!hasEnoughTeams) return `You need at least 2 teams to ${isDraft ? 'draft' : 'play'}. Invite someone, or turn on CPU teams.`;
        if (waitingOn.length > 0) return `Waiting on a team from ${waitingOn.map(member => member.display_name).join(', ')}. You can have the CPU build one for anyone who can't make it.`;
        const lockNote = isDraft ? 'The draft order is random, and members are locked in.' : 'The season gets its own copy of each team, and members are locked in.';
        if (!isOpen || openSeats <= 0) return lockNote;
        if (cpuFill) return `${cpuFillNote} ${lockNote}`;
        return `${openSeats} seat${openSeats === 1 ? ' is' : 's are'} still open - the ${isDraft ? 'draft' : 'season'} runs with the ${members.length} teams here. Turn on CPU teams if you want ${league.settings.team_count}.`;
    }

    const start = () => run('start', async () => {
        if (isDraft) await startDraft(token, league.league_id, 1);
        else await startWithEnteredTeams(token, league.league_id, nextSeasonNumber);
        onStarted();
    });
    // Only members get the code
    const joinCode = league.join_code;
    const inviteLink = `${window.location.origin}/leagues/join/${joinCode}`;
    const leagueLink = `${window.location.origin}/leagues/${league.league_id}`;

    async function run(key: string, action: () => Promise<void>) {
        setBusy(key);
        setError(null);
        try {
            await action();
        } catch (err) {
            setError(errorMessage(err));
        } finally {
            setBusy(null);
        }
    }

    function copy(text: string, which: 'code' | 'link') {
        navigator.clipboard?.writeText(text).then(() => {
            setCopied(which);
            window.setTimeout(() => setCopied(null), 1500);
        });
    }

    const handleRemove = (member: LeagueMember) => run(`remove-${member.member_id}`, async () => {
        const next = await removeLeagueMember(token, league.league_id, member.member_id);
        if (member.user_id === userId) onLeft();
        else onStateChange(next);
    });

    const toggleCpuControl = (member: LeagueMember) => run(`cpu-${member.member_id}`, async () => {
        onStateChange(await setMemberCpuControl(token, league.league_id, member.member_id, !member.is_cpu_controlled));
    });

    async function saveAccess(patch: Partial<LeagueAccess>) {
        setSavingAccess(patch);
        await run('access', async () => onStateChange(await updateLeague(token, league.league_id, patch)));
        setSavingAccess(null);
    }

    const saveCpuFill = (cpuFill: boolean) => run('cpu-fill', async () => {
        onStateChange(await updateLeague(token, league.league_id, { settings: { cpu_fill: cpuFill } }));
    });

    const answerRequest = (request: LeagueJoinRequest, approve: boolean) => run(`request-${request.user_id}`, async () => {
        onStateChange(await answerLeagueRequest(token, league.league_id, request.user_id, approve));
    });

    return (
        <div className="flex flex-col gap-5">
            {isCommissioner && isOpen && joinRequests.length > 0 && (
                <JoinRequests requests={joinRequests} hasSeat={openSeats > 0} busy={busy} onAnswer={answerRequest} />
            )}

            {isOpen && joinCode && (
                <section className="flex flex-col gap-2">
                    <Heading level="panel" as="h2">Invite</Heading>
                    <div className="flex flex-wrap items-center gap-2">
                        <div className="flex items-center gap-2 rounded-card border border-(--divider) bg-(--background-secondary) pl-3 pr-1 py-1">
                            <span className="font-display-upright text-[22px] leading-none tracking-[0.2em] text-(--text-primary) tabular-nums">{joinCode}</span>
                            <button type="button" onClick={() => copy(joinCode, 'code')} className={SECONDARY_SM} title="Copy code" aria-label="Copy code">
                                {copied === 'code' ? <FaCheck /> : <FaCopy />}
                            </button>
                        </div>
                        <button type="button" onClick={() => copy(inviteLink, 'link')} className={SECONDARY_SM}>
                            {copied === 'link' ? <FaCheck /> : <FaLink />}
                            {copied === 'link' ? 'Link copied' : 'Copy invite link'}
                        </button>
                    </div>
                </section>
            )}

            {isCommissioner && (
                <section className="flex flex-col items-start gap-2">
                    <div className="w-full max-w-xl">
                        <LeagueAccessFields access={league} onChange={saveAccess} saving={savingAccess} showApproval={isOpen} />
                    </div>
                    {league.visibility === 'public' && (league.is_pool_shared ? (
                        !isOpen && (
                            <button type="button" onClick={() => copy(leagueLink, 'link')} className={SECONDARY_SM}>
                                {copied === 'link' ? <FaCheck /> : <FaLink />}
                                {copied === 'link' ? 'Link copied' : 'Copy league link'}
                            </button>
                        )
                    ) : (
                        <SoftNotice>A release in the card pool is private or unpublished now, so only members can see this league.</SoftNotice>
                    ))}
                </section>
            )}

            {isEnteringTeams && me && (
                <LeagueTeamEntry
                    league={league}
                    entry={entryByMember.get(me.member_id) ?? null}
                    displayName={me.display_name}
                    token={token}
                    onStateChange={onStateChange}
                />
            )}

            <section className="flex flex-col gap-2">
                <Heading level="panel" as="h2">Members <span className="tabular-nums text-(--text-tertiary)">{members.length}/{league.settings.team_count}</span></Heading>
                {isCommissioner && isOpen && (
                    <div className="w-full max-w-xl">
                        <CpuFillField isEnabled={cpuFill} onChange={saveCpuFill} isDisabled={busy !== null} />
                    </div>
                )}
                <div className="flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden">
                    {members.map(member => {
                        const isMe = member.user_id === userId;
                        const isMemberCommissioner = member.user_id === league.commissioner_user_id;
                        const canRemove = isOpen && !isMemberCommissioner && (isCommissioner || isMe);
                        const entry = isEnteringTeams ? entryByMember.get(member.member_id) : undefined;
                        // The CPU only makes a roster, so it's offered until rosters are set - and to anyone who needs to switch it off
                        const canSetCpu = !!member.user_id && (!entry || member.is_cpu_controlled) && (isCommissioner || isMe)
                            && (isOpen || isEnteringTeams || state.season?.status === 'drafting' || member.is_cpu_controlled);
                        return (
                            <div key={member.member_id} className="flex items-center gap-3 px-3 py-2 bg-(--background-secondary)">
                                <SeatAvatar name={member.display_name} avatarUrl={member.avatar_url} isCpu={!member.user_id} size={32} />
                                <div className="flex-1 min-w-0">
                                    <div className="text-[13px] font-bold text-(--text-primary) truncate">{member.display_name}</div>
                                    <div className="text-[11px] text-(--text-tertiary)">
                                        {[isMemberCommissioner && 'Commissioner', !member.user_id && 'CPU', isMe && 'You', member.is_cpu_controlled && !entry && (isDraft ? 'CPU is drafting' : 'CPU builds the team'),
                                            isEnteringTeams && member.user_id && !member.is_cpu_controlled && !entry && 'No team yet'].filter(Boolean).join(' · ') || 'Member'}
                                    </div>
                                </div>
                                {entry && (
                                    <span className="flex items-center gap-2 min-w-0 text-[12px] text-(--text-secondary)">
                                        <TeamChip team={leagueTeamIdentity(entry)} />
                                        <span className="hidden sm:inline truncate">{entry.name}</span>
                                    </span>
                                )}
                                {canSetCpu && (
                                    <button
                                        type="button"
                                        onClick={() => toggleCpuControl(member)}
                                        disabled={busy !== null}
                                        className={SECONDARY_SM}
                                        title={!isDraft
                                            ? (member.is_cpu_controlled ? 'Stop the CPU from building this team' : `The CPU builds a team for ${isMe ? 'you' : member.display_name} if there's none entered`)
                                            : member.is_cpu_controlled
                                            ? `Give ${isMe ? 'yourself' : member.display_name} the picks back`
                                            : `The CPU makes all of ${isMe ? 'your' : `${member.display_name}'s`} picks until it's switched off`}
                                    >
                                        {busy === `cpu-${member.member_id}` ? <FaSpinner className="animate-spin" /> : <FaRobot />}
                                        {member.is_cpu_controlled ? (isMe ? 'Take over' : 'Give back') : isDraft ? 'CPU drafts' : 'CPU builds'}
                                    </button>
                                )}
                                {canRemove && (
                                    <button type="button" onClick={() => handleRemove(member)} disabled={busy !== null} className={SECONDARY_SM} title={isMe ? 'Leave league' : 'Remove'}>
                                        {busy === `remove-${member.member_id}` ? <FaSpinner className="animate-spin" /> : <FaUserMinus />}
                                        <span className="hidden sm:inline">{isMe ? 'Leave' : 'Remove'}</span>
                                    </button>
                                )}
                            </div>
                        );
                    })}
                    {isOpen && Array.from({ length: Math.max(0, openSeats) }, (_, i) => (
                        <div key={`open-${i}`} className="flex items-center gap-3 px-3 py-2 text-[12px] text-(--text-tertiary)">
                            <div className="size-8 shrink-0 rounded-full border border-dashed border-(--divider)" />
                            Open seat{cpuFill && ' · CPU if nobody joins'}
                        </div>
                    ))}
                </div>
            </section>

            <section className="flex flex-col gap-2">
                <Heading level="panel" as="h2">Rules</Heading>
                <LeagueRules settings={league.settings} className="grid-cols-2 sm:grid-cols-4" />
            </section>

            {error && <InlineError size="md">{error}</InlineError>}

            {isCommissioner && (isOpen || isEnteringTeams) && (
                <section className="flex flex-col items-start gap-1">
                    <button
                        type="button"
                        onClick={start}
                        disabled={busy !== null || !canStart}
                        className={buttonClass('feature', 'md')}
                    >
                        {busy === 'start' ? <FaSpinner className="animate-spin" /> : <FaPlay className="text-[12px]" />}
                        {isDraft ? 'Start draft' : `Start season ${nextSeasonNumber}`}
                    </button>
                    <span className="text-[11px] text-(--text-tertiary)">
                        {startNote()}
                    </span>
                </section>
            )}
        </div>
    );
}

type JoinRequestsProps = {
    requests: LeagueJoinRequest[];
    hasSeat: boolean;
    /** The action in flight, `request-<user id>` for an answer here. */
    busy: string | null;
    onAnswer: (request: LeagueJoinRequest, approve: boolean) => void;
};

/** People waiting on the commissioner. Declined ones stay listed, so a no can be taken back. */
function JoinRequests({ requests, hasSeat, busy, onAnswer }: JoinRequestsProps) {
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
                                <button type="button" onClick={() => onAnswer(request, false)} disabled={busy !== null} className={SECONDARY_SM} title="Decline">
                                    <FaXmark /> <span className="hidden sm:inline">Decline</span>
                                </button>
                            )}
                            <button
                                type="button"
                                onClick={() => onAnswer(request, true)}
                                disabled={busy !== null || !hasSeat}
                                className={buttonClass(isDeclined ? 'secondary' : 'primary', 'sm')}
                                title={hasSeat ? 'Approve' : 'No open seats'}
                            >
                                {busy === `request-${request.user_id}` ? <FaSpinner className="animate-spin" /> : <FaCheck />} Approve
                            </button>
                        </div>
                    );
                })}
            </div>
            {!hasSeat && <span className="text-[11px] text-(--text-tertiary)">The league is full. Remove a member to approve someone else.</span>}
        </section>
    );
}
