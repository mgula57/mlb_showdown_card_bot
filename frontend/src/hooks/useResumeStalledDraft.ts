import { useEffect, useRef } from 'react';
import { LeagueRequestError, resumeDraft, type DraftPayload } from '../api/leagues';
import { usePageVisible } from './usePageVisible';

// WELL PAST A NORMAL PICK, WHICH TAKES A FRACTION OF A SECOND
const STALLED_AFTER_MS = 10000;

/**
 * Restarts a draft stuck on a CPU team. CPU picks are made inside the request before them, so one
 * that fails partway leaves the CPU on the clock with nobody able to pick for it. When the same CPU
 * pick stays up too long, this asks the server to carry on, and keeps asking until it moves. `onStuck` gets
 * why the server says the picks can't go on, or null once they can.
 */
export function useResumeStalledDraft(token: string, leagueId: string, seasonNumber: number, stalledPick: number | null, onResumed: (data: DraftPayload) => void, onStuck: (reason: string | null) => void) {
    const isPageVisible = usePageVisible();
    // Read when the timer fires, so a new token or callback doesn't restart the wait
    const latest = useRef({ token, onResumed, onStuck });
    useEffect(() => {
        latest.current = { token, onResumed, onStuck };
    });

    useEffect(() => {
        if (stalledPick === null || !isPageVisible) return;
        let cancelled = false;
        const timer = window.setInterval(() => {
            resumeDraft(latest.current.token, leagueId, seasonNumber)
                .then(data => {
                    if (cancelled) return;
                    latest.current.onStuck(null);
                    latest.current.onResumed(data);
                })
                // Anything but a reason from the server (409) is just tried again on the next tick
                .catch(err => { if (!cancelled && err instanceof LeagueRequestError && err.status === 409) latest.current.onStuck(err.message); });
        }, STALLED_AFTER_MS);
        return () => {
            cancelled = true;
            window.clearInterval(timer);
            latest.current.onStuck(null);
        };
    }, [leagueId, seasonNumber, stalledPick, isPageVisible]);
}
