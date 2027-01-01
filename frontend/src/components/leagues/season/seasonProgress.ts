import type { LeagueSeason, LeagueTeam } from '../../../api/leagues';
import type { SeasonSimSummary, SimTeamRecord } from '../../../api/sim';
import { ordinal } from '../../../functions/formatters';
import { missedPostseason, type PostseasonOut } from '../../team_builder/sim/postseasonReplay';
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
export function postseasonRun(summary: Summary, teamKey: string): { label: string; isOut: boolean } | null {
    const series = (summary?.postseason ?? [])
        .filter(line => line.home_team === teamKey || line.away_team === teamKey)
        .sort((a, b) => ROUND_ORDER.indexOf(a.round) - ROUND_ORDER.indexOf(b.round))
        .at(-1);
    if (!series) return null;
    const isHome = series.home_team === teamKey;
    const opponent = isHome ? series.away_team : series.home_team;
    const [won, lost] = isHome ? [series.home_team_wins, series.away_team_wins] : [series.away_team_wins, series.home_team_wins];
    const round = roundLabel(series.round, series.league);
    if (series.winner === teamKey) return { label: `Won the ${round}`, isOut: false };
    if (series.winner) return { label: `Lost the ${round} to ${opponent}`, isOut: true };
    const score = won === lost ? (won === 0 ? 'up next' : `tied ${won}-${lost}`) : `${won > lost ? 'up' : 'down'} ${won}-${lost}`;
    return { label: `${round} vs ${opponent}, ${score}`, isOut: false };
}

export type TeamPlace = {
    /** "2nd in NL EAST · 3 GB", or how its postseason is going once it has a series. */
    detail: string;
    /** How its season ended, if it has. */
    out?: PostseasonOut;
};

/** Where a team stands. Null before any games, and for the champion, who's announced elsewhere. */
export function teamPlace(season: LeagueSeason | null, team: LeagueTeam): TeamPlace | null {
    const standing = teamStanding(season?.summary, team.abbreviation);
    if (!season || !standing || season.champion_team_id === team.team_id) return null;
    const { record, rank, division } = standing;
    const isRegular = season.status === 'regular';
    const run = isRegular ? null : postseasonRun(season.summary, team.abbreviation);
    if (run) return run.isOut ? { detail: run.label, out: 'eliminated' } : { detail: run.label };
    const place = `${ordinal(rank)} in ${division === 'Standings' ? 'the standings' : division}`;
    if (isRegular) return { detail: record.games_back ? `${place} · ${record.games_back} GB` : place };
    return missedPostseason(season.summary, team.abbreviation) ? { detail: place, out: 'missed' } : { detail: place };
}
