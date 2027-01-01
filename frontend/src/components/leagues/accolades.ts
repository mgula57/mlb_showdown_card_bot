import type { LeagueAllTimeTeam } from '../../api/leagues';

/** What a manager has won with a team. Seasons are by number, oldest first. */
export type Accolades = {
    titles: number[];
    /** Made the final and lost it. */
    finalsLost: number[];
    divisionTitles: number;
    playoffTrips: number;
    /** The team's place by all-time record, whoever ran it. */
    rank: number;
};

/** A team's accolades from the seasons finished by `throughSeason`, which leaves out one whose result can't be shown yet.
 *  Only seasons `userId` ran it count, so nobody inherits trophies with a team. Null before its first. */
export function accoladesOf(standings: LeagueAllTimeTeam[], slotId: string, userId: string | null, throughSeason: number): Accolades | null {
    const finished = (team: LeagueAllTimeTeam) => team.seasons.filter(season => season.status === 'complete' && season.season_number <= throughSeason);
    const ranked = standings
        .map(team => {
            const seasons = finished(team);
            const wins = seasons.reduce((sum, season) => sum + season.wins, 0);
            const losses = seasons.reduce((sum, season) => sum + season.losses, 0);
            return { team, wins, pct: wins / Math.max(wins + losses, 1), seasons };
        })
        .filter(({ seasons }) => seasons.length > 0)
        .sort((a, b) => b.pct - a.pct || b.wins - a.wins);
    const index = ranked.findIndex(({ team }) => team.slot_id === slotId);
    if (index < 0) return null;
    const mine = ranked[index].seasons.filter(season => season.user_id === userId);
    const endedIn = (finish: 'CHAMPION' | 'WS') => mine.filter(season => season.finish === finish).map(season => season.season_number);
    return {
        titles: endedIn('CHAMPION'),
        finalsLost: endedIn('WS'),
        divisionTitles: mine.filter(season => season.is_division_winner).length,
        playoffTrips: mine.filter(season => season.playoff_seed !== null).length,
        rank: index + 1,
    };
}
