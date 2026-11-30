/**
 * @fileoverview Sideways swipe on an element to page between two views (e.g. a two-way CardItem's
 * hitting and pitching sides). Touch uses pointer events; trackpads use horizontal wheel events.
 *
 * Both give way to scrolling: a touch swipe the browser takes to scroll something arrives as
 * `pointercancel`, and a wheel gesture that starts where an element around the target can still
 * scroll that way (a CarouselRow, an overflowing row) is left to scroll for its whole duration, so
 * momentum past a carousel's end never flips the tiles it lands on.
 */

import { useEffect, useRef } from 'react';

/** The way the content is pushed: the finger (or two fingers on a trackpad) moves left or right */
export type SwipeDirection = 'left' | 'right';

/** Distance a touch or trackpad swipe must travel to count */
const SWIPE_MIN_PX = 40;
/** A touch swipe must be at least this much more horizontal than vertical */
const SWIPE_HORIZONTAL_RATIO = 1.5;
/** A trackpad gesture ends once its wheel events (including momentum) stop for this long */
const WHEEL_GESTURE_IDLE_MS = 200;

/** True when an element from `target` up to the document can still scroll horizontally in the direction of `deltaX` */
const canScrollHorizontally = (target: EventTarget | null, deltaX: number): boolean => {
    for (let el = target instanceof Element ? target : null; el && el !== document.documentElement; el = el.parentElement) {
        if (el.scrollWidth <= el.clientWidth + 1) continue;
        if (!/(auto|scroll)/.test(getComputedStyle(el).overflowX)) continue;
        const canScroll = deltaX > 0 ? el.scrollLeft + el.clientWidth < el.scrollWidth - 1 : el.scrollLeft > 0;
        if (canScroll) return true;
    }
    return false;
};

/**
 * Sideways swipe handling for one element.
 *
 * @param onSwipe Called once per swipe with its direction. Pass undefined to turn swiping off.
 * @returns `ref` and `handlers` for the swipe area; `rootHandlers` for the clickable element around
 *   it, and `consumeSwipe()` for its click handler: true (and the click should be skipped) when the
 *   click is the tail end of a swipe.
 */
export function useSideSwipe<T extends HTMLElement>(onSwipe?: (direction: SwipeDirection) => void) {
    const ref = useRef<T>(null);
    const onSwipeRef = useRef(onSwipe);
    useEffect(() => { onSwipeRef.current = onSwipe; });
    const isEnabled = !!onSwipe;

    const touchStartRef = useRef<{ x: number; y: number } | null>(null);
    const didSwipeRef = useRef(false);

    // TRACKPAD: a native listener, since React registers wheel handlers as passive and the flip has to
    // preventDefault (a two-finger sideways swipe is also the browser's back/forward gesture)
    useEffect(() => {
        const el = ref.current;
        if (!el || !isEnabled) return;
        let mode: 'flip' | 'scroll' | 'ignore' | null = null;
        let travel = 0;
        let hasFlipped = false;
        let idleTimer: ReturnType<typeof setTimeout> | undefined;

        const handleWheel = (e: WheelEvent) => {
            clearTimeout(idleTimer);
            idleTimer = setTimeout(() => { mode = null; travel = 0; hasFlipped = false; }, WHEEL_GESTURE_IDLE_MS);
            if (mode === null) {
                const isHorizontal = Math.abs(e.deltaX) > Math.abs(e.deltaY);
                mode = !isHorizontal ? 'ignore' : canScrollHorizontally(e.target, e.deltaX) ? 'scroll' : 'flip';
            }
            if (mode !== 'flip') return;
            e.preventDefault();
            if (hasFlipped) return;
            travel += e.deltaX;
            if (Math.abs(travel) < SWIPE_MIN_PX) return;
            hasFlipped = true;
            onSwipeRef.current?.(travel > 0 ? 'left' : 'right');
        };

        el.addEventListener('wheel', handleWheel, { passive: false });
        return () => {
            clearTimeout(idleTimer);
            el.removeEventListener('wheel', handleWheel);
        };
    }, [isEnabled]);

    // TOUCH (AND PEN). MOUSE DRAGS ARE LEFT ALONE: THEY SELECT TEXT, AND THE CLICK OPENS THE CARD.
    const handlers = isEnabled ? {
        onPointerDown: (e: React.PointerEvent) => {
            touchStartRef.current = e.pointerType === 'mouse' ? null : { x: e.clientX, y: e.clientY };
        },
        onPointerUp: (e: React.PointerEvent) => {
            const start = touchStartRef.current;
            touchStartRef.current = null;
            if (!start) return;
            const dx = e.clientX - start.x;
            const dy = e.clientY - start.y;
            if (Math.abs(dx) < SWIPE_MIN_PX || Math.abs(dx) < Math.abs(dy) * SWIPE_HORIZONTAL_RATIO) return;
            didSwipeRef.current = true;
            onSwipeRef.current?.(dx < 0 ? 'left' : 'right');
        },
        onPointerCancel: () => { touchStartRef.current = null; },
    } : {};

    // A swipe may or may not end in a click, so the flag clears on the next press anywhere on the root
    const rootHandlers = {
        onPointerDownCapture: () => { didSwipeRef.current = false; },
    };

    const consumeSwipe = (): boolean => {
        const didSwipe = didSwipeRef.current;
        didSwipeRef.current = false;
        return didSwipe;
    };

    return { ref, handlers, rootHandlers, consumeSwipe };
}
