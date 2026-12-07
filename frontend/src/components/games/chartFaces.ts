/** @fileoverview A chart read face by face: its fills, shades and runs, shared by `ChartFaceStrip`
 * and the center panel's meters (`MatchupCenterPanel`). */
import type { ShowdownBotCardChart } from "../../api/showdownBotCard";
import { DIE_FACES } from "../../domain/matchupOdds";
import { chartSlots } from "../../domain/syntheticRolls";

export const PITCHER_FILL = "bg-(--showdown-blue-fill)";
export const HITTER_FILL = "bg-(--showdown-red-fill)";
export const MARKER_CLASS = "outline-2 outline-(--text-primary) -outline-offset-2";

/** Each result its own share: the outs in blue, fading toward the middle, and the on-base
 *  results in red, shaded up from a walk to a home run. */
export const RESULT_SHADES: Record<string, string> = {
    PU: "", SO: "opacity-85", GB: "opacity-70", FB: "opacity-55",
    BB: "opacity-45", "1B": "opacity-60", "1B+": "opacity-70", "2B": "opacity-80", "3B": "opacity-90", HR: "",
};

export const faceRange = (low: number, high: number) => (low > high ? "none" : low === high ? `${low}` : `${low}-${high}`);

/** Faces 1 up to 20, the order a chart reads. */
export const FACES_LOW_TO_HIGH = Array.from({ length: DIE_FACES }, (_, i) => i + 1);

/** Each result's run of faces on `chart`, in chart order (a legend's entries). */
export function chartFaceRuns(chart: ShowdownBotCardChart): { key: string; low: number; high: number }[] {
    const slots = chartSlots(chart);
    return FACES_LOW_TO_HIGH.reduce<{ key: string; low: number; high: number }[]>((runs, face) => {
        const key = slots.get(face)?.toUpperCase();
        if (!key) return runs;
        const last = runs[runs.length - 1];
        if (last?.key === key && last.high === face - 1) last.high = face;
        else runs.push({ key, low: face, high: face });
        return runs;
    }, []);
}
