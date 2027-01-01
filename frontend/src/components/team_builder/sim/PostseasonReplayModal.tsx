import { useEffect, useMemo, useState } from 'react';
import { FaCheck, FaForward, FaForwardFast, FaTrophy } from 'react-icons/fa6';
import type { SeasonSimSummary, SeriesMVP, SimSeriesLine } from '../../../api/sim';
import { fallbackIdentity, fromSimTeamIdentity } from '../../../domain/adapters/fromSim';
import type { TeamIdentity } from '../../../domain/team';
import { getReadableTextColor } from '../../../functions/colors';
import { usePrefersReducedMotion } from '../../../hooks/usePrefersReducedMotion';
import { FitText } from '../../shared/FitText';
import { Heading } from '../../shared/Heading';
import { Modal } from '../../shared/Modal';
import { TeamChip } from '../../shared/TeamChip';
import { buttonClass } from '../../shared/buttonStyles';
import { CAPS_LABEL_CLASS } from '../../shared/fieldStyles';
import { PostseasonOutPlate } from './PostseasonOutPlate';
import { ReplayStart } from './ReplayStart';
import { buildReplayRounds, buildReplaySteps, seriesAfter, seriesLength, teamAtStep, type ReplayStep } from './postseasonReplay';
import { roundLabel } from './roundLabel';

const INTRO_MS = 1500;
const GAME_MS = 800;
/** A round down to one series has the screen to itself, so its games get longer. */
const FEATURE_GAME_MS = 1300;
const RESULT_MS = 2800;
/** Added to a game that knocks a team out, so the elimination plays before the next one. */
const ELIMINATION_MS = 900;

type Props = {
    summary: SeasonSimSummary;
    /** Postseason games already watched. Playback picks up after them. */
    fromGame?: number;
    /** Schedule keys of the teams to pick out: the viewer's own. */
    highlightKeys?: string[];
    /** Wait for a press of Play, for a replay the viewer didn't open themselves. */
    waitsForPlay?: boolean;
    onClose: () => void;
};

/** The postseason played back a round at a time: the matchups come in, the wins add up game by game, and the
 *  losers drop out, down to the champion. Give it a new `key` to start over. */
