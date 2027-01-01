import type { SimStatLine } from '../../../../api/sim';

/** Share of the busiest teammate's PA or IP it takes to count, so a hot week off the bench doesn't lead. The
 *  pitchers' is lower to let relievers in. */
const MIN_PA_SHARE = 0.5;
const MIN_IP_SHARE = 0.25;

function regulars(players: SimStatLine[], type: 'Hitter' | 'Pitcher'): SimStatLine[] {
    const [statKey, volumeKey, minShare] = type === 'Hitter' ? ['ops', 'pa', MIN_PA_SHARE] as const : ['era', 'ip', MIN_IP_SHARE] as const;
    const pool = players.filter(player => player.player_type === type && player.stats[statKey] !== undefined);
    const most = Math.max(0, ...pool.map(player => player.stats[volumeKey] ?? 0));
    const sign = type === 'Hitter' ? -1 : 1;
    return pool
        .filter(player => (player.stats[volumeKey] ?? 0) > 0 && player.stats[volumeKey] >= most * minShare)
        .sort((a, b) => sign * (a.stats[statKey] - b.stats[statKey]));
}

/** Hitters who played enough, best OPS first. */
export const regularHitters = (players: SimStatLine[]) => regulars(players, 'Hitter');
/** Pitchers who threw enough, best ERA first. */
export const regularPitchers = (players: SimStatLine[]) => regulars(players, 'Pitcher');

/** Who played furthest above and below his price, by where he ranks in performance against where he ranks in points.
 *  Takes players best first. Null for too few to rank. */
export function valueExtremes(ranked: SimStatLine[]): { best: SimStatLine; worst: SimStatLine } | null {
    if (ranked.length < 3) return null;
    const byPoints = [...ranked].sort((a, b) => b.points - a.points);
    const scored = ranked.map((player, rank) => ({ player, gain: byPoints.indexOf(player) - rank })).sort((a, b) => b.gain - a.gain);
    const [best, worst] = [scored[0], scored[scored.length - 1]];
    return best.gain > 0 && worst.gain < 0 ? { best: best.player, worst: worst.player } : null;
}
