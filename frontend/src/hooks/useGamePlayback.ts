/**
 * @fileoverview The playback transport: a cursor over a `GameTimeline`'s frames, plus the
 * per-play phase machine that gives each transition a beat to animate before the next one starts.
 *
 * Three modes are frame SOURCES over the same cursor, not three different mechanisms — this hook
 * never fetches, `timeline` is always a prop:
 *  - "live": the host rebuilds `timeline` on every poll; the cursor auto-follows the newest frame.
 *  - "playback": the timeline is fixed (a finished game or a stored sim); the cursor is user-owned.
 *  - "interactive": UNUSED TODAY. A future producer would append frames one at a time and pass
 *    `gate`, which SUSPENDS the phase machine in `"await-input"` before entering a frame — that's
 *    the seam a dice-roll/manager-button UI hooks into later. `gate` is never passed by any
 *    current caller, so that branch is dead code until it exists; it costs nothing to leave wired.
 */
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { nextInningFrameIndex, type FrameTransition, type GameFrame, type GameTimeline, type TransitionSeverity } from "../domain/timeline";
import type { PlayEntry } from "../domain/play";
import { FIELD_TOSS_MS, HAND_DIE_REVEAL_MS } from "./useDieToss";
import { PACING_PRESETS, type GamePacing } from "./useGamePacing";
import { usePrefersReducedMotion } from "./usePrefersReducedMotion";

export type PlaybackMode = "live" | "playback" | "interactive";
export type PlaybackSpeed = 0.5 | 1 | 2 | 4;
/** Non-null SUSPENDS the phase machine before the gated frame is entered. Only ever produced by
 *  a `gate` callback — nothing in this codebase passes one yet. */
export type AwaitingInput = "roll" | "manager" | null;

export type PlayPhase =
    | "idle"          // parked on a frame, nothing animating
    | "await-input"   // SUSPENDED — `submitInput` must be called before the next frame plays
    | "pitch"         // pre-result beat — matchup emphasis, a dice slot if interactive
    | "read"          // a swing's result lights up on the chart; the field holds still a beat
    | "result"        // event badge reveals, log row enters
    | "runners"       // runner cards translate to their new spots
    | "settle"        // score ticks, outs update, linescore cell fills
    | "hold";         // frame committed; a quiet beat before autoplay starts the next play

export type GamePlaybackState = {
    frame: GameFrame;
    cursor: number;
    mode: PlaybackMode;
    phase: PlayPhase;
    awaitingInput: AwaitingInput;
    isPlaying: boolean;
    speed: PlaybackSpeed;
    /** `speed`, boosted automatically while catching up on a large backlog (live mode only). */
    effectiveSpeed: number;
    /** The transition being animated right now; undefined while idle. */
    transition?: FrameTransition;
    /** The play `transition` belongs to — its `event` (e.g. "Double", "Strikeout") is what a
     *  result flash reads. Set alongside `transition`, describing the frame being transitioned
     *  INTO — `frame` itself still points at the outgoing frame until `commit()` runs. */
    pendingPlay?: PlayEntry;
    isBehindLive: boolean;
    behindBy: number;
    /** Where `seekToNextInning` would land, or null when there's no next inning to jump to. */
    nextInningIndex: number | null;
};

export type GamePlaybackControls = {
    play: () => void;
    pause: () => void;
    toggle: () => void;
    stepForward: () => void;
    stepBack: () => void;
    seek: (index: number) => void;
    seekToStart: () => void;
    /** Jumps to the top of the next inning. Unlike `seek`, autoplay carries on from there. */
    seekToNextInning: () => void;
    seekToLive: () => void;
    setSpeed: (speed: PlaybackSpeed) => void;
    /** Interactive seam — resolves an `"await-input"` suspension. The caller is responsible for
     *  making `gate` return `null` for the pending frame (e.g. by stashing `payload` wherever
     *  `gate` reads from) before calling this; the hook itself doesn't interpret `payload`. */
    submitInput: (payload: unknown) => void;
};

// Per-phase beat lengths at 1x. Deliberately unhurried: 1x here plays close to what "0.5x" used
// to feel like so the default replay reads as watchable rather than a flip-book — the speed
// control is there for anyone who wants to move quicker. `result` is kept short so the runners
// start moving promptly after the event badge reveals, rather than hanging on a static frame.
// `pitch` is long enough for a sim's dice to tumble (`SimFieldDie`, ~530ms) AND sit landed for a
// beat before anything resolves — the hitter is retired and the result badge reveals as `result`
// begins, so this is the "time before the outcome" dial; `result` is then the beat between the
// outcome landing and the runners moving.
// The holds a viewer can set (`GamePacing`) replace or stretch these.
const PHASE_MS: Record<"pitch" | "result" | "runners" | "settle", number> = {
    pitch: 1500, result: 1100, runners: 1400, settle: 700,
};
/** Time for the eye (and a card) to get from the swing die to the chart before its result lights up. */
const CHART_ARRIVE_MS = 500;

