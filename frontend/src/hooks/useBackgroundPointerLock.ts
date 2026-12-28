import { useEffect } from 'react';

// Shared across every overlay so nested ones only apply/release the lock once, in any order.
let lockCount = 0;
let prevPointerEvents = '';

/**
 * Makes the page behind an overlay untappable while `active` is true. The overlay itself must set
 * `pointer-events: auto`.
 *
 * Locks the app root rather than `<body>`: `pointer-events` is inherited, so locking the body also
 * disables everything portaled to it (`MultiSelect`, `CustomSelect` menus). Taps on an open menu
 * then fall through to whatever is beneath it, which counts as a press outside and closes the menu
 * without selecting anything.
 */
export function useBackgroundPointerLock(active: boolean) {
    useEffect(() => {
        const root = document.getElementById('root');
        if (!active || !root) return;
        lockCount += 1;
        if (lockCount === 1) {
            prevPointerEvents = root.style.pointerEvents;
            root.style.pointerEvents = 'none';
        }
        return () => {
            lockCount -= 1;
            if (lockCount === 0) root.style.pointerEvents = prevPointerEvents;
        };
    }, [active]);
}
