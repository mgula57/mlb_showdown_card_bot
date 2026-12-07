/**
 * @fileoverview One roll's test as the rules read it: a die plus the fielding side's rating, squared
 * off across a VS against the batting side's number. The pitch (`PitchCompare`: Control against
 * On-Base) and every throw on a runner (`SimRunnerRolls`: arm, outfield or infield against Speed)
 * are the same face-off, so they share this one look.
 *
 * The fielding side is on the left in navy and the batting side on the right in red, as the
 * pitcher and the hitter are, unless a host reads it from one side (`perspective`): that side then
 * goes on the left. The two sides slide in to meet at the VS, which slams down between
 * them (and again as the die's number comes up). Once the winner is in, its side fills in its color
 * and flares, the other shakes and dims, the verdict hangs off the top edge in a plate, and (where
 * the host asks, `showsComparison`) the VS becomes the comparison that decided it. A host can color
 * the verdict by outcome instead of side (`verdictTone`): the winner green, the loser red.
 */
import type { CSSProperties, ReactNode } from "react";

import { Plate } from "../shared/Plate";

/** Left is the fielding club (the pitcher, the defense throwing), right the batting club. */
export type FaceoffSide = "defense" | "offense";

const SIDE_FILL: Record<FaceoffSide, string> = {
    defense: "bg-(--showdown-blue-fill) text-white [--roll-accent:var(--showdown-blue-fill)]",
    offense: "bg-(--showdown-red-fill) text-white [--roll-accent:var(--showdown-red-fill)]",
};
const SIDE_PLATE = { defense: "navy", offense: "red" } as const;
/** How a decided face-off is colored: by side (navy fielding, red batting), or by outcome (green
 *  for the side that won, red for the side that lost), for a roll whose read is who won it. */
export type FaceoffVerdictTone = "side" | "outcome";
const OUTCOME_WIN_FILL = "bg-(--green) text-white [--roll-accent:var(--green)]";
const OUTCOME_LOSE_FILL = "bg-(--red) text-white";

/** The comparison that decided a face-off, read from `left`'s side: the fielding side's total has
 *  to beat the batting side's number, so a tie goes to the batting side. */
function comparisonSign(left: FaceoffSide, winner: FaceoffSide): string {
    if (left === "defense") return winner === "defense" ? ">" : "≤";
    return winner === "offense" ? "≥" : "<";
}

/** `card` sizes off the card it's laid over (the nearest `@container`), so it reads at any card
 *  size; `field` floats over the field at one size. */
const SIZES = {
    card: {
        root: "p-[max(0.125rem,0.75cqw)] text-[clamp(15px,8cqw,30px)]",
        side: "gap-[max(0.125rem,0.75cqw)] px-[max(0.375rem,2cqw)] py-[max(0.125rem,1cqw)]",
        row: "gap-[max(0.25rem,1.25cqw)]",
        label: "text-[clamp(7px,2.75cqw,10px)]",
        vs: "px-[max(0.25rem,1.5cqw)]",
        verdict: "text-[clamp(9px,3.5cqw,13px)]",
        footer: "mx-[max(0.25rem,1cqw)] mt-[max(0.125rem,0.5cqw)] px-[max(0.375rem,2cqw)] pt-[max(0.25rem,1cqw)] pb-[max(0.125rem,0.75cqw)] text-[clamp(8px,3cqw,11px)]",
    },
    field: {
        root: "p-1 text-[22px]",
        side: "gap-1 px-3 py-1.5",
        row: "gap-1.5",
        label: "text-[8px]",
        vs: "px-2.5",
        verdict: "text-[10px]",
        footer: "mx-1 mt-0.5 px-2 pt-1.5 pb-1 text-[10px]",
    },
} as const;

export type FaceoffSideContent = {
    /** The micro label under the side's numbers ("Roll + Control", "Speed"). */
    label: string;
    /** The numbers: the die plus the rating and their total, or the number it has to beat. */
    children: ReactNode;
};

/** One side's numbers over its label. Fills once it has won, shakes and dims once it has lost. */
function FaceoffHalf({ side, isLeft, content, winner, verdictKey, sizes, tone }: {
    side: FaceoffSide;
    /** Slides in from the left edge (else the right). */
    isLeft: boolean;
    content: FaceoffSideContent;
    winner?: FaceoffSide;
    verdictKey: string;
    sizes: (typeof SIZES)[keyof typeof SIZES];
    tone: FaceoffVerdictTone;
}) {
    const isWin = winner === side;
    const verdictClass = winner == null ? ""
        : tone === "outcome" ? (isWin ? `${OUTCOME_WIN_FILL} roll-clash-win` : `${OUTCOME_LOSE_FILL} roll-clash-lose-tinted`)
        : isWin ? `${SIDE_FILL[side]} roll-clash-win` : "roll-clash-lose";
    const isFilled = isWin || (winner != null && tone === "outcome");
    return (
        <span className={isLeft ? "roll-faceoff-in-left" : "roll-faceoff-in-right"}>
            <span
                // A new key as the winner comes in, so its flare plays once
                key={winner ? verdictKey : "open"}
                className={`flex h-full flex-col items-center justify-center rounded-plate ${sizes.side} ${verdictClass}`}
            >
                <span className={`flex items-center ${sizes.row}`}>{content.children}</span>
                {/* design-ok: card-stat micro label */}
                <span className={`${sizes.label} whitespace-nowrap font-sans font-bold uppercase tracking-wider ${isFilled ? "" : "text-(--text-secondary)"}`}>{content.label}</span>
            </span>
        </span>
    );
}

