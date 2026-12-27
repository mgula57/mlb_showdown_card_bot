import { useEffect, useRef } from 'react';
import { resumeDraft, type DraftPayload } from '../api/leagues';
import { usePageVisible } from './usePageVisible';

// WELL PAST A NORMAL PICK, WHICH TAKES A FRACTION OF A SECOND
const STALLED_AFTER_MS = 10000;

/**
 * Restarts a draft stuck on a CPU team. CPU picks are made inside the request before them, so one
 * that fails partway leaves the CPU on the clock with nobody able to pick for it. When the same CPU
 * pick stays up too long, this asks the server to carry on, and keeps asking until it moves.
 */
export function useResumeStalledDraft(token: string, leagueId: string, seasonNumber: number, stalledPick: number | null, onResumed: (data: DraftPayload) => void) {
    const isPageVisible = usePageVisible();
    // Read when the timer fires, so a new token or callback doesn't restart the wait
    const latest = useRef({ token, onResumed });
    useEffect(() => {
        latest.current = { token, onResumed };
    });

    useEffect(() => {
        if (stalledPick === null || !isPageVisible) return;
        let cancelled = false;
        const timer = window.setInterval(() => {
            resumeDraft(latest.current.token, leagueId, seasonNumber)
                .then(data => { if (!cancelled) latest.current.onResumed(data); })
                .catch(() => { /* Tried again on the next tick */ });
        }, STALLED_AFTER_MS);
        return () => {
            cancelled = true;
            window.clearInterval(timer);
        };
    }, [leagueId, seasonNumber, stalledPick, isPageVisible]);
}
