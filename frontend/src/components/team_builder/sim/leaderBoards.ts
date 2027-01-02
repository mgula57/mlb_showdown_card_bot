import type { SeasonSimSummary, SimStatLine } from '../../../api/sim';
import { LOWER_IS_BETTER_KEYS } from './simStatColumns';

type BoardSpec = {
    key: string;
    label: string;
    type: 'Hitter' | 'Pitcher';
    /** Needs enough playing time to count. */
    isRate?: boolean;
    /** Only ranks one kind of pitcher, since relievers' averages would crowd out the starters'. */
    role?: 'starter' | 'reliever';
};

export type Leader = { player: SimStatLine; value: number; rank: number };
export type LeaderBoard = BoardSpec & { leaders: Leader[] };
export type LeaderGroup = { label: string; boards: LeaderBoard[] };

/** Kept in step with `_STAT_LEADERS` in `core/simulation/summary.py`. */
const HITTING: BoardSpec[] = [
    { key: 'hr', label: 'Home Runs', type: 'Hitter' },
    { key: 'rbi', label: 'RBI', type: 'Hitter' },
    { key: 'ba', label: 'Batting Average', type: 'Hitter', isRate: true },
    { key: 'ops', label: 'OPS', type: 'Hitter', isRate: true },
    { key: 'sb', label: 'Stolen Bases', type: 'Hitter' },
    { key: 'h', label: 'Hits', type: 'Hitter' },
    { key: 'r', label: 'Runs', type: 'Hitter' },
    { key: '2b', label: 'Doubles', type: 'Hitter' },
    { key: '3b', label: 'Triples', type: 'Hitter' },
    { key: 'bb', label: 'Walks', type: 'Hitter' },
    { key: 'obp', label: 'On-Base Percentage', type: 'Hitter', isRate: true },
    { key: 'wRC+', label: 'wRC+', type: 'Hitter', isRate: true },
];
const PITCHING: BoardSpec[] = [
    { key: 'wins', label: 'Wins', type: 'Pitcher' },
    { key: 'era', label: 'Starter ERA', type: 'Pitcher', isRate: true, role: 'starter' },
    { key: 'era', label: 'Reliever ERA', type: 'Pitcher', isRate: true, role: 'reliever' },
    { key: 'so', label: 'Strikeouts', type: 'Pitcher' },
    { key: 'sv', label: 'Saves', type: 'Pitcher' },
    { key: 'ip', label: 'Innings', type: 'Pitcher' },
    { key: 'whip', label: 'Starter WHIP', type: 'Pitcher', isRate: true, role: 'starter' },
    { key: 'whip', label: 'Reliever WHIP', type: 'Pitcher', isRate: true, role: 'reliever' },
    { key: 'so9', label: 'Starter Strikeouts per 9', type: 'Pitcher', isRate: true, role: 'starter' },
];
/** Only for a league, where there's a manager to hear about it. */
const LOWLIGHTS: BoardSpec[] = [
    { key: 'so', label: 'Strikeouts at the Plate', type: 'Hitter' },
    { key: 'gidp', label: 'Double Plays Hit Into', type: 'Hitter' },
    { key: 'losses', label: 'Losses', type: 'Pitcher' },
    { key: 'bs', label: 'Blown Saves', type: 'Pitcher' },
    { key: 'hr', label: 'Home Runs Allowed', type: 'Pitcher' },
];

export const LEADERS_SHOWN = 5;
const LEADERS_EXPANDED = 10;

/** What an average needs over 162 games, the same bar as the server's top players. */
const FULL_SEASON_MINIMUMS = { pa: 502, starterIp: 120, relieverIp: 45 };
type Minimums = typeof FULL_SEASON_MINIMUMS;

/** The playing time an average needs, for how much of the season the stats cover. */
export function qualifyingMinimums(summary: SeasonSimSummary): Minimums {
    // A sim that picks up a real season only has the real games' stats when they were merged in
    const seeded = summary.real_stats_as_of ? {} : summary.seeded_records ?? {};
    const games = Math.max(0, ...Object.values(summary.standings.divisions).flat().map(({ name, wins, losses }) => {
        const [seededWins, seededLosses] = seeded[name] ?? [0, 0];
        return wins + losses - seededWins - seededLosses;
    }));
    const scaled = (fullSeason: number) => Math.round(fullSeason * games / 162);
    return { pa: scaled(FULL_SEASON_MINIMUMS.pa), starterIp: scaled(FULL_SEASON_MINIMUMS.starterIp), relieverIp: scaled(FULL_SEASON_MINIMUMS.relieverIp) };
}

function rankBoard(spec: BoardSpec, players: SimStatLine[], depth: number, minimums: Minimums): LeaderBoard {
    const { key, type, isRate, role } = spec;
    const sign = LOWER_IS_BETTER_KEYS.has(key) ? 1 : -1;
    const volumeKey = type === 'Hitter' ? 'pa' : 'ip';
    const minimum = type === 'Hitter' ? minimums.pa : role === 'reliever' ? minimums.relieverIp : minimums.starterIp;
    const ranked = players
        .filter(({ player_type, position, stats }) => player_type === type && stats[key] !== undefined
            && (!role || (position === 'STARTER') === (role === 'starter'))
            && (isRate ? stats[volumeKey] > 0 && stats[volumeKey] >= minimum : stats[key] > 0))
        .map(player => ({ player, value: player.stats[key] }))
        .sort((a, b) => sign * (a.value - b.value))
        .slice(0, depth);
    // Level players share a rank
    return { ...spec, leaders: ranked.map(leader => ({ ...leader, rank: ranked.findIndex(other => other.value === leader.value) + 1 })) };
}

/** The league's best in each stat. Empty for a takeover run saved before it kept the rest of the league's. */
export function leaderGroups(summary: SeasonSimSummary, isLeague: boolean): LeaderGroup[] {
    const hasEveryone = (summary.season_games?.length ?? 0) > 0;
    const players = hasEveryone ? summary.players : summary.stat_leaders ?? [];
    // A takeover run only has each stat's top five, so the ones after would be wrong
    const depth = hasEveryone ? LEADERS_EXPANDED : LEADERS_SHOWN;
    const minimums = qualifyingMinimums(summary);
    return [
        { label: 'Hitting', specs: HITTING },
        { label: 'Pitching', specs: PITCHING },
        ...(isLeague ? [{ label: 'Lowlights', specs: LOWLIGHTS }] : []),
    ].map(({ label, specs }) => ({
        label, boards: specs.map(spec => rankBoard(spec, players, depth, minimums)).filter(board => board.leaders.length > 0),
    })).filter(group => group.boards.length > 0);
}
