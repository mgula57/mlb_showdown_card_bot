import { useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { FaArrowRightToBracket, FaCheck, FaClock, FaForward, FaPlay, FaRightToBracket, FaSpinner, FaUsers, FaXmark } from 'react-icons/fa6';
import {
    setTeamReady, startDraft, startSeason, startWithEnteredTeams,
    type LeagueSeason, type LeagueState, type LeagueTeam,
} from '../../api/leagues';
import { InlineError } from '../shared/InlineError';
import { buttonClass } from '../shared/buttonStyles';
import { CancelDraftModal } from './draft/CancelDraftModal';
import { RosterDeadlineModal } from './RosterDeadlineModal';
import { NextSeasonModal } from './NextSeasonModal';
import { leagueStart } from './leagueStart';
import { errorMessage, isDraftLeague, isPastDeadline, leagueTeamsPath } from './leagueUi';

export type LeagueActionsProps = {
    state: LeagueState;
    /** The season as far as it can be shown without spoiling a replay (`useRevealedSeason`). */
    shown: LeagueSeason | null;
    token: string;
    /** Opens the join panel. Left out when there's no joining this league. */
    onJoin?: () => void;
    onOpenDraft: () => void;
    /** Opens the commissioner's sim modal (`SimSeasonModal`). */
    onOpenSim: () => void;
    /** Something changed on the server - refetches the league. */
    onChange: () => Promise<void>;
    /** A draft, or a season of brought teams, started. */
    onStarted: () => Promise<void> | void;
};

type Action = {
    key: string;
    label: string;
    icon: ReactNode;
    onClick: () => void;
    isDisabled?: boolean;
    /** Spins while it waits on the server. */
    isBusy?: boolean;
};

/** "BOS, NYY and 3 more": the first few teams by name, since a league can have 30. */
function waitingOnLabel(teams: LeagueTeam[]): string {
    const MAX_NAMED = 3;
    const named = teams.slice(0, teams.length > MAX_NAMED ? MAX_NAMED - 1 : MAX_NAMED).map(team => team.abbreviation);
    const rest = teams.length - named.length;
    const parts = rest > 0 ? [...named, `${rest} more`] : named;
    return parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0];
}

/** Everything that moves a league along, beside its status: starting, drafting, simming, the next season. The first
 *  button is the main one. Mostly the commissioner's; others get joining and entering a team. Lays out as items of
 *  the status panel's wrapping row: its note before the buttons in a wide panel and on its own line in a narrow one,
 *  any error always on its own line. */
