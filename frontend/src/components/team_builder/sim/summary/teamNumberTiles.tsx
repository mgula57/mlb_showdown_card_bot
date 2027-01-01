import type { SeasonSimSummary, SimGameLine, SimTeamSeason } from '../../../../api/sim';
import { formatSlashlineValue } from '../../../../functions/formatters';
import { groupGamesByMonth } from '../simMonths';
import { computePtsEfficiency } from '../simStandings';
import { NumberTile } from './NumberTile';
import type { SummaryTile } from './SummaryTileGrid';

function efficiencyNote(ptsPlus: number | null): string {
    if (ptsPlus == null) return 'No points to compare';
    if (ptsPlus === 100) return 'PTS+. Average wins per point';
    return `PTS+. ${Math.abs(ptsPlus - 100)}% ${ptsPlus > 100 ? 'more' : 'fewer'} wins per point than average`;
}

/** One number each on a team's season: value, best month, streaks and one-run games. */
export function teamNumberTiles(summary: SeasonSimSummary, team: SimTeamSeason, games: SimGameLine[]): SummaryTile[] {
    const ptsPlus = computePtsEfficiency(summary, team);
    const months = groupGamesByMonth(games);
    const month = months.length > 0 ? months.reduce((best, other) => (other.winPct > best.winPct ? other : best)) : null;
    const oneRun = games.filter(game => Math.abs(game.runs_scored - game.runs_allowed) === 1);
    const oneRunWins = oneRun.filter(game => game.is_win).length;

    const tile = (id: string, title: string, value: string, note: string, info?: string): SummaryTile => (
        { id, title, width: 3, content: <NumberTile title={title} value={value} note={note} info={info} /> }
    );
    return [
        tile('value', 'Value for Points', ptsPlus != null ? String(ptsPlus) : '—', efficiencyNote(ptsPlus),
            'Wins per roster point, indexed to the league average that season (100 = average, like OPS+/wRC+). Higher means the points were spent more wisely.'),
        tile('best_month', 'Best Month', month ? `${month.wins}-${month.losses}` : '—', month?.label ?? 'No games played'),
        tile('streaks', 'Longest Win Streak', String(team.longest_win_streak), `Longest losing streak was ${team.longest_losing_streak}`),
        tile('one_run', 'One-Run Games', oneRun.length > 0 ? `${oneRunWins}-${oneRun.length - oneRunWins}` : '—',
            oneRun.length > 0 ? `${formatSlashlineValue(oneRunWins / oneRun.length)} when it was close` : 'None this season'),
    ];
}
