import { useEffect, useMemo, useState } from 'react';
import { FaCheck, FaForward, FaForwardFast } from 'react-icons/fa6';
import type { LeagueRecap, LeagueRecapGame } from '../../../api/leagues';
import type { SeasonSimSummary } from '../../../api/sim';
import { ordinal } from '../../../functions/formatters';
import { usePrefersReducedMotion } from '../../../hooks/usePrefersReducedMotion';
import { Heading } from '../../shared/Heading';
import { Modal } from '../../shared/Modal';
import { StatTile } from '../../shared/StatTile';
import { TeamChip } from '../../shared/TeamChip';
import { buttonClass } from '../../shared/buttonStyles';
import { CAPS_LABEL_CLASS } from '../../shared/fieldStyles';
import { ReplayStart } from '../../team_builder/sim/ReplayStart';
import { SimDiceRoll } from '../../team_builder/sim/SimDiceRoll';
import { SimWinPctChart } from '../../team_builder/sim/SimWinPctChart';
import { roundLabel } from '../../team_builder/sim/roundLabel';
import { leagueTeamIdentity } from '../leagueUi';
import { teamStanding } from './seasonProgress';

/** About how long the regular-season games take to play back, however many there are. */
const REGULAR_REPLAY_MS = 7000;
const MIN_GAME_MS = 40;
const MAX_GAME_MS = 450;
/** Every postseason game gets its own beat. */
const POSTSEASON_GAME_MS = 900;
const RECENT_GAMES = 10;

type Props = {
    /** One per team I manage. */
    recaps: LeagueRecap[];
    /** Right after simming them, rather than on coming back to the league. */
    isJustSimmed?: boolean;
    /** For where each team stands now. */
    summary: SeasonSimSummary | null;
    /** The last replay has played out. */
    onFinished: () => void;
    onClose: () => void;
};

/** What my teams did in the games just simmed, played back game by game once the viewer presses Play. Several
 *  teams play one after another. */
