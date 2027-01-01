import { useCallback, useEffect, useMemo, useState } from 'react';
import type { LeagueSeason } from '../api/leagues';
import { countPostseasonGames } from '../components/team_builder/sim/postseasonReplay';

const storageKey = (seasonId: string) => `leagues.postseasonWatched.${seasonId}`;

function readWatched(seasonId: string): number | null {
    try {
        const saved = localStorage.getItem(storageKey(seasonId));
        return saved === null ? null : Number(saved) || 0;
    } catch {
        return null;
    }
}

function saveWatched(seasonId: string, games: number) {
    try { localStorage.setItem(storageKey(seasonId), String(games)); } catch { /* storage unavailable */ }
}

/** A league's postseason games this device hasn't played back, once my own teams' recaps are done with (`recapDay`).
 *  Null when there's nothing new. `revealedDay` is `recapDay` held back until the replay closes too.
 *
 *  The first time a season opens here, only someone the server says is behind gets a replay. Anyone else has
 *  seen it elsewhere, or is looking in on a league already under way. */
export function usePostseasonReplay(season: LeagueSeason | null, recapDay: number, isBehind: boolean) {
    const seasonId = season?.season_id;
    const lastDay = season?.last_day ?? 0;
    const total = countPostseasonGames(season?.summary ?? null);

    // Only as the season first loads: what's played after that is new
    // eslint-disable-next-line react-hooks/exhaustive-deps
    const initial = useMemo(() => (seasonId ? readWatched(seasonId) ?? (isBehind ? 0 : total) : 0), [seasonId]);
    const [closedAt, setClosedAt] = useState<{ seasonId: string; games: number } | null>(null);
    const watched = closedAt && closedAt.seasonId === seasonId ? closedAt.games : initial;

    useEffect(() => {
        if (seasonId) saveWatched(seasonId, watched);
    }, [seasonId, watched]);

    const close = useCallback(() => {
        if (seasonId) setClosedAt({ seasonId, games: total });
    }, [seasonId, total]);

    const isWaiting = total > watched;
    const replay = season?.summary && isWaiting && lastDay <= recapDay ? { summary: season.summary, fromGame: watched } : null;
    // Never past the games loaded here, so a view that hears of new ones first waits for their replay
    const revealedDay = Math.min(recapDay, isWaiting ? lastDay - 1 : lastDay);

    return { replay, close, revealedDay };
}
