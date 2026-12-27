/**
 * @fileoverview How long a game's animations hold at each stage of a plate appearance, so there's
 * time to take one in before the next starts. The viewer picks it in the game's settings
 * (`GameSettingsModal`); it's remembered on this device and shared by everything on the board that
 * runs on it. How fast things move (a die's toss, a runner's run) isn't part of it.
 */
import { useSyncExternalStore } from "react";

/** Every stage in ms, at 1x playback speed. */
export type GamePacing = {
    /** A die sits with its number up before the board moves on to what it means. */
    dieLands: number;
    /** The pitch's total stands against On-Base before the winner shows. */
    pitchTotal: number;
    /** The advantage shows before the swing. */
    advantage: number;
    /** The swing's result is lit on the chart before the field reacts. */
    swingRead: number;
    /** The play's result shows at the plate before the runners go. */
    result: number;
    /** The board rests after a play before the next one. */
    betweenPlays: number;
};
export type PacingStage = keyof GamePacing;

export const PACING_STAGES: { id: PacingStage; label: string; hint: string }[] = [
    { id: "dieLands", label: "Die lands", hint: "The number stays up before the cards step in." },
    { id: "pitchTotal", label: "Pitch total", hint: "Roll plus Control against On-Base, before the winner shows." },
    { id: "advantage", label: "Advantage", hint: "Who won the pitch, before the swing." },
    { id: "swingRead", label: "Swing on the chart", hint: "The result lit up on the chart, before the field reacts." },
    { id: "result", label: "Play result", hint: "The result at the plate, before the runners go." },
    { id: "betweenPlays", label: "Between plays", hint: "A rest before the next batter." },
];

export type PacingPreset = "quick" | "standard" | "relaxed";
export const PACING_PRESETS: Record<PacingPreset, GamePacing> = {
    quick: { dieLands: 200, pitchTotal: 1000, advantage: 1000, swingRead: 1300, result: 1100, betweenPlays: 1100 },
    standard: { dieLands: 700, pitchTotal: 1800, advantage: 1600, swingRead: 2000, result: 1600, betweenPlays: 1400 },
    relaxed: { dieLands: 1100, pitchTotal: 2600, advantage: 2400, swingRead: 3000, result: 2400, betweenPlays: 2200 },
};
export const MAX_STAGE_MS = 5000;

/** The preset these timings are, or null when they've been tuned by hand. */
export const presetOf = (pacing: GamePacing): PacingPreset | null =>
    (Object.keys(PACING_PRESETS) as PacingPreset[]).find((preset) =>
        PACING_STAGES.every(({ id }) => PACING_PRESETS[preset][id] === pacing[id])) ?? null;

const STORAGE_KEY = "game.pacing";

/** What's stored, stage by stage, with the standard timing for anything missing or out of range. */
function readStored(): GamePacing {
    const pacing = { ...PACING_PRESETS.standard };
    try {
        const stored = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "null") as Partial<Record<PacingStage, unknown>> | null;
        for (const { id } of PACING_STAGES) {
            const ms = stored?.[id];
            if (typeof ms === "number" && ms >= 0 && ms <= MAX_STAGE_MS) pacing[id] = ms;
        }
    } catch {
        // Nothing usable stored: the standard pace
    }
    return pacing;
}

let current: GamePacing | null = null;
const listeners = new Set<() => void>();
const getPacing = (): GamePacing => (current ??= readStored());
const subscribe = (listener: () => void) => {
    listeners.add(listener);
    return () => { listeners.delete(listener); };
};

export function setGamePacing(pacing: GamePacing) {
    current = pacing;
    try {
        // The standard pace isn't stored, so it follows any later change to the defaults
        if (presetOf(pacing) === "standard") localStorage.removeItem(STORAGE_KEY);
        else localStorage.setItem(STORAGE_KEY, JSON.stringify(pacing));
    } catch {
        // Not remembered; it still holds for this visit
    }
    listeners.forEach((listener) => listener());
}

export const useGamePacing = (): GamePacing => useSyncExternalStore(subscribe, getPacing);