/** How long a beat with dice needs before its result, for each roll to land and be read.
 *  - A sim's play: the toss, the pitch's total, then who won it (the swing die is tossed with it).
 *  - A play whose pitch was already read (a game people play): the swing die alone.
 *  - A throw on a runner: its die, then the total against the runner's Speed. */
function pitchBeatMs(frame: GameFrame, pacing: GamePacing, holdsPitchRead: boolean): number {
    if (frame.play?.roll) {
        return holdsPitchRead
            ? FIELD_TOSS_MS + pacing.dieLands + pacing.pitchTotal + pacing.advantage
            : HAND_DIE_REVEAL_MS + pacing.dieLands + CHART_ARRIVE_MS;
    }
    return frame.transition?.runnerRolls?.length ? FIELD_TOSS_MS + pacing.dieLands + pacing.pitchTotal : 0;
}

// `GamePacing.betweenPlays` is a quiet pause after each play COMMITS before autoplay schedules the next one — this is the
// "time between events" dial, kept separate from the phase beats above so slowing the gap
// between plays doesn't also slow the animation of any single play. Only applied while
// `isPlaying` (the Play button); a manual stepForward lands on the next frame with no wait.
const SEVERITY_SCALE: Record<TransitionSeverity, number> = { quiet: 0.7, notable: 1, big: 1.4 };
/** A live game's cursor gets a 2x boost once it's this many frames behind the live edge, so
 *  resuming from a long pause doesn't take minutes to catch up. */
const CATCH_UP_THRESHOLD = 6;
const CATCH_UP_MULTIPLIER = 2;

