/**
 * @fileoverview Whether one of the current update's What's New callouts should show.
 * Each callout (`id`: a screen, or "home") is remembered per version in localStorage, and none
 * show once `WHATS_NEW_UNTIL` passes.
 */
import { useCallback, useState } from 'react';
import { WHATS_NEW_UNTIL, WHATS_NEW_VERSION } from '../components/shared/whatsNew';

const isWhatsNewActive = (): boolean => Date.now() < WHATS_NEW_UNTIL.getTime();

const storageKey = (id: string) => `whatsNew_${id}_v${WHATS_NEW_VERSION}_dismissed`;

const hasSeen = (id: string): boolean => {
    try { return localStorage.getItem(storageKey(id)) === 'true'; } catch { return false; }
};

/**
 * `isOpen` is decided once, on mount. `markSeen` records the callout without closing it (so a
 * one-time modal won't come back on the next visit), and `dismiss` records it and closes it.
 */
export function useWhatsNew(id: string, { enabled = true }: { enabled?: boolean } = {}) {
    const [isOpen, setIsOpen] = useState(() => enabled && isWhatsNewActive() && !hasSeen(id));

    const markSeen = useCallback(() => {
        try { localStorage.setItem(storageKey(id), 'true'); } catch { /* storage unavailable — shows again next visit */ }
    }, [id]);

    const dismiss = useCallback(() => {
        markSeen();
        setIsOpen(false);
    }, [markSeen]);

    return { isOpen, markSeen, dismiss };
}
