import { useEffect, useRef, useState } from 'react';
import { fetchCardPoolSize, type CardPoolPayload, type CardPoolSize } from '../api/leagues';

// LONG ENOUGH TO TYPE A YEAR OR CLICK THROUGH A FEW SETS
const SETTLE_MS = 500;

/**
 * The size of the card pool the rules being set make, counted again once they stop changing. `payload` is null
 * while there's nothing to count (no editions picked, or rules that don't work yet).
 */
export function useCardPoolSize(token: string, payload: CardPoolPayload | null, leagueId?: string) {
    // How games are simmed doesn't change which cards there are
    const key = payload && JSON.stringify({ ...payload, settings: { ...payload.settings, game_rules: undefined } });
    const [result, setResult] = useState<{ key: string; size: CardPoolSize | null } | null>(null);
    const tokenRef = useRef(token);
    useEffect(() => {
        tokenRef.current = token;
    });

    useEffect(() => {
        if (!key) return;
        let isStale = false;
        const timer = window.setTimeout(() => {
            fetchCardPoolSize(tokenRef.current, JSON.parse(key), leagueId)
                .then(size => { if (!isStale) setResult({ key, size }); })
                .catch(() => { if (!isStale) setResult({ key, size: null }); });
        }, SETTLE_MS);
        return () => {
            isStale = true;
            window.clearTimeout(timer);
        };
    }, [key, leagueId]);

    const isCounting = !!key && result?.key !== key;
    return {
        /** The last count, which stays up while the next one loads. */
        size: key ? result?.size ?? null : null,
        isCounting,
        hasFailed: !!key && !isCounting && !result?.size,
        problem: isCounting || !key ? null : result?.size?.problem ?? null,
    };
}
