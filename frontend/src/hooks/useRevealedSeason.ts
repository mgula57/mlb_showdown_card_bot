import { useState } from 'react';
import type { LeagueSeason } from '../api/leagues';

/** A league season as far as it can be shown without spoiling a replay (`useLeagueRecaps`). While results past
 *  `revealedDay` wait, `shown` stays as it last was, or null on a page just opened. */
export function useRevealedSeason(season: LeagueSeason | null, revealedDay: number) {
    const [lastRevealed, setLastRevealed] = useState<LeagueSeason | null>(null);
    const hidesResults = !!season && season.last_day > revealedDay;
    if (season && !hidesResults && lastRevealed !== season) setLastRevealed(season);
    const shown = !hidesResults ? season : lastRevealed?.season_id === season.season_id ? lastRevealed : null;
    return { shown, hidesResults };
}
