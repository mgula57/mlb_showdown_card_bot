/** Where each card sits in a `CardFan`, by how many there are: index 0 is in front. */
export const FAN_LAYOUTS: Record<number, FanPlacement[]> = {
    1: [{ x: 0, y: 12, rotate: 0 }],
    2: [{ x: 28, y: 12, rotate: 6 }, { x: -28, y: 20, rotate: -6 }],
    3: [{ x: 0, y: 12, rotate: 0 }, { x: -58, y: 20, rotate: -10 }, { x: 58, y: 20, rotate: 10 }],
};

export type FanPlacement = { x: number; y: number; rotate: number };

/** Hovering a fan opens it a little: side cards spread and tilt further, every card lifts and
 *  grows slightly, and a lone card tips to one side. */
export const FAN_HOVER = { spread: 1.18, tilt: 1.5, lift: 6, scale: 1.04, loneCardTilt: -3, staggerMs: 40 };

export const fanTransform = ({ x, y, rotate }: FanPlacement, scale = 1): string =>
    `translateX(calc(-50% + ${x}%)) translateY(${y}%) rotate(${rotate}deg) scale(${scale})`;

export function hoveredPlacement(placement: FanPlacement, cardCount: number): FanPlacement {
    return {
        x: placement.x * FAN_HOVER.spread,
        y: placement.y - FAN_HOVER.lift,
        rotate: cardCount === 1 ? FAN_HOVER.loneCardTilt : placement.rotate * FAN_HOVER.tilt,
    };
}
