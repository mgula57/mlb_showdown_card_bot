/**
 * @fileoverview The board's "look here" frame: corner brackets just outside whatever matters right
 * now. `GameStage` works out one `BoardFocus` at a time and hands it down; whatever has the focus
 * mounts a `FocusAnchor`, and the board's single `FocusFrame` glides to it, so the eye is carried
 * from one spot to the next. Brackets rather than an outline, since the matchup cards already carry
 * a team ring and an advantage ring. See "Game board" in DESIGN.md.
 */
import { useLayoutEffect, useRef } from "react";

import { usePrefersReducedMotion } from "../../hooks/usePrefersReducedMotion";

/** What the board's one frame is on:
 *  - `pitch` / `swing`: that roll's die on the field, to tap or in the air (with `isWaiting`,
 *    whoever is about to roll it, since the other player's die isn't out yet);
 *  - `matchup`: both matchup cards, while the pitch is read on them;
 *  - `chart`: the chart the swing is read on;
 *  - `result`: the play's result, popping at the plate;
 *  - `throw`: the face-off for a throw on a runner; `throwDie`: just its die, to tap;
 *  - `action`: the next-move button, for a call this player owes. */
export type BoardFocus = {
    target: "pitch" | "swing" | "matchup" | "chart" | "result" | "throw" | "throwDie" | "action";
    /** Waiting on the other player, so the frame is fainter. */
    isWaiting?: boolean;
};

/** Marks what the frame goes around. Drop inside a positioned element, mounted only while it has
 *  the focus. Two at once (the pair of matchup cards) share one frame around both. */
export function FocusAnchor() {
    return <span aria-hidden data-focus-anchor className="pointer-events-none absolute inset-0" />;
}

/** How long the frame takes to reach its next spot. */
const GLIDE_MS = 280;
/** The most one animation frame moves the glide along, so a slow render as the cards step in delays
 *  it rather than swallowing it. */
const MAX_FRAME_MS = 34;
/** Off the board longer than this, the frame fades in at its next spot instead of gliding there. */
const GLIDE_FROM_MAX_MS = 700;
/** Gap between the target and the brackets. */
const FRAME_GAP_PX = 6;

const CORNER_CLASSES = [
    "left-0 top-0 border-l-[3px] border-t-[3px]",
    "right-0 top-0 border-r-[3px] border-t-[3px]",
    "bottom-0 left-0 border-b-[3px] border-l-[3px]",
    "bottom-0 right-0 border-b-[3px] border-r-[3px]",
];

type Box = { left: number; top: number; right: number; bottom: number };

/** The box around every visible anchor, relative to `origin`. */
function boxAround(anchors: Element[], origin: DOMRect): Box | null {
    const rects = anchors.map((anchor) => anchor.getBoundingClientRect()).filter((rect) => rect.width > 0 && rect.height > 0);
    if (rects.length === 0) return null;
    return {
        left: Math.min(...rects.map((rect) => rect.left)) - origin.left - FRAME_GAP_PX,
        top: Math.min(...rects.map((rect) => rect.top)) - origin.top - FRAME_GAP_PX,
        right: Math.max(...rects.map((rect) => rect.right)) - origin.left + FRAME_GAP_PX,
        bottom: Math.max(...rects.map((rect) => rect.bottom)) - origin.top + FRAME_GAP_PX,
    };
}

const mix = (from: number, to: number, share: number) => from + (to - from) * share;

/** The one frame, laid over the board. It finds the anchors in its parent and follows them every
 *  animation frame, since cards slide and the field resizes under it. */
export default function FocusFrame({ focus }: { focus?: BoardFocus }) {
    const originRef = useRef<HTMLDivElement>(null);
    const frameRef = useRef<HTMLDivElement>(null);
    /** Where the frame last was, and when, to glide on from. */
    const lastRef = useRef<{ box: Box; at: number } | null>(null);
    const prefersReducedMotion = usePrefersReducedMotion();
    const target = focus?.target;

    // Before paint, with the commit that moved the anchors: any later and the last glide's loop could
    // run once more and snap to the new spot
    useLayoutEffect(() => {
        const origin = originRef.current;
        const frame = frameRef.current;
        if (!origin?.parentElement || !frame || !target) return;
        const board = origin.parentElement;
        const startedAt = performance.now();
        const last = lastRef.current;
        const from = last && !prefersReducedMotion && startedAt - last.at < GLIDE_FROM_MAX_MS ? last.box : null;
        let request = 0;
        let elapsed = 0;
        let previous: number | null = null;
        const follow = (now: number) => {
            const to = boxAround([...board.querySelectorAll("[data-focus-anchor]")], origin.getBoundingClientRect());
            frame.style.opacity = to ? "1" : "0";
            if (to) {
                if (previous != null) elapsed += Math.min(now - previous, MAX_FRAME_MS);
                previous = now;
                const progress = from ? Math.min(1, elapsed / GLIDE_MS) : 1;
                const share = 1 - (1 - progress) ** 3;
                const box: Box = from ? {
                    left: mix(from.left, to.left, share), top: mix(from.top, to.top, share),
                    right: mix(from.right, to.right, share), bottom: mix(from.bottom, to.bottom, share),
                } : to;
                frame.style.transform = `translate(${box.left}px, ${box.top}px)`;
                frame.style.width = `${box.right - box.left}px`;
                frame.style.height = `${box.bottom - box.top}px`;
                lastRef.current = { box, at: now };
            }
            request = requestAnimationFrame(follow);
        };
        request = requestAnimationFrame(follow);
        return () => {
            cancelAnimationFrame(request);
            // It was here until now, however long ago the browser last drew a frame
            if (lastRef.current && frame.style.opacity === "1") lastRef.current.at = performance.now();
            // Faded out unless the next focus picks it straight up
            frame.style.opacity = "0";
        };
    }, [target, prefersReducedMotion]);

    return (
        <div ref={originRef} aria-hidden className={`pointer-events-none absolute left-0 top-0 z-20 h-0 w-0 transition-opacity duration-150 ${focus?.isWaiting ? "opacity-50" : ""}`}>
            <div ref={frameRef} className="focus-frame absolute left-0 top-0 opacity-0 transition-opacity duration-150">
                {CORNER_CLASSES.map((corner) => (
                    <span key={corner} className={`absolute size-3.5 border-(--board-focus) ${corner}`} />
                ))}
            </div>
        </div>
    );
}
