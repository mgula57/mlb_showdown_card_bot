import { useCallback, useEffect, useState } from 'react';
import { fetchSeasonRecaps, markRecapsSeen, type LeagueRecap, type LeagueState } from '../api/leagues';

/** The replays waiting for me in a league: what each of my teams did in the games simmed since I last watched.
 *  `recaps` is null when there's nothing to show. `markSeen` can be called any number of times.
 *
 *  `revealedDay` is the last day of the current season whose results can be on screen without spoiling a replay.
 *  It's behind the season's `last_day` from when games are simmed until the replay closes, or turns out not to be
 *  needed. No limit for someone without a team. `isBehind` is whether the server has games I haven't watched. */
export function useLeagueRecaps(state: LeagueState | null, token: string) {
    const [recaps, setRecaps] = useState<LeagueRecap[] | null>(null);
    // As far as there's nothing left to replay, whatever the server last heard I'd watched
    const [settled, setSettled] = useState<{ seasonNumber: number; day: number } | null>(null);

    const leagueId = state?.league.league_id;
    const seasonNumber = state?.season?.season_number ?? 0;
    const lastDay = state?.season?.last_day ?? 0;
    const isRunning = state?.season?.job_status === 'running';
    const watchedDay = state ? watchedThrough(state, seasonNumber) : 0;
    const isBehind = watchedDay < lastDay;
    const revealedDay = settled?.seasonNumber === seasonNumber ? Math.max(watchedDay, settled.day) : watchedDay;

    useEffect(() => {
        if (!leagueId || !isBehind || isRunning) return;
        let cancelled = false;
        const settle = () => setSettled({ seasonNumber, day: lastDay });
        fetchSeasonRecaps(token, leagueId, seasonNumber)
            .then(waiting => {
                if (cancelled) return;
                if (waiting.length > 0) setRecaps(waiting);
                else settle();
            })
            // A nice-to-have: without it, the results just show
            .catch(() => { if (!cancelled) settle(); });
        return () => { cancelled = true; };
        // The token renews hourly, which is no reason to load these again
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [leagueId, seasonNumber, lastDay, isBehind, isRunning]);

    const markSeen = useCallback(() => {
        const [first] = recaps ?? [];
        if (first && leagueId) markRecapsSeen(token, leagueId, first.season_number, first.through_day).catch(() => {});
    }, [recaps, leagueId, token]);

    const close = useCallback(() => {
        markSeen();
        const [first] = recaps ?? [];
        if (first) setSettled({ seasonNumber: first.season_number, day: first.through_day });
        setRecaps(null);
    }, [markSeen, recaps]);

    return { recaps, markSeen, close, revealedDay, isBehind };
}

/** The last day of a season I've watched with every team of mine. */
function watchedThrough({ slots, my_slot_ids: mySlotIds }: LeagueState, seasonNumber: number): number {
    const days = slots.filter(slot => mySlotIds.includes(slot.slot_id)).map(slot => (
        slot.recap_season > seasonNumber ? Infinity : slot.recap_season === seasonNumber ? slot.recap_day : 0
    ));
    return Math.min(Infinity, ...days);
}