export function LeagueRecapModal({ recaps, isJustSimmed = false, summary, onFinished, onClose }: Props) {
    const [index, setIndex] = useState(0);
    const [isSkipped, setIsSkipped] = useState(false);
    const [isStarted, setIsStarted] = useState(false);
    const prefersReduced = usePrefersReducedMotion();
    const recap = recaps[Math.min(index, recaps.length - 1)];
    const isLastTeam = index >= recaps.length - 1;

    const { before, fresh } = useMemo(() => ({
        before: recap.games.filter(game => !game.is_new),
        fresh: recap.games.filter(game => game.is_new),
    }), [recap]);
    const [played, setPlayed] = useState(0);
    const shown = isSkipped || prefersReduced ? fresh.length : played;
    const isDone = shown >= fresh.length;

    useEffect(() => {
        if (isDone || !isStarted) return;
        const regularCount = fresh.filter(game => game.round === 'REG').length;
        const delay = fresh[shown].round === 'REG'
            ? Math.min(MAX_GAME_MS, Math.max(MIN_GAME_MS, REGULAR_REPLAY_MS / regularCount))
            : POSTSEASON_GAME_MS;
        const timer = window.setTimeout(() => setPlayed(shown + 1), delay);
        return () => window.clearTimeout(timer);
    }, [fresh, shown, isDone, isStarted]);

    useEffect(() => {
        if (isDone && isLastTeam) onFinished();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [isDone, isLastTeam]);

    const nextTeam = () => {
        setIndex(index + 1);
        setIsStarted(true); // Even if the last team was skipped before it played
        setPlayed(0);
        setIsSkipped(false);
    };

    const revealed = fresh.slice(0, shown);
    const regular = [...before, ...revealed].filter(game => game.round === 'REG');
    const latest = regular.at(-1);
    const freshRegular = revealed.filter(game => game.round === 'REG');
    // Keyed by place in the stretch, so a chip only fades in once as the row moves along
    const firstRecent = Math.max(0, freshRegular.length - RECENT_GAMES);
    const postseason = revealed.filter(game => game.round !== 'REG');
    const hasRegular = fresh.some(game => game.round === 'REG');

    // How far it goes would give away a postseason run
    const dateRange = isDone ? `${dateLabel(fresh[0].date)} to ${dateLabel(fresh[fresh.length - 1].date)}` : `From ${dateLabel(fresh[0].date)}`;

    const footer = (
        <div className="flex w-full justify-end gap-2">
            {!isDone && (
                <button type="button" onClick={() => setIsSkipped(true)} className={buttonClass('secondary', 'sm')}>
                    <FaForwardFast className="text-[11px]" /> Skip to the end
                </button>
            )}
            {isDone && !isLastTeam && (
                <button type="button" onClick={nextTeam} className={buttonClass('primary', 'sm')}>
                    <FaForward className="text-[11px]" /> Next team
                </button>
            )}
            {isDone && isLastTeam && (
                <button type="button" onClick={onClose} className={buttonClass('primary', 'sm')}>
                    <FaCheck className="text-[11px]" /> Done
                </button>
            )}
        </div>
    );

    return (
        <Modal
            title={isJustSimmed ? 'The results' : 'Since you were last here'}
            subtitle={`${dateRange}${recaps.length > 1 ? ` · Team ${index + 1} of ${recaps.length}` : ''}`}
            onClose={onClose}
            footer={footer}
            size="md"
        >
            <div className="flex flex-col gap-4 p-4">
                <div className="flex items-center gap-3">
                    <TeamChip team={leagueTeamIdentity(recap.team)} />
                    <div className="flex-1 min-w-0"><Heading level="section" as="div" fit>{recap.team.name}</Heading></div>
                    <span className="font-display-upright text-[32px] leading-none tabular-nums text-(--text-primary)">
                        {latest ? `${latest.wins}-${latest.losses}` : '0-0'}
                    </span>
                </div>

                {isDone ? <RecapSummary recap={recap} games={fresh} summary={summary} /> : !isStarted ? (
                    // No game count, which would give away a postseason run
                    <ReplayStart label="Your results are in" onPlay={() => setIsStarted(true)} />
                ) : (
                    <div className="pt-8 pb-1"><SimDiceRoll /></div>
                )}

                {hasRegular && (
                    <>
                        <SimWinPctChart games={regular} totalGames={recap.games_per_team} />
                        <div className="flex flex-col gap-1.5">
                            <span className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>Latest games</span>
                            {/* Holds its height, so the first game doesn't push the page down */}
                            <div className="grid grid-cols-5 sm:grid-cols-10 gap-1 min-h-24 sm:min-h-12 content-start">
                                {freshRegular.slice(firstRecent).map((game, i) => <GameChip key={firstRecent + i} game={game} />)}
                            </div>
                        </div>
                    </>
                )}

                {groupByRound(postseason).map(({ round, opponent, games }) => (
                    <div key={`${round}-${opponent}`} className="flex flex-col gap-1.5">
                        <span className="text-[13px] font-bold text-(--text-primary)">
                            {roundLabel(round, null)} vs {opponent}
                            <span className="ml-2 tabular-nums text-(--text-secondary)">{games.filter(game => game.is_win).length}-{games.filter(game => !game.is_win).length}</span>
                        </span>
                        <div className="grid grid-cols-4 sm:grid-cols-7 gap-1">
                            {games.map((game, i) => <GameChip key={i} game={game} />)}
                        </div>
                    </div>
                ))}
            </div>
        </Modal>
    );
}

/** The stretch in four numbers. */
function RecapSummary({ recap, games, summary }: { recap: LeagueRecap; games: LeagueRecapGame[]; summary: SeasonSimSummary | null }) {
    const wins = games.filter(game => game.is_win).length;
    const runDiff = games.reduce((sum, game) => sum + game.runs_scored - game.runs_allowed, 0);
    const place = teamStanding(summary, recap.team.abbreviation);
    return (
        <div className="fade-in grid grid-cols-2 sm:grid-cols-4 gap-2">
            <StatTile label="Record" value={`${wins}-${games.length - wins}`} />
            <StatTile label="Run diff" value={runDiff > 0 ? `+${runDiff}` : runDiff} />
            <StatTile label="Best streak" value={`${longestWinStreak(games)} W`} />
            {place && <StatTile label={place.division} value={ordinal(place.rank)} />}
        </div>
    );
}

function GameChip({ game }: { game: LeagueRecapGame }) {
    return (
        <div
            className={`fade-in flex flex-col items-center rounded-plate border py-1 text-[11px] leading-tight tabular-nums ${game.is_win
                ? 'border-(--showdown-blue) text-(--text-primary)'
                : 'border-(--divider) text-(--text-tertiary)'}`}
            title={dateLabel(game.date)}
        >
            <span className="font-bold">{game.is_win ? 'W' : 'L'} {game.runs_scored}-{game.runs_allowed}</span>
            <span>{game.is_home ? 'vs' : '@'} {game.opponent}</span>
        </div>
    );
}

/** Postseason games by series, in the order they were played. */
function groupByRound(games: LeagueRecapGame[]) {
    const series: { round: string; opponent: string; games: LeagueRecapGame[] }[] = [];
    for (const game of games) {
        const current = series.at(-1);
        if (current?.round === game.round) current.games.push(game);
        else series.push({ round: game.round, opponent: game.opponent, games: [game] });
    }
    return series;
}

function longestWinStreak(games: LeagueRecapGame[]): number {
    let best = 0, run = 0;
    for (const game of games) {
        run = game.is_win ? run + 1 : 0;
        best = Math.max(best, run);
    }
    return best;
}

/** "Apr 3" from an ISO date, without shifting it to the viewer's time zone. */
function dateLabel(iso: string): string {
    return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}
