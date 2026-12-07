/**
 * @fileoverview A chart as a strip of the die's twenty faces, 1 to 20 in the order a chart reads,
 * each shaded by the result it lands on: the outs in navy, the on-base results in red, as on the
 * strategy cards. The swing is read on it: the marker runs along the faces while the die is in the
 * air and stops on the face it lands on, and once the result is known the rest of the chart falls
 * back. The field sets one beside the batter, so the swing is read where it's rolled
 * (`GameField`); the center panel keeps one as the plate appearance's record (`MatchupCenterPanel`).
 */
import type { ShowdownBotCardChart } from "../../api/showdownBotCard";
import { DIE_FACES, OUT_RESULTS } from "../../domain/matchupOdds";
import { chartSlots } from "../../domain/syntheticRolls";
import { FACES_LOW_TO_HIGH, HITTER_FILL, MARKER_CLASS, PITCHER_FILL, RESULT_SHADES } from "./chartFaces";
import { useSweptFace } from "../../hooks/useScrambledFace";
import { isDieShown, type BoardDie } from "./boardDie";

export default function ChartFaceStrip({ chart, die, roll, result, className = "h-3" }: {
    chart: ShowdownBotCardChart;
    /** The swing die while it's in play: the marker follows it. */
    die?: BoardDie;
    /** The face already landed on, for a strip with no die in play. */
    roll?: number;
    /** The result the swing landed on, once it's read: the rest of the chart falls back. */
    result?: string;
    /** Sizes the strip (its height, at least). */
    className?: string;
}) {
    const slots = chartSlots(chart);
    const sweptFace = useSweptFace(!!die?.isTumbling, die?.speed);
    const markedFace = die?.isTumbling ? sweptFace : isDieShown(die) ? Math.min(die.value, DIE_FACES) : roll;
    const landed = result?.toUpperCase();

    return (
        <div className={`flex gap-px overflow-hidden rounded-plate ${className}`}>
            {FACES_LOW_TO_HIGH.map((face) => {
                const key = slots.get(face)?.toUpperCase() ?? "";
                return (
                    <div
                        key={face}
                        title={`${face}: ${key}`}
                        className={`flex-1 transition-opacity duration-300 ${OUT_RESULTS.has(key) ? PITCHER_FILL : HITTER_FILL} ${landed != null && landed !== key ? "opacity-20" : RESULT_SHADES[key] ?? ""} ${face === markedFace ? MARKER_CLASS : ""}`}
                    />
                );
            })}
        </div>
    );
}