export function useGamePlayback(options: {
    timeline: GameTimeline;
    initialMode: PlaybackMode;
    /** Where the cursor parks on first mount. "live" (default) is the newest/final frame — opening
     *  any game shows its current state, matching the pre-playback behaviour. "start" parks on
     *  frame 0 instead, for a stored sim the user should watch unfold rather than see the result of. */
    initialCursor?: "live" | "start";
    gate?: (frame: GameFrame) => AwaitingInput;
    onFrameEnter?: (frame: GameFrame, transition?: FrameTransition) => void;
    /** A play with dice holds its "pitch" beat long enough for the pitch to read over the matchup
     *  cards (`pitchBeatMs`): a sim's, where both dice are tossed in that beat. Not a game people
     *  play, whose pitch was already read before the swing comes in, until it's replayed: a function
     *  of the cursor the play starts from says which. */
    holdsPitchRead?: boolean | ((cursor: number) => boolean);
    /** A play with dice puts a "read" beat between "pitch" and "result": the swing's result lights
     *  up on the winner's chart first and the field reacts a beat later (`GamePacing.swingRead`), for
     *  a host that shows the chart. */
    holdsChartRead?: boolean;
    /** How long each stage holds. Left out, the beats keep their quick defaults and none is
     *  stretched for its dice to be read (a small ambient reel). */
    pacing?: GamePacing;
}): [GamePlaybackState, GamePlaybackControls] {
    const { timeline, initialMode, initialCursor = "live", gate, onFrameEnter, holdsPitchRead = false, holdsChartRead = false, pacing } = options;
    const frames = timeline.frames;
    if (frames.length === 0) throw new Error("useGamePlayback: timeline has no frames");

    const prefersReducedMotion = usePrefersReducedMotion();

    const [cursorId, setCursorId] = useState<string | undefined>(undefined);
    const [mode, setMode] = useState<PlaybackMode>(initialMode);
    const [phase, setPhase] = useState<PlayPhase>("idle");
    const [awaitingInput, setAwaitingInput] = useState<AwaitingInput>(null);
    const [isPlaying, setIsPlaying] = useState(initialMode === "live" || initialMode === "interactive");
    const [speed, setSpeedState] = useState<PlaybackSpeed>(1);
    const [transition, setTransition] = useState<FrameTransition | undefined>(undefined);
    const [pendingPlay, setPendingPlay] = useState<PlayEntry | undefined>(undefined);

    const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
    const initializedRef = useRef(false);

    // Cursor tracked by frame ID, not index — every poll rebuilds `frames`, and an index would
    // silently point at the wrong play once the array underneath it changes shape.
    const cursorIndex = useMemo(() => {
        if (!cursorId) return frames.length - 1;
        const idx = frames.findIndex((f) => f.id === cursorId);
        return idx === -1 ? frames.length - 1 : idx;
    }, [frames, cursorId]);

    const behindBy = Math.max(0, frames.length - 1 - cursorIndex);
    const nextInningIndex = useMemo(() => nextInningFrameIndex(frames, cursorIndex), [frames, cursorIndex]);
    const isBehindLive = mode === "live" && behindBy > 0;
    const catchUpBoost = mode === "live" && isPlaying && behindBy > CATCH_UP_THRESHOLD ? CATCH_UP_MULTIPLIER : 1;
    const effectiveSpeed = speed * catchUpBoost;

    // Initial placement defaults to the live edge, regardless of mode — opening a live game or a
    // finished one both show its current/final state immediately, matching what the page looked
    // like before playback existed. "playback" mode only differs in starting `isPlaying: false`
    // (a finished game doesn't auto-replay itself) and in `commit()` auto-pausing once scrubbing
    // forward reaches the true end; reviewing earlier plays is always an explicit `seek`/`play`.
    // `initialCursor: "start"` opts out — a stored sim parks on frame 0 so its result stays hidden
    // until the user plays through to it.
    useEffect(() => {
        if (initializedRef.current) return;
        initializedRef.current = true;
        setCursorId(frames[initialCursor === "start" ? 0 : frames.length - 1].id);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    useEffect(() => () => { if (timerRef.current) clearTimeout(timerRef.current); }, []);

    // A live timeline ends in a trailing AT_BAT frame whose id never changes ("mlb-live"), so a
    // cursor parked on it would resolve to the last index no matter how many play frames the next
    // poll inserts ahead of it — `behindBy` stays 0 and new plays (a HR included) are skipped
    // without animating. This remembers the frame just before the AT_BAT frame at the time the
    // cursor landed on it; when a poll grows the timeline, the cursor is moved back onto that
    // frame so the new plays sit ahead of it and autoplay walks through them. Both frames show
    // the same situation, so the move itself is invisible (hence layout effect: no painted jump).
    const liveAnchorRef = useRef<string | null>(null);
    const prevFramesRef = useRef(frames);
    useLayoutEffect(() => {
        const framesChanged = prevFramesRef.current !== frames;
        prevFramesRef.current = frames;
        if (frames[cursorIndex]?.kind !== "AT_BAT") { liveAnchorRef.current = null; return; }
        const anchorIndex = liveAnchorRef.current ? frames.findIndex((f) => f.id === liveAnchorRef.current) : -1;
        if (framesChanged && anchorIndex >= 0 && anchorIndex < cursorIndex - 1) {
            setCursorId(frames[anchorIndex].id);
            return;
        }
        liveAnchorRef.current = frames[cursorIndex - 1]?.id ?? null;
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [frames, cursorId]);

    function scheduleAdvance(autoplay = false) {
        const nextIndex = cursorIndex + 1;
        const nextFrame = frames[nextIndex];
        if (!nextFrame) return;

        const gateResult = gate?.(nextFrame) ?? null;
        if (gateResult) {
            setAwaitingInput(gateResult);
            setPhase("await-input");
            return;
        }

        // The trailing live at-bat frame is the ground-truth "now" with nothing to animate — land
        // on it directly rather than idling through empty pitch/result/runner beats.
        if (nextFrame.kind === "AT_BAT") {
            setCursorId(nextFrame.id);
            setPhase("idle");
            return;
        }

        const severity = nextFrame.transition?.severity ?? "quiet";
        const scale = SEVERITY_SCALE[severity];
        const speedNow = effectiveSpeed;
        const reducedMotionMultiplier = prefersReducedMotion ? 0.001 : 1;
        const isPitchHeld = typeof holdsPitchRead === "function" ? holdsPitchRead(cursorIndex) : holdsPitchRead;
        const baseFor = (p: keyof typeof PHASE_MS | "read") => {
            if (p === "read") return (pacing ?? PACING_PRESETS.quick).swingRead;
            if (pacing && p === "pitch") return Math.max(PHASE_MS.pitch * scale, pitchBeatMs(nextFrame, pacing, isPitchHeld));
            // A big play holds longer than the setting, a quiet one no shorter
            if (pacing && p === "result") return pacing.result * Math.max(1, scale);
            return PHASE_MS[p] * scale;
        };
        const durationFor = (p: keyof typeof PHASE_MS | "read") => (baseFor(p) * reducedMotionMultiplier) / speedNow;
        const isChartRead = holdsChartRead && !!nextFrame.play?.roll;

        setTransition(nextFrame.transition);
        setPendingPlay(nextFrame.play);

        const runPhase = (p: keyof typeof PHASE_MS | "read") => {
            setPhase(p);
            timerRef.current = setTimeout(() => {
                if (p === "pitch") runPhase(isChartRead ? "read" : "result");
                else if (p === "read") runPhase("result");
                else if (p === "result") runPhase("runners");
                else if (p === "runners") runPhase("settle");
                else commit();
            }, durationFor(p));
        };

        const commit = () => {
            setCursorId(nextFrame.id);
            setTransition(undefined);
            setPendingPlay(undefined);
            onFrameEnter?.(nextFrame, nextFrame.transition);
            const reachedEnd = nextIndex >= frames.length - 1;
            if (reachedEnd && mode !== "live" && mode !== "interactive") setIsPlaying(false);

            // During autoplay, sit on the freshly-committed frame for a quiet beat before the
            // advance effect is allowed to schedule the next play — "hold" keeps the effect's
            // `phase !== "idle"` guard engaged for that long. A manual step (`autoplay` false)
            // or the last frame drops straight to "idle".
            // ...except before a half-inning changeover, which follows the final out of the inning
            // straight away.
            const nextIsBreak = frames[nextIndex + 1]?.kind === "HALF_INNING_BREAK";
            // A live game's newest play rests too, though nothing follows it yet: the next roll waits.
            const restsAtLiveEdge = mode === "live" && !!pacing && nextFrame.kind !== "FINAL";
            if (autoplay && (!reachedEnd || restsAtLiveEdge) && !nextIsBreak) {
                setPhase("hold");
                timerRef.current = setTimeout(() => setPhase("idle"), (pacing ?? PACING_PRESETS.quick).betweenPlays / effectiveSpeed);
            } else {
                setPhase("idle");
            }
        };

        // The half-inning changeover has no pitch to build up to (no dice, no matchup) — start it
        // straight on its arrow-flip so the new inning reads as following right on from the last out.
        runPhase(nextFrame.kind === "HALF_INNING_BREAK" ? "result" : "pitch");
    }

    // The one advance trigger — fires on user actions (`play()`) and on the live timeline
    // growing. `phase !== "idle"` is what prevents this from double-firing mid-sequence: a phase
    // sequence sets `phase` away from "idle" synchronously at its start, so a concurrent render of
    // this effect (from either source) sees the guard and no-ops until the current step settles.
    useEffect(() => {
        if (!initializedRef.current) return;
        if (!isPlaying) return;
        if (phase !== "idle") return;
        if (cursorIndex >= frames.length - 1) return;
        scheduleAdvance(true);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [isPlaying, phase, cursorIndex, frames.length]);

    const clearTimer = () => { if (timerRef.current) { clearTimeout(timerRef.current); timerRef.current = null; } };

    // Interrupting a scheduled phase sequence must always land the machine back at "idle" on
    // whatever frame is still current (nothing has been `commit()`-ed yet) — clearing the timer
    // without also resetting `phase` would leave it stuck on a non-idle value forever, since
    // nothing else ever transitions it back and the advance effect's `phase !== "idle"` guard
    // would then block every future `play()`/`stepForward()` permanently.
    const interrupt = () => {
        clearTimer();
        setPhase("idle");
        setAwaitingInput(null);
        setTransition(undefined);
        setPendingPlay(undefined);
    };

    const controls: GamePlaybackControls = {
        play: () => setIsPlaying(true),
        pause: () => { setIsPlaying(false); interrupt(); },
        toggle: () => setIsPlaying((prev) => !prev),
        stepForward: () => {
            setIsPlaying(false);
            interrupt();
            if (cursorIndex < frames.length - 1) scheduleAdvance();
        },
        stepBack: () => {
            setIsPlaying(false);
            interrupt();
            const prevIndex = Math.max(0, cursorIndex - 1);
            setCursorId(frames[prevIndex].id);
        },
        seek: (index: number) => {
            setIsPlaying(false);
            interrupt();
            const clamped = Math.min(Math.max(0, index), frames.length - 1);
            setCursorId(frames[clamped].id);
        },
        seekToStart: () => controls.seek(0),
        seekToNextInning: () => {
            if (nextInningIndex === null) return;
            interrupt();
            setCursorId(frames[nextInningIndex].id);
            const reachedEnd = nextInningIndex >= frames.length - 1;
            if (reachedEnd && mode !== "live" && mode !== "interactive") setIsPlaying(false);
        },
        seekToLive: () => {
            interrupt();
            liveAnchorRef.current = null; // instant jump — don't let the anchor pull the cursor back to animate
            setMode("live");
            setCursorId(frames[frames.length - 1].id);
            setIsPlaying(true);
        },
        setSpeed: (next: PlaybackSpeed) => setSpeedState(next),
        submitInput: () => {
            if (phase !== "await-input") return;
            setAwaitingInput(null);
            scheduleAdvance();
        },
    };

    const state: GamePlaybackState = {
        frame: frames[cursorIndex] ?? frames[frames.length - 1],
        cursor: cursorIndex,
        mode,
        phase,
        awaitingInput,
        isPlaying,
        speed,
        effectiveSpeed,
        transition,
        pendingPlay,
        isBehindLive,
        behindBy,
        nextInningIndex,
    };

    return [state, controls];
}