export function RollFaceoff({ size, speed, throwKey, isNumberUp, defense, offense, winner, verdict, status, footer, showsComparison = false, verdictTone = "side", perspective }: {
    size: keyof typeof SIZES;
    /** Playback speed: every animation here divides by it, as the phase beats do. */
    speed: number;
    /** One throw. A new one replays the VS slam and the verdict. */
    throwKey: string;
    /** The die's number is up: the VS slams again. */
    isNumberUp: boolean;
    defense: FaceoffSideContent;
    offense: FaceoffSideContent;
    /** Who won, once it's revealed. */
    winner?: FaceoffSide;
    /** The verdict in the plate hung off the top edge ("Pitcher Advantage", "Out"). */
    verdict?: string;
    /** Before there's a verdict, a quiet note in its place on the top edge ("Your throw"). */
    status?: string;
    /** A line under the face-off: what's being tested and who (a throw on a runner). */
    footer?: ReactNode;
    /** Once there's a winner, the VS turns into the comparison that decided it, in the winner's
     *  color: ">" when the fielding side's total beats the number, "≤" when it doesn't. */
    showsComparison?: boolean;
    /** See `FaceoffVerdictTone`. */
    verdictTone?: FaceoffVerdictTone;
    /** The side the face-off is read from, e.g. the card it's laid over: that side goes on the left,
     *  the comparison reads from it, and with the outcome tone the verdict and the comparison are
     *  green when it won, red when it lost. Left out, the fielding side is on the left and a
     *  decided face-off is green. */
    perspective?: FaceoffSide;
}) {
    const sizes = SIZES[size];
    const verdictKey = `${throwKey}|${winner}`;
    const left: FaceoffSide = perspective ?? "defense";
    const right: FaceoffSide = left === "defense" ? "offense" : "defense";
    // Read from the perspective's side: did it win? Without one, a decided face-off just reads as won
    const isPerspectiveLoss = !!perspective && !!winner && winner !== perspective;
    const outcomeClass = isPerspectiveLoss ? "bg-(--red) text-white" : "bg-(--green) text-white";
    const comparison = showsComparison && winner ? comparisonSign(left, winner) : undefined;
    const comparisonColor = verdictTone === "outcome"
        ? (isPerspectiveLoss ? "text-(--red)" : "text-(--green)")
        : winner === "defense" ? "text-(--showdown-blue)" : "text-(--showdown-red)";
    const contentOf = (side: FaceoffSide) => (side === "defense" ? defense : offense);
    return (
        <div
            className={`relative flex flex-col rounded-card border border-(--rule-strong) bg-(--background-primary)/80 backdrop-blur-sm font-display-black tabular-nums leading-none text-(--text-primary) shadow-overlay ${sizes.root}`}
            style={{ "--roll-speed": speed } as CSSProperties}
        >
            {winner && verdict && (
                <Plate
                    key={verdictKey}
                    size="sm"
                    textSize={sizes.verdict}
                    variant={verdictTone === "outcome" ? "custom" : SIDE_PLATE[winner]}
                    className={`${verdictTone === "outcome" ? outcomeClass : ""} advantage-badge-pop absolute left-1/2 top-0 z-10 -translate-x-1/2 -translate-y-1/2 whitespace-nowrap`}
                >
                    {verdict}
                </Plate>
            )}
            {!winner && status && (
                <Plate size="sm" textSize={sizes.verdict} variant="ink" className="absolute left-1/2 top-0 z-10 -translate-x-1/2 -translate-y-1/2 whitespace-nowrap">
                    {status}
                </Plate>
            )}
            <div className="flex items-stretch justify-center">
                <FaceoffHalf side={left} isLeft content={contentOf(left)} winner={winner} verdictKey={verdictKey} sizes={sizes} tone={verdictTone} />
                <span className={`flex items-center ${sizes.vs}`}>
                    {comparison ? (
                        // Slams in where the VS was, the moment the winner is in
                        <span key={`${verdictKey}|compare`} className={`roll-faceoff-vs min-w-[1.4em] text-center ${comparisonColor}`}>{comparison}</span>
                    ) : (
                        <span key={isNumberUp ? `${throwKey}|shown` : throwKey} className="roll-faceoff-vs min-w-[1.4em] text-center text-[0.85em] text-(--showdown-red)">VS</span>
                    )}
                </span>
                <FaceoffHalf side={right} isLeft={false} content={contentOf(right)} winner={winner} verdictKey={verdictKey} sizes={sizes} tone={verdictTone} />
            </div>
            {footer && (
                <div className={`flex items-center justify-center gap-1.5 whitespace-nowrap border-t border-(--divider) font-sans text-(--text-secondary) ${sizes.footer}`}>
                    {footer}
                </div>
            )}
        </div>
    );
}
