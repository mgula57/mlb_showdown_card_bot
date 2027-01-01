import { useCallback } from 'react';
import { fetchLeagueAllTimeStandings, type LeagueAllTimeTeam, type LeagueSeason, type LeagueState } from '../api/leagues';
import { accoladesOf, type Accolades } from '../components/leagues/accolades';
import { usePolling } from './usePolling';

/** What a seat's manager has won with its team. Null before its first finished season, or while that loads. */
export type AccoladesFor = (slotId: string) => Accolades | null;

/** Every team's accolades, loaded once per finished season. `shown` is the season as far as it can be shown
 *  (`useRevealedSeason`), so a title waits for its replay. */
export function useLeagueAccolades(state: LeagueState | null, shown: LeagueSeason | null, token: string): AccoladesFor {
    const leagueId = state?.league.league_id ?? null;
    const slots = state?.slots;
    const season = state?.season;
    // The last season whose result can be shown
    const lastFinished = season ? season.season_number - (shown?.status === 'complete' ? 0 : 1) : 0;
    // Marking a season as a test, or taking that back, changes what counts
    const testSeasons = state?.seasons.filter(({ is_test }) => is_test).map(({ season_number }) => season_number).join();
    // A nice-to-have: without it, the page just has no accolades
    const { data: standings } = usePolling<LeagueAllTimeTeam[]>(
        () => (leagueId && lastFinished > 0 ? fetchLeagueAllTimeStandings(token, leagueId) : Promise.resolve([])), null, [leagueId, lastFinished, testSeasons],
    );
    return useCallback(slotId => {
        const slot = slots?.find(({ slot_id }) => slot_id === slotId);
        return standings && slot ? accoladesOf(standings, slotId, slot.user_id, lastFinished) : null;
    }, [standings, slots, lastFinished]);
}
