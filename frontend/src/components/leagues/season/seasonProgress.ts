import type { LeagueSeason, LeagueTeam } from '../../../api/leagues';
import type { SeasonSimSummary, SimTeamRecord } from '../../../api/sim';
import { ordinal } from '../../../functions/formatters';
import { ROUND_ORDER, roundLabel } from '../../team_builder/sim/roundLabel';

type Summary = SeasonSimSummary | null | undefined;

/** How many regular-season games have been played, by the team that's played the most. */
export function gamesPlayed(summary: Summary): number {
    const records = Object.values(summary?.standings.divisions ?? {}).flat();
    return Math.max(0, ...records.map(record => record.wins + record.losses));
}

export type TeamStanding = { record: SimTeamRecord; division: string; rank: number };

/** A team's record and its place in its division, or in the one table of a league without any. */
export function teamStanding(summary: Summary, teamKey: string): TeamStanding | null {
    const divisions = Object.entries(summary?.standings.divisions ?? {});
    for (const [division, records] of divisions) {
        const index = records.findIndex(record => record.name === teamKey);
        if (index >= 0) return { record: records[index], division: divisions.length > 1 ? division : 'Standings', rank: index + 1 };
    }
    return null;
}

/** Where a team's postseason stands, by its latest series: "ALCS vs BOS, up 2-1" or "Lost the ALCS to BOS".
 *  Null for a team with no series, which may just have a bye. */
export function postseasonRun(summary: Summary, teamKey: string): string | null {
    const series = (summary?.postseason ?? [])
        .filter(line => line.home_team === teamKey || line.away_team === teamKey)
        .sort((a, b) => ROUND_ORDER.indexOf(a.round) - ROUND_ORDER.indexOf(b.round))
        .at(-1);
    if (!series) return null;
    const isHome = series.home_team === teamKey;
    const opponent = isHome ? series.away_team : series.home_team;
    const [won, lost] = isHome ? [series.home_team_wins, series.away_team_wins] : [series.away_team_wins, series.home_team_wins];
    const round = roundLabel(series.round, series.league);
    if (series.winner) return series.winner === teamKey ? `Won the ${round}` : `Lost the ${round} to ${opponent}`;
    const score = won === lost ? (won === 0 ? 'up next' : `tied ${won}-${lost}`) : `${won > lost ? 'up' : 'down'} ${won}-${lost}`;
    return `${round} vs ${opponent}, ${score}`;
}

/** Where a team stands: "2nd in NL EAST · 3 GB", then how its postseason is going once it has a series. Null before
 *  any games, and for the champion, who's announced elsewhere. */
export function teamPlace(season: LeagueSeason | null, team: LeagueTeam): string | null {
    const standing = teamStanding(season?.summary, team.abbreviation);
    if (!season || !standing || season.champion_team_id === team.team_id) return null;
    const { record, rank, division } = standing;
    const run = season.status === 'regular' ? null : postseasonRun(season.summary, team.abbreviation);
    if (run) return run;
    const gamesBack = season.status === 'regular' && record.games_back ? ` · ${record.games_back} GB` : '';
    return `${ordinal(rank)} in ${division === 'Standings' ? 'the standings' : division}${gamesBack}`;
}