export function LeagueActions({ state, shown, token, onJoin, onOpenDraft, onOpenSim, onChange, onStarted }: LeagueActionsProps) {
    const { league, season, is_commissioner: isCommissioner } = state;
    const navigate = useNavigate();
    const [busy, setBusy] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [isNextSeasonOpen, setIsNextSeasonOpen] = useState(false);
    const [isDeadlineOpen, setIsDeadlineOpen] = useState(false);
    const [isCancelDraftOpen, setIsCancelDraftOpen] = useState(false);

    const leagueId = league.league_id;
    const isVisitor = state.my_slot_ids.length === 0;
    const isDraft = isDraftLeague(league.settings);
    const isRunning = season?.job_status === 'running';

    async function run(key: string, action: () => Promise<unknown>) {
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

    /** An action on the server, and the league as it is after. */
    const serverAction = (key: string, label: string, icon: ReactNode, request: () => Promise<unknown>, after: () => Promise<void> | void = onChange): Action => ({
        key, label, icon, isBusy: busy === key, isDisabled: isRunning || busy !== null,
        onClick: () => run(key, async () => { await request(); await after(); }),
    });

    function forNow(): { actions: Action[]; note?: string } {
        const start = leagueStart(state);

        if (!season) {
            if (onJoin) return { actions: [{ key: 'join', label: 'Join', icon: <FaRightToBracket className="text-[11px]" />, onClick: onJoin }] };
            if (isVisitor && state.league.visibility === 'viewable') return { actions: [], note: 'You need an invite to join this league.' };
            if (!isCommissioner) return { actions: [] };
            const action = serverAction('start', isDraft ? 'Start draft' : 'Start season 1', <FaPlay className="text-[11px]" />,
                () => (isDraft ? startDraft(token, leagueId, 1) : startWithEnteredTeams(token, leagueId, 1)), onStarted);
            return { actions: [{ ...action, isDisabled: action.isDisabled || !start.canStart }], note: start.note };
        }

        const { season_number: number, status } = season;
        if (status === 'drafting') {
            return {
                actions: [
                    { key: 'draft', label: isVisitor ? 'Watch draft' : 'Join draft', icon: <FaArrowRightToBracket className="text-[11px]" />, onClick: onOpenDraft },
                    ...(isCommissioner ? [{ key: 'cancel_draft', label: 'Cancel draft', icon: <FaXmark />, onClick: () => setIsCancelDraftOpen(true) }] : []),
                ],
            };
        }

        if (status === 'setup') {
            // The team being looked at, unless the CPU runs it, which is always ready
            const myTeam = state.teams.find(team => team.slot_id === state.my_slot_ids[0] && !team.is_cpu_controlled);
            const isPast = isPastDeadline(season);
            const ready = myTeam && serverAction('ready', myTeam.is_ready ? 'Not ready yet' : "I'm ready", myTeam.is_ready ? <FaXmark /> : <FaCheck />,
                () => setTeamReady(token, leagueId, number, myTeam.slot_id, !myTeam.is_ready));
            // The deadline passing readies everyone, which can't be taken back
            const canTakeBack = myTeam?.is_ready && !isPast;
            if (!isCommissioner) {
                if (!ready || !myTeam) return { actions: [] };
                return {
                    actions: myTeam.is_ready && !canTakeBack ? [] : [ready],
                    note: !myTeam.is_ready ? 'Finalize your lineup and rotation in Teams, then say when you\'re ready.'
                        : `${isPast ? 'The deadline has passed, so every team is ready.' : "You're ready."} You can still change your lineup until the commissioner starts the season.`,
                };
            }
            const waitingOn = state.teams.filter(team => !team.is_ready);
            return {
                actions: [
                    ...(ready && !myTeam?.is_ready ? [ready] : []),
                    serverAction('start', 'Start regular season', <FaPlay className="text-[11px]" />, () => startSeason(token, leagueId, number)),
                    { key: 'deadline', label: season.ready_by ? 'Change deadline' : 'Set a deadline', icon: <FaClock />, isDisabled: busy !== null, onClick: () => setIsDeadlineOpen(true) },
                    ...(ready && canTakeBack ? [ready] : []),
                ],
                note: `${waitingOn.length > 0 ? `Waiting on ${waitingOnLabel(waitingOn)}. You can start without them.` : 'Every team is ready.'} The schedule and team abbreviations lock once it starts.`,
            };
        }

        if (status === 'regular' || status === 'postseason') {
            if (!isCommissioner) return { actions: [], note: isVisitor ? undefined : 'The commissioner sims the games. You can change your lineup in Teams between sims.' };
            return { actions: [{ key: 'sim', label: isRunning ? 'View progress' : 'Simulate', icon: <FaForward className="text-[10px]" />, onClick: onOpenSim }] };
        }

        // Complete, which waits for its replay too
        if (shown?.status !== 'complete' || isVisitor) return { actions: [] };
        const hasEntry = state.entries.some(entry => entry.slot_id === state.my_slot_ids[0]);
        const openTeams = () => navigate(leagueTeamsPath(leagueId));
        if (!isCommissioner) {
            return isDraft ? { actions: [] } : {
                actions: [{ key: 'pick', label: hasEntry ? 'Change team' : 'Pick your next team', icon: <FaUsers />, onClick: openTeams }],
                note: hasEntry ? `Your team carries over to season ${start.nextSeasonNumber}, unless you edit it or swap it first.` : `Season ${start.nextSeasonNumber} can't start without your team.`,
            };
        }
        const label = `Start season ${start.nextSeasonNumber}`;
        const icon = <FaPlay className="text-[11px]" />;
        if (isDraft) return { actions: [{ key: 'next', label, icon, onClick: () => setIsNextSeasonOpen(true) }] };
        const action = serverAction('next', label, icon, () => startWithEnteredTeams(token, leagueId, start.nextSeasonNumber), onStarted);
        return { actions: [{ ...action, isDisabled: action.isDisabled || !start.canStart }], note: start.note };
    }

    const { actions, note } = forNow();
    const failure = error ?? (isCommissioner && season?.job_status === 'failed' ? season.job_error : null);
    return (
        <>
            {actions.length > 0 && (
                <div className="@lg:order-1 flex flex-wrap gap-2">
                    {actions.map(({ key, label, icon, onClick, isDisabled, isBusy }, i) => (
                        <button key={key} type="button" onClick={onClick} disabled={isDisabled} className={buttonClass(i === 0 ? 'primary' : 'secondary', 'sm')}>
                            {isBusy ? <FaSpinner className="animate-spin" /> : icon} {label}
                        </button>
                    ))}
                </div>
            )}
            {isDeadlineOpen && season?.status === 'setup' && (
                <RosterDeadlineModal season={season} token={token} onChange={onChange} onClose={() => setIsDeadlineOpen(false)} />
            )}
            {isCancelDraftOpen && season?.status === 'drafting' && (
                <CancelDraftModal season={season} token={token} onChange={onChange} onClose={() => setIsCancelDraftOpen(false)} />
            )}
            {isNextSeasonOpen && season && (
                <NextSeasonModal
                    league={league}
                    seasonNumber={season.season_number + 1}
                    token={token}
                    onKept={onChange}
                    onDraftStarted={onStarted}
                    onClose={() => setIsNextSeasonOpen(false)}
                />
            )}
            {note && <p className="basis-full @lg:flex-2 @lg:basis-0 @lg:min-w-36 @lg:pl-4 @lg:border-l border-(--divider) text-[11px] text-(--text-tertiary)">{note}</p>}
            {failure && <div className="order-2 basis-full"><InlineError size="md">{failure}</InlineError></div>}
        </>
    );
}
