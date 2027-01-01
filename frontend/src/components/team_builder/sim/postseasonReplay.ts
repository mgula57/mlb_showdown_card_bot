import type { SeasonSimSummary, SimPostseasonGameLine, SimSeriesLine } from '../../../api/sim';
import { ROUND_ORDER, roundLabel } from './roundLabel';

/** One round to play back. */
export type ReplayRound = {
    round: string;
    series: SimSeriesLine[];
    /** Games into each series the playback starts, for a round already partly watched. */
    startGame: number;
    /** Games in the longest series so far. */
    lastGame: number;
};

/** What's on screen: a round after `game` games of each series. `result` is the hold once they're all in. */
export type ReplayStep = { roundIndex: number; game: number; kind: 'intro' | 'game' | 'result' };

const gamesOf = (series: SimSeriesLine): SimPostseasonGameLine[] => series.games ?? [];

/** Postseason games played so far. */
export function countPostseasonGames(summary: SeasonSimSummary | null): number {
    return (summary?.postseason ?? []).reduce((sum, series) => sum + gamesOf(series).length, 0);
}

/**
 * The rounds with something to show after the first `fromGame` postseason games. A round's series play side by
 * side, a game each per day, so that count says how far into which round the viewer got. Empty for a
 * tournament, whose rounds aren't a bracket's.
 */
export function buildReplayRounds(summary: SeasonSimSummary, fromGame = 0): ReplayRound[] {
    if (summary.postseason.some(series => !ROUND_ORDER.includes(series.round))) return [];

    const rounds: ReplayRound[] = [];
    let watched = fromGame;
    for (const round of ROUND_ORDER) {
        const series = summary.postseason.filter(line => line.round === round && (gamesOf(line).length > 0 || line.winner));
        if (series.length === 0) continue;
        const lastGame = Math.max(...series.map(line => gamesOf(line).length));
        let startGame = 0;
        while (startGame < lastGame && watched > 0) {
            watched -= series.filter(line => gamesOf(line).length > startGame).length;
            startGame += 1;
        }
        // Games aren't saved on older sims, which go straight to the round's result
        if (startGame < lastGame || (lastGame === 0 && fromGame === 0)) rounds.push({ round, series, startGame, lastGame });
    }
    return rounds;
}

export function buildReplaySteps(rounds: ReplayRound[]): ReplayStep[] {
    return rounds.flatMap(({ startGame, lastGame }, roundIndex) => [
        { roundIndex, game: startGame, kind: 'intro' as const },
        ...Array.from({ length: lastGame - startGame }, (_, i) => ({ roundIndex, game: startGame + i + 1, kind: 'game' as const })),
        { roundIndex, game: lastGame, kind: 'result' as const },
    ]);
}

/** How many games a round's series are the best of. Sims from before that was saved give it away by the wins
 *  a series took. Null when none is decided yet. */
export function seriesLength(series: SimSeriesLine[]): number | null {
    const saved = series.find(line => line.length)?.length;
    if (saved) return saved;
    const decided = series.find(line => line.winner);
    return decided ? Math.max(decided.home_team_wins, decided.away_team_wins) * 2 - 1 : null;
}

/** A series after its first `game` games. */
export function seriesAfter(series: SimSeriesLine, game: number, isRoundOver: boolean) {
    const games = gamesOf(series);
    const played = games.slice(0, game);
    const winsIn = (list: SimPostseasonGameLine[], team: string) => list.filter(line => line.winner === team).length;
    // Wins with no game saved behind them (a real series picked up partway) were there from the start,
    // but on a sim with no games at all they'd give the result away
    const winsFor = (team: string, total: number) => (
        games.length === 0 ? (isRoundOver ? total : 0) : total - winsIn(games.slice(game), team)
    );
    return {
        played,
        homeWins: winsFor(series.home_team, series.home_team_wins),
        awayWins: winsFor(series.away_team, series.away_team_wins),
        winner: isRoundOver || (games.length > 0 && game >= games.length) ? series.winner : null,
    };
}

export type PostseasonOut = 'missed' | 'eliminated';

/** Whether a team went without a seed. Never in a season that hasn't any. */
export function missedPostseason(summary: SeasonSimSummary | null | undefined, teamKey: string): boolean {
    const records = Object.values(summary?.standings.divisions ?? {}).flat();
    const isSeeded = (name: string) => records.some(record => record.name === name && record.playoff_seeding != null);
    return records.some(({ name }) => name === teamKey) && records.some(({ name }) => isSeeded(name)) && !isSeeded(teamKey);
}

/** How a team is doing as of a step in the replay, without giving away what's still to play. Null for the champion. */
export function teamAtStep(summary: SeasonSimSummary, teamKey: string, round: string, step: ReplayStep): { out?: PostseasonOut; detail?: string } | null {
    if (missedPostseason(summary, teamKey)) return { out: 'missed' };
    const now = ROUND_ORDER.indexOf(round);
    for (const series of summary.postseason) {
        const when = ROUND_ORDER.indexOf(series.round);
        if (when > now || (series.home_team !== teamKey && series.away_team !== teamKey)) continue;
        const winner = when < now ? series.winner : seriesAfter(series, step.game, step.kind === 'result').winner;
        if (winner && winner !== teamKey) return { out: 'eliminated', detail: `Lost the ${roundLabel(series.round, series.league)}` };
        if (winner && series.round === 'WS') return null;
    }
    return { detail: 'Still in it' };
}
