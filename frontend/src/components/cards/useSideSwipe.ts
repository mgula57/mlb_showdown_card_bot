/**
 * @fileoverview Sideways drag on an element to page between two views (e.g. a two-way CardItem's
 * hitting and pitching sides). Touch uses native touch events; trackpads use horizontal wheel events.
 * While a drag is under way, `dragOffset` follows it so the caller can slide the views live.
 *
 * Both give way to scrolling. A gesture that starts vertical, or sideways where an element around
 * the target can still scroll that way (a CarouselRow, an overflowing row), is left to scroll for
 * its whole duration, so momentum past a carousel's end never flips the tiles it lands on.
 */

import { useEffect, useRef, useState } from 'react';

/** The way the content is pushed: the finger (or two fingers on a trackpad) moves left or right */
export type SwipeDirection = 'left' | 'right';

/** The shortest drag that can page */
const SWIPE_MIN_PX = 40;
/** A drag this share of the area's width pages however slow it is (shorter drags snap back) */
const SWIPE_PAGE_FRACTION = 0.25;
/** A touch released this soon after it started pages once it passes SWIPE_MIN_PX (a flick) */
const TOUCH_FLICK_MS = 250;
/** A touch picks its axis once it moves this far: under the browser's own scroll slop, so a
 *  sideways drag can still cancel the scroll */
const TOUCH_AXIS_SLOP_PX = 6;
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
 * Sideways drag paging for one element.
 *
 * @param onSwipe Called once per drag that pages, with its direction. Pass undefined to turn swiping off.
 * @returns `ref` for the drag area; `dragOffset`, the px the content should follow the drag by
 *   (positive = right), or null when no drag is under way (animate to rest); `rootHandlers` for
 *   the clickable element around it, and `consumeSwipe()` for its click handler: true (and the
 *   click should be skipped) when the click is the tail end of a drag.
 */
export function useSideSwipe<T extends HTMLElement>(onSwipe?: (direction: SwipeDirection) => void) {
    const ref = useRef<T>(null);
    const onSwipeRef = useRef(onSwipe);
    useEffect(() => { onSwipeRef.current = onSwipe; });
    const isEnabled = !!onSwipe;

    const [dragOffset, setDragOffset] = useState<number | null>(null);
    const didSwipeRef = useRef(false);

    // Native listeners: React registers wheel and touchmove handlers as passive, and a drag has to
    // preventDefault (to stop the page scrolling, and the trackpad's back/forward gesture)
    useEffect(() => {
        const el = ref.current;
        if (!el || !isEnabled) return;
        const pageDistance = () => Math.max(SWIPE_MIN_PX, el.clientWidth * SWIPE_PAGE_FRACTION);
        const page = (pushedBy: number) => onSwipeRef.current?.(pushedBy < 0 ? 'left' : 'right');

        // TRACKPAD: follows the fingers until the gesture travels a page, then pages once
        let wheelMode: 'drag' | 'other' | null = null;
        let travel = 0;
        let hasPaged = false;
        let idleTimer: ReturnType<typeof setTimeout> | undefined;
        const endWheelGesture = () => {
            if (wheelMode === 'drag' && !hasPaged) setDragOffset(null);
            wheelMode = null; travel = 0; hasPaged = false;
        };
        const handleWheel = (e: WheelEvent) => {
            clearTimeout(idleTimer);
            idleTimer = setTimeout(endWheelGesture, WHEEL_GESTURE_IDLE_MS);
            if (wheelMode === null) {
                const isHorizontal = Math.abs(e.deltaX) > Math.abs(e.deltaY);
                wheelMode = isHorizontal && !canScrollHorizontally(e.target, e.deltaX) ? 'drag' : 'other';
            }
            if (wheelMode !== 'drag') return;
            e.preventDefault();
            if (hasPaged) return;
            travel += e.deltaX;
            if (Math.abs(travel) < pageDistance()) {
                setDragOffset(-travel);
                return;
            }
            hasPaged = true;
            setDragOffset(null);
            page(-travel);
        };

        // TOUCH: follows the finger; on release, pages past a page's distance or on a flick
        let touch: { x: number; y: number; time: number; target: EventTarget | null; axis: 'drag' | 'other' | null } | null = null;
        const endTouch = () => {
            if (touch?.axis === 'drag') setDragOffset(null);
            touch = null;
        };
        const handleTouchStart = (e: TouchEvent) => {
            endTouch();
            if (e.touches.length !== 1) return;
            const { clientX, clientY } = e.touches[0];
            touch = { x: clientX, y: clientY, time: e.timeStamp, target: e.target, axis: null };
        };
        const handleTouchMove = (e: TouchEvent) => {
            if (!touch) return;
            if (e.touches.length !== 1) { endTouch(); return; } // a second finger: pinch zoom
            const dx = e.touches[0].clientX - touch.x;
            const dy = e.touches[0].clientY - touch.y;
            if (touch.axis === null) {
                if (Math.max(Math.abs(dx), Math.abs(dy)) < TOUCH_AXIS_SLOP_PX) return;
                touch.axis = Math.abs(dx) > Math.abs(dy) && !canScrollHorizontally(touch.target, -dx) ? 'drag' : 'other';
                if (touch.axis === 'drag') didSwipeRef.current = true;
            }
            if (touch.axis !== 'drag') return;
            // Too late to stop the browser scrolling: let it have the gesture
            if (!e.cancelable) { endTouch(); return; }
            e.preventDefault();
            setDragOffset(dx);
        };
        const handleTouchEnd = (e: TouchEvent) => {
            const start = touch;
            endTouch();
            if (start?.axis !== 'drag') return;
            const dx = e.changedTouches[0].clientX - start.x;
            const isFlick = e.timeStamp - start.time < TOUCH_FLICK_MS && Math.abs(dx) >= SWIPE_MIN_PX;
            if (isFlick || Math.abs(dx) >= pageDistance()) page(dx);
        };

        el.addEventListener('wheel', handleWheel, { passive: false });
        el.addEventListener('touchstart', handleTouchStart, { passive: true });
        el.addEventListener('touchmove', handleTouchMove, { passive: false });
        el.addEventListener('touchend', handleTouchEnd);
        el.addEventListener('touchcancel', endTouch);
        return () => {
            clearTimeout(idleTimer);
            el.removeEventListener('wheel', handleWheel);
            el.removeEventListener('touchstart', handleTouchStart);
            el.removeEventListener('touchmove', handleTouchMove);
            el.removeEventListener('touchend', handleTouchEnd);
            el.removeEventListener('touchcancel', endTouch);
        };
    }, [isEnabled]);

    // A drag may or may not end in a click, so the flag clears on the next press anywhere on the root.
    // Mouse drags are never tracked: they select text, and the click opens the card.
    const rootHandlers = {
        onPointerDownCapture: () => { didSwipeRef.current = false; },
    };

    const consumeSwipe = (): boolean => {
        const didSwipe = didSwipeRef.current;
        didSwipeRef.current = false;
        return didSwipe;
    };

    return { ref, dragOffset, rootHandlers, consumeSwipe };
}
