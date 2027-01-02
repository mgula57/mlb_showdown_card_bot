import type { SeasonSimSummary, SimGameLine } from '../../../api/sim';
import { buildGames } from '../../team_builder/sim/simClubSeason';
import { allRecords } from './leagueRace';

/** Games that count as a team's recent form, and how far back its movement is measured. */
export const RECENT_GAMES = 10;
/** Before this many games, where a team ranked 10 games ago says nothing. */
const MIN_GAMES_TO_MOVE = RECENT_GAMES * 2;

/** Recent form stays small: 10 games swing far more than a season's record does. */
const WEIGHTS = { record: 0.45, runs: 0.45, recent: 0.1 };
/** The usual exponent for turning runs into an expected win %. */
const PYTHAGOREAN_EXPONENT = 1.83;

export type PowerRanking = {
    teamKey: string;
    rank: number;
    /** Places gained in the last 10 games, negative for lost. Null too early in a season. */
    moved: number | null;
    runDiff: number;
    recent: SimGameLine[];
};

const winPct = (games: SimGameLine[]) => (games.length > 0 ? games.filter(game => game.is_win).length / games.length : 0);
const sum = (games: SimGameLine[], key: 'runs_scored' | 'runs_allowed') => games.reduce((total, game) => total + game[key], 0);

function expectedWinPct(games: SimGameLine[]): number {
    const scored = sum(games, 'runs_scored') ** PYTHAGOREAN_EXPONENT;
    const allowed = sum(games, 'runs_allowed') ** PYTHAGOREAN_EXPONENT;
    return scored + allowed > 0 ? scored / (scored + allowed) : 0;
}

const score = (games: SimGameLine[]) =>
    WEIGHTS.record * winPct(games) + WEIGHTS.runs * expectedWinPct(games) + WEIGHTS.recent * winPct(games.slice(-RECENT_GAMES));

/** Team keys, strongest first. Level teams stay in the standings' order. */
const order = (teams: { key: string; games: SimGameLine[] }[]) =>
    teams.map(({ key, games }) => ({ key, score: score(games) })).sort((a, b) => b.score - a.score).map(({ key }) => key);

/** Every team by how well it's playing, not just its record: wins and runs evenly, and a little for its last 10. */
export function powerRankings(summary: SeasonSimSummary): PowerRanking[] {
    const teams = allRecords(summary).map(({ name }) => ({ key: name, games: buildGames(summary, name) }));
    const canMove = teams.every(({ games }) => games.length >= MIN_GAMES_TO_MOVE);
    const before = canMove ? order(teams.map(({ key, games }) => ({ key, games: games.slice(0, -RECENT_GAMES) }))) : null;
    const gamesByKey = new Map(teams.map(({ key, games }) => [key, games]));
    return order(teams).map((teamKey, i) => {
        const games = gamesByKey.get(teamKey) ?? [];
        return {
            teamKey, rank: i + 1, moved: before && before.indexOf(teamKey) - i,
            runDiff: sum(games, 'runs_scored') - sum(games, 'runs_allowed'), recent: games.slice(-RECENT_GAMES),
        };
    });
}
