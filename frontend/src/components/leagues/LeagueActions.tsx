import { useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { FaArrowRightToBracket, FaArrowRotateRight, FaForward, FaPlay, FaRightToBracket, FaShuffle, FaSpinner, FaUsers } from 'react-icons/fa6';
import {
    runItBack, startDraft, startSeason, startWithEnteredTeams,
    type LeagueSeason, type LeagueState,
} from '../../api/leagues';
import { InlineError } from '../shared/InlineError';
import { buttonClass } from '../shared/buttonStyles';
import { leagueStart } from './leagueStart';
import { errorMessage, isDraftLeague } from './leagueUi';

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
    /** The first draft, or a season of brought teams, started. */
    onStarted: () => void;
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

/** Everything that moves a league along, beside its status: starting, drafting, simming, the next season. The first
 *  button is the main one. Mostly the commissioner's; others get joining and entering a team. Lays out as items of
 *  the status panel's wrapping row, with its note and any error on lines of their own. */
export function LeagueActions({ state, shown, token, onJoin, onOpenDraft, onOpenSim, onChange, onStarted }: LeagueActionsProps) {
    const { league, season, is_commissioner: isCommissioner } = state;
    const navigate = useNavigate();
    const [busy, setBusy] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);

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
            if (!isCommissioner) return { actions: [] };
            const action = serverAction('start', isDraft ? 'Start draft' : 'Start season 1', <FaPlay className="text-[11px]" />,
                () => (isDraft ? startDraft(token, leagueId, 1) : startWithEnteredTeams(token, leagueId, 1)), onStarted);
            return { actions: [{ ...action, isDisabled: action.isDisabled || !start.canStart }], note: start.note };
        }

        const { season_number: number, status } = season;
        if (status === 'drafting') {
            return { actions: [{ key: 'draft', label: isVisitor ? 'Watch draft' : 'Join draft', icon: <FaArrowRightToBracket className="text-[11px]" />, onClick: onOpenDraft }] };
        }

        if (status === 'setup') {
            if (!isCommissioner) return { actions: [] };
            return {
                actions: [serverAction('start', 'Start season', <FaPlay className="text-[11px]" />, () => startSeason(token, leagueId, number))],
                note: 'Writes the schedule. The settings in the Season tab lock once it starts.',
            };
        }

        if (status === 'regular' || status === 'postseason') {
            if (!isCommissioner) return { actions: [], note: isVisitor ? undefined : 'The commissioner sims the games. You can change your lineup in Rosters between sims.' };
            return { actions: [{ key: 'sim', label: isRunning ? 'View progress' : 'Simulate', icon: <FaForward className="text-[10px]" />, onClick: onOpenSim }] };
        }

        // Complete, which waits for its replay too
        if (shown?.status !== 'complete' || isVisitor) return { actions: [] };
        const openMembers = () => navigate(`/leagues/${leagueId}/members`);
        if (!isCommissioner) {
            return isDraft ? { actions: [] } : {
                actions: [{ key: 'pick', label: 'Pick your next team', icon: <FaUsers />, onClick: openMembers }],
                note: 'Have a team ready in case the commissioner starts the next season with new ones.',
            };
        }
        const again = serverAction('again', 'Run it back', <FaArrowRotateRight />, () => runItBack(token, leagueId));
        if (isDraft) {
            return {
                actions: [again, serverAction('redraft', 'Redraft', <FaShuffle />, () => startDraft(token, leagueId, number + 1))],
                note: "Run it back keeps every team's roster and this season's rules. Redraft starts a new draft from empty teams, by the league's current rules.",
            };
        }
        return {
            actions: [again, start.canStart
                ? serverAction('start', `Start season ${start.nextSeasonNumber}`, <FaPlay className="text-[11px]" />, () => startWithEnteredTeams(token, leagueId, start.nextSeasonNumber), onStarted)
                : { key: 'bring', label: 'Bring new teams', icon: <FaUsers />, onClick: openMembers }],
            note: start.canStart
                ? `Run it back keeps every team's roster and this season's rules. Start season ${start.nextSeasonNumber} uses the teams entered in Members.`
                : `Run it back keeps every team's roster and this season's rules. To play new teams instead: ${start.note}`,
        };
    }

    const { actions, note } = forNow();
    const failure = error ?? (isCommissioner && season?.job_status === 'failed' ? season.job_error : null);
    return (
        <>
            {actions.length > 0 && (
                <div className="flex flex-wrap gap-2">
                    {actions.map(({ key, label, icon, onClick, isDisabled, isBusy }, i) => (
                        <button key={key} type="button" onClick={onClick} disabled={isDisabled} className={buttonClass(i === 0 ? 'primary' : 'secondary', 'sm')}>
                            {isBusy ? <FaSpinner className="animate-spin" /> : icon} {label}
                        </button>
                    ))}
                </div>
            )}
            {note && <p className="basis-full text-[11px] text-(--text-tertiary)">{note}</p>}
            {failure && <div className="basis-full"><InlineError size="md">{failure}</InlineError></div>}
        </>
    );
}