export function PostseasonReplayModal({ summary, fromGame = 0, highlightKeys = [], waitsForPlay = false, onClose }: Props) {
    const prefersReduced = usePrefersReducedMotion();
    const rounds = useMemo(() => buildReplayRounds(summary, fromGame), [summary, fromGame]);
    const steps = useMemo(() => buildReplaySteps(rounds), [rounds]);
    const [position, setPosition] = useState(0);
    const [isStarted, setIsStarted] = useState(!waitsForPlay);

    const resultOf = (roundIndex: number) => steps.findIndex(step => step.roundIndex === roundIndex && step.kind === 'result');
    const current: ReplayStep | undefined = steps[Math.min(position, steps.length - 1)];
    // With reduced motion there's nothing to play: each round is its result
    const step = current && prefersReduced ? steps[resultOf(current.roundIndex)] : current;
    const round = step && rounds[step.roundIndex];
    const isLastRound = !!step && step.roundIndex === rounds.length - 1;
    const isDone = !step || (isLastRound && step.kind === 'result');
    const isFeature = round?.series.length === 1;
    // Skipping to the end starts it too, and reduced motion has nothing to miss
    const isWaiting = !isStarted && position === 0 && !prefersReduced;

    useEffect(() => {
        if (!step || isDone || isWaiting || prefersReduced) return;
        const delay = step.kind === 'intro' ? INTRO_MS : step.kind === 'result' ? RESULT_MS : isFeature ? FEATURE_GAME_MS : GAME_MS;
        const isElimination = step.kind === 'game' && !!round?.series.some(line => line.winner && line.games?.length === step.game);
        const timer = window.setTimeout(() => setPosition(position + 1), delay + (isElimination ? ELIMINATION_MS : 0));
        return () => window.clearTimeout(timer);
    }, [step, round, isDone, isWaiting, isFeature, position, prefersReduced]);

    if (!step || !round) return null;

    const teamFor = (key: string) => (summary.identities[key] ? fromSimTeamIdentity(summary.identities[key]) : fallbackIdentity(key));
    const mvpOf = (series: SimSeriesLine) => summary.awards?.series_mvps?.find(mvp => (
        mvp.round === series.round && (mvp.league ?? null) === (series.league ?? null) && mvp.team === series.winner
    ));
    const isRoundOver = step.kind === 'result';
    const isMine = (series: SimSeriesLine) => highlightKeys.includes(series.home_team) || highlightKeys.includes(series.away_team);
    // The viewer's own series first, so a phone doesn't have to scroll to it
    const ordered = [...round.series].sort((a, b) => Number(isMine(b)) - Number(isMine(a)));
    const champion = round.round === 'WS' && isRoundOver ? round.series[0].winner : null;

    const footer = (
        <div className="flex w-full justify-end gap-2">
            {isDone ? (
                <button type="button" onClick={onClose} className={buttonClass('primary', 'sm')}>
                    <FaCheck className="text-[11px]" /> Done
                </button>
            ) : (
                <>
                    <button type="button" onClick={() => setPosition(steps.length - 1)} className={buttonClass('secondary', 'sm')}>
                        <FaForwardFast className="text-[11px]" /> Skip to the end
                    </button>
                    {!isLastRound && !isWaiting && (
                        <button type="button" onClick={() => setPosition(resultOf(step.roundIndex) + 1)} className={buttonClass('primary', 'sm')}>
                            <FaForward className="text-[11px]" /> Next round
                        </button>
                    )}
                </>
            )}
        </div>
    );

    return (
        <Modal title="The postseason" onClose={onClose} footer={footer} size="md">
            {/* Keyed by round, so each one makes its own entrance */}
            <div key={round.round} className="flex flex-col gap-4 p-4 overflow-hidden">
                <div className="flex flex-col items-center gap-1 text-center">
                    <Heading level="page" as="h3" className="roll-faceoff-vs">{roundLabel(round.round, null)}</Heading>
                    <span className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`} aria-live="polite">{progressLabel(step, round.series)}</span>
                    {highlightKeys.length > 0 && (
                        // Holds its height, so the series below don't shift as a team goes out
                        <div className="mt-1 min-h-5 flex flex-wrap items-center justify-center gap-x-4 gap-y-1 text-[12px] text-(--text-secondary)">
                            {highlightKeys.map(key => {
                                const at = teamAtStep(summary, key, round.round, step);
                                return at && (
                                    <span key={`${key}-${at.out}`} className="fade-in flex items-center gap-1.5">
                                        <span className="font-bold text-(--text-primary)">{teamFor(key).abbreviation}</span>
                                        {at.out && <PostseasonOutPlate out={at.out} />}
                                        {at.detail}
                                    </span>
                                );
                            })}
                        </div>
                    )}
                </div>

                {isWaiting ? (
                    <ReplayStart label="The postseason results are in" onPlay={() => setIsStarted(true)} />
                ) : isFeature ? (
                    <FeatureSeries series={round.series[0]} step={step} teamFor={teamFor} mvp={round.round === 'WS' ? undefined : mvpOf(round.series[0])} />
                ) : (
                    <div className="grid sm:grid-cols-2 gap-3">
                        {ordered.map(series => (
                            <SeriesTile
                                key={`${series.league}-${series.home_team}-${series.away_team}`}
                                series={series}
                                step={step}
                                teamFor={teamFor}
                                mvp={mvpOf(series)}
                                isHighlighted={isMine(series)}
                            />
                        ))}
                    </div>
                )}

                {champion && <ChampionPanel team={teamFor(champion)} mvp={mvpOf(round.series[0])} />}
            </div>
        </Modal>
    );
}

type SeriesProps = {
    series: SimSeriesLine;
    step: ReplayStep;
    teamFor: (key: string) => TeamIdentity;
    mvp?: SeriesMVP;
};

/** One of several series going at once. */
function SeriesTile({ series, step, teamFor, mvp, isHighlighted }: SeriesProps & { isHighlighted: boolean }) {
    const state = seriesAfter(series, step.game, step.kind === 'result');
    const rows = [
        { key: series.away_team, wins: state.awayWins, entrance: 'roll-faceoff-in-left' },
        { key: series.home_team, wins: state.homeWins, entrance: 'roll-faceoff-in-right' },
    ];
    return (
        <div className={`flex flex-col gap-2 rounded-card border bg-(--background-secondary) p-3 min-w-0 ${isHighlighted ? 'border-(--showdown-blue)' : 'border-(--divider)'}`}>
            {series.league && <span className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>{roundLabel(series.round, series.league)}</span>}
            {rows.map(({ key, wins, entrance }) => {
                const team = teamFor(key);
                const isWinner = state.winner === key;
                const fill = team.primaryColor ?? 'var(--background-quaternary)';
                return (
                    <div key={key} className={entrance}>
                        <div
                            className={`relative isolate flex flex-1 min-w-0 items-center gap-2 rounded-control px-2 py-1 transition-colors duration-300 ${isWinner ? 'series-winner' : 'text-(--text-primary)'} ${isOut(state.winner, key) ? 'roll-clash-lose' : ''}`}
                            style={isWinner && team.primaryColor ? { color: getReadableTextColor(team.primaryColor, 'white') } : undefined}
                        >
                            {/* The winner's color sweeps in behind its row */}
                            {isWinner && <span aria-hidden className="series-winner-fill absolute inset-0 -z-10 rounded-control" style={{ backgroundColor: fill }} />}
                            <TeamChip team={team} size="sm" />
                            <span className="flex-1 min-w-0 truncate text-[13px] font-semibold"><TeamName name={team.name} isOut={isOut(state.winner, key)} /></span>
                            {isWinner && <FaCheck className="result-pop shrink-0 text-[12px]" aria-label="Won the series" />}
                            <WinCount wins={wins} className="text-[24px]" />
                        </div>
                    </div>
                );
            })}
            <SeriesNote series={series} state={state} teamFor={teamFor} mvp={mvp} />
        </div>
    );
}

/** A round's only series, with the whole stage: each club on its own color. */
function FeatureSeries({ series, step, teamFor, mvp }: SeriesProps) {
    const state = seriesAfter(series, step.game, step.kind === 'result');
    const side = (key: string, wins: number, entrance: string) => {
        const team = teamFor(key);
        const color = team.primaryColor;
        return (
            <div className={`${entrance} flex-1 min-w-0`}>
                <div
                    className={`flex flex-1 min-w-0 flex-col items-center gap-2 rounded-card border border-(--divider) px-3 py-5 ${color ? '' : 'bg-(--background-tertiary) text-(--text-primary)'} ${isOut(state.winner, key) ? 'roll-clash-lose' : state.winner ? 'series-winner ring-3 ring-(--gold)' : ''}`}
                    style={color ? { backgroundColor: color, color: getReadableTextColor(color, 'white') } : undefined}
                >
                    {/* Half a phone's width is too little for a full club name */}
                    <span className="sm:hidden font-display-upright uppercase text-[28px] leading-none" aria-label={team.name}><TeamName name={team.abbreviation} isOut={isOut(state.winner, key)} /></span>
                    <FitText className="hidden sm:block w-full text-center font-display-upright uppercase text-[24px] leading-none"><TeamName name={team.name} isOut={isOut(state.winner, key)} /></FitText>
                    <WinCount wins={wins} className="text-[64px]" />
                </div>
            </div>
        );
    };
    return (
        <div className="flex flex-col gap-3">
            <div className="flex items-stretch gap-3">
                {side(series.away_team, state.awayWins, 'roll-faceoff-in-left')}
                <span className="self-center font-display text-[24px] leading-none text-(--showdown-red)"><span className="roll-faceoff-vs">VS</span></span>
                {side(series.home_team, state.homeWins, 'roll-faceoff-in-right')}
            </div>
            <div className="text-center"><SeriesNote series={series} state={state} teamFor={teamFor} mvp={mvp} isFeature /></div>
        </div>
    );
}

/** A club's name, struck through once it's knocked out. */
function TeamName({ name, isOut }: { name: string; isOut: boolean }) {
    return isOut ? <s className="series-strike">{name}</s> : name;
}

/** Games won, popping each time one is added. */
function WinCount({ wins, className }: { wins: number; className: string }) {
    return <span key={wins} className={`result-pop font-display-upright leading-none tabular-nums ${className}`}>{wins}</span>;
}

/** The line under a series: its last game while it's going, then who knocked out whom. */
function SeriesNote({ series, state, teamFor, mvp, isFeature = false }: Omit<SeriesProps, 'step'> & { state: ReturnType<typeof seriesAfter>; isFeature?: boolean }) {
    const abbr = (key: string) => teamFor(key).abbreviation;
    const last = state.played.at(-1);
    let note = '\u00a0'; // Holds the line's height before the first game
    if (state.winner) {
        const loser = state.winner === series.home_team ? series.away_team : series.home_team;
        const [won, lost] = [state.homeWins, state.awayWins].sort((a, b) => b - a);
        const verdict = series.round === 'WS' ? 'wins it' : `eliminates ${abbr(loser)}`;
        return (
            // As tall as the line it replaces in a tile, so the others don't shift
            <div className={`flex flex-wrap items-center gap-x-2 text-[12px] text-(--text-secondary) ${isFeature ? 'justify-center' : 'min-h-5'}`}>
                <span className={`series-verdict font-display-upright uppercase leading-none tabular-nums text-(--text-primary) ${isFeature ? 'text-[26px]' : 'text-[17px]'}`}>
                    {abbr(state.winner)} {verdict} {won}-{lost}
                </span>
                {mvp && <span className="fade-in">MVP {mvp.player.name}</span>}
            </div>
        );
    }
    if (last) {
        note = `Game ${state.played.length}: ${abbr(last.away_team)} ${last.away_score}, ${abbr(last.home_team)} ${last.home_score}`;
    }
    return (
        <div className="min-h-5 text-[12px] leading-5 tabular-nums text-(--text-secondary)">
            <span key={note} className="fade-in">{note}</span>
        </div>
    );
}

function ChampionPanel({ team, mvp }: { team: TeamIdentity; mvp?: SeriesMVP }) {
    return (
        <div className="result-pop flex items-center gap-4 rounded-card border border-(--gold)/40 bg-(--gold)/10 px-4 py-3">
            <FaTrophy className="text-[32px] text-(--gold) shrink-0" />
            <div className="flex-1 min-w-0 flex flex-col gap-1">
                <span className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>World Series champion</span>
                <Heading level="section" as="div" fit>{team.name}</Heading>
                {mvp && <span className="text-[12px] text-(--text-secondary)">Series MVP {mvp.player.name} · {mvp.value_label}</span>}
            </div>
        </div>
    );
}

const isOut = (winner: string | null, key: string) => winner !== null && winner !== key;

/** "Best of 5 · Game 3" */
function progressLabel(step: ReplayStep, series: SimSeriesLine[]): string {
    const length = seriesLength(series);
    const format = length === null ? null : length === 1 ? 'One game' : `Best of ${length}`;
    return [format, stepLabel(step, series)].filter(Boolean).join(' · ');
}

function stepLabel(step: ReplayStep, series: SimSeriesLine[]): string {
    if (step.kind === 'result') return series.every(line => line.winner) ? 'Final' : `Through game ${step.game}`;
    if (step.kind === 'game') return `Game ${step.game}`;
    return step.game > 0 ? `Picking up after game ${step.game}` : series.length === 1 ? 'The matchup' : `${series.length} series`;
}
