/**
 * @fileoverview The field: the centerpiece of the game view. Renders the current situation
 * — runners on base, the pitcher/batter confrontation, and (expanded) the full defensive
 * alignment — over the field art.
 *
 * Reads only `GameView`, so a sim game drives it the same way a real one does. Slots the sim
 * can't fill (defense alignment, runner identity) degrade to markers rather than disappearing.
 */
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { FaCaretUp, FaPlay } from "react-icons/fa6";

import type { DefenseAlignment, GameView, PlayerRef } from "../../domain/game";
import { resolveCardKey } from "../../domain/players";
import { ordinal } from "../../functions/formatters";
import { basePathBetween, runnerKey, type FrameTransition, type RunnerRoll, type RunnerSpot } from "../../domain/timeline";
import type { PlayEntry } from "../../domain/play";
import type { ShowdownBotCardAPIResponse, ShowdownBotCardChart } from "../../api/showdownBotCard";
import { defenseAtPosition, IF_POSITIONS, OF_POSITIONS } from "../shared/DefenseUtils";
import SimFieldDie from "./SimFieldDie";
import { HandDie, HandDieFace } from "./DiePrompt";
import { handTossInputs, type BoardDie } from "./boardDie";
import type { HandToss, HandTossInput } from "../../hooks/useHandToss";
import SimRunnerRolls, { PendingRunnerRoll, type PendingRunnerThrow } from "./SimRunnerRolls";
import ChartFaceStrip from "./ChartFaceStrip";
import FieldMarker from "./FieldMarker";
import FielderMarker from "./FielderMarker";
import { FocusAnchor, type BoardFocus } from "./FocusFrame";
import type { AdvantageSide } from "../../domain/play";
import { usePresenceList } from "../../hooks/usePresenceList";
import type { PlayPhase } from "../../hooks/useGamePlayback";
import { SLANT_ROOM_CLASS } from "../shared/headingStyles";
import { FitText } from "../shared/FitText";

type CardMap = Record<string, ShowdownBotCardAPIResponse>;

export type RollPrompt = {
    /** The pitch, the swing, or the fielding club's throw on a runner (`steal`, `advance`). */
    kind: "pitch" | "swing" | "steal" | "advance";
    onRoll?: () => void;
    /** This roll is on its way: its die hops until it's back. */
    isBusy?: boolean;
    /** The pitch already rolled in this plate appearance, once it has been. */
    heldPitch?: number | null;
    /** Names the held pitch while it's new to the board (set by `GameStage`): a pitch that came in
     *  while the field was still playing out the last play is thrown when it shows, like one waited on. */
    heldPitchThrowKey?: string | null;
    /** A throw's runner and test, set out over the mound with the die to roll. */
    throw?: PendingRunnerThrow;
};

type GameFieldProps = {
    game: GameView;
    cardMap: CardMap;
    onCardSelect?: (card: ShowdownBotCardAPIResponse) => void;
    /** Expanded overlays all nine defenders; compact shows only the battery, runners, and batter. */
    expanded?: boolean;
    onToggleExpanded?: () => void;
    /** True while cardMap entries are still being fetched — shows a loading state on markers with a name but no resolved card yet. */
    isLoadingCards?: boolean;
    /** The move set that produced `game`'s current situation — only set during playback. A
     *  scoring or retired runner isn't in `situation.bases` anymore by the time this frame
     *  renders, so their departure has nothing to animate from without this: `transition` is what
     *  lets the field keep them mounted for one beat at "home" or their old base, fading out,
     *  instead of just vanishing. Undefined outside playback (live polling has no transition
     *  object — see the class doc on `GameTimeline`), which degrades fine: departures simply pop
     *  instead of fading, exactly like they do today. */
    transition?: FrameTransition;
    /** The play `transition` belongs to — its `event` (e.g. "Double", "Strikeout") is what the
     *  result flash displays. Undefined outside playback, same as `transition`. */
    pendingPlay?: PlayEntry;
    /** The playback phase machine's current step — drives the result flash's visibility (shown
     *  during "result"/"runners") and nothing else here; the runner animations themselves are
     *  driven purely by `game`/`transition` changing, not by watching `phase`. */
    phase?: PlayPhase;
    /** A roll is being read on the matchup cards (the pitch over their commands, the swing on the
     *  winner's chart), so the field itself mutes until it has something of its own to show. Only
     *  the field (its art, players and docked dice), never the corner controls or the scoreboard. */
    isDimmed?: boolean;
    /** The most recent completed play — its text description sits in the field's bottom-right
     *  corner. Undefined before the first play of the game. */
    lastPlay?: PlayEntry;
    /** Sim only — which side won the advantage on the play being resolved; that side's card is
     *  highlighted. Undefined outside the reveal beats, and for real games. */
    advantage?: AdvantageSide;
    /** Effective playback speed; scales the sim dice animation. */
    playbackSpeed?: number;
    /** A finished sim result sitting unplayed at its first-pitch frame — the field itself is
     *  otherwise the least obvious place to notice that pressing play is what reveals the outcome,
     *  so a big centered button is overlaid here rather than leaving "Watch" as a small banner
     *  action the user has to spot. Hidden as soon as playback starts. */
    onPlayClick?: () => void;
    /** A game people play, waiting on a die. With `onRoll` (this viewer's turn) the die where it
     *  will land becomes the button: beside the pitcher for the pitch, at the plate for the swing,
     *  over the mound for a throw on a runner. The pitch already rolled stays face-up (`heldPitch`);
     *  a runner stealing goes on the pitch, so its die is thrown once the steal is settled. */
    rollPrompt?: RollPrompt;
    /** Who the board waits on to roll, bobbing in place until the roll is on its way (`GameStage`). */
    rollerUp?: "pitcher" | "batter";
    /** The one thing on the board to look at now (`GameStage`), framed here when it's on the field:
     *  a die, the swing's chart, the result or a throw on a runner. */
    focus?: BoardFocus;
    /** The chart the swing is rolled on, set beside the batter so the swing is read where it's
     *  rolled (`ChartFaceStrip`): its die, and the face and result once they're in. */
    swingChart?: { chart: ShowdownBotCardChart; die?: BoardDie; roll?: number; result?: string };
    /** A game people play, where each die is thrown on its own (`HandDie`): only the roll being
     *  waited on is thrown, and a play's pitch die holds the face already shown through the swing. */
    isHandThrown?: boolean;
    /** The two hand-thrown dice's throws, kept by the host so its copies of them elsewhere on the
     *  board land with these (`RollMirrors`). Left out, each die keeps its own. */
    handTosses?: Record<"pitch" | "swing", HandToss>;
    /** Skips the diamond art, for callers that paint `FieldArt` themselves so it can outlive this
     *  field (e.g. stay put while the field's contents crossfade). */
    hideFieldArt?: boolean;
    /** The field's bottom-right corner: the player's own controls (a live game's Manager and
     *  next-move buttons). Takes the place of the last play there. */
    corner?: ReactNode;
    /** The field's bottom-left corner: the player's strategy hand (`StrategyHandStack`). */
    cornerLeft?: ReactNode;
    /** Laid over the bottom of the field, above everything on it: the strategy hand laid out
     *  (`StrategyHandTray`). */
    drawer?: ReactNode;
    /** Scales the field (art, bases and where everyone stands) past its host's width, with the far
     *  sides clipped by the host, so a narrow screen spends its width on the diamond rather than on
     *  foul ground. Player cards keep their size, since they're sized by the host's width. The
     *  outfield's headroom grows with it, so it's `FIELD_ART_HEADROOM_PADDING` times `zoom`. */
    zoom?: number;
    /** Drops the players onto the field with a staggered bounce when this field mounts (e.g. a new
     *  game swapped in). Markers that show up later enter normally. */
    plopIn?: boolean;
    className?: string;
};

/** `plopIn` timing — the duration must match `.field-plop` in index.css. Pitcher lands first,
 *  then the batter, then runners in base order. */
const PLOP_DURATION_MS = 550;
const PLOP_STAGGER_MS = 90;
const PLOP_ORDER: Record<RunnerSpot, number> = { plate: 1, first: 2, second: 3, third: 4, home: 4 };
/** When the last `plopIn` marker has landed. */
export const FIELD_PLOP_MS = PLOP_DURATION_MS + Math.max(...Object.values(PLOP_ORDER)) * PLOP_STAGGER_MS;
const plopDelay = (order: number): React.CSSProperties => ({ animationDelay: `${order * PLOP_STAGGER_MS}ms` });

/**
 * The field art (`Field 3D.webp`, cut out of its backdrop by `frontend/scripts/build_field_art.py`,
 * which prints these numbers). Every coordinate below is a percentage of the field box, a 703x369
 * region of the art from just under the outfield to the bottom of the plate's dirt. The rest of the
 * art reaches past the box: the deep outfield above it (`FIELD_ART_HEADROOM`, which is where the
 * outfielders stand), the fan's corners to each side (faded out in the image, so a host can clip
 * them anywhere) and a strip of foul ground below.
 */
const ART = { width: 2549, height: 1319, left: 348.5, top: 273.7, right: 2205.3, bottom: 1248.3 } as const;
const FIELD_W = ART.right - ART.left;
const FIELD_H = ART.bottom - ART.top;
/** Width over height of the field box. */
export const FIELD_ASPECT = 703 / 369;
/** How far the art reaches above the field box, as a share of the box's height. */
export const FIELD_ART_HEADROOM = ART.top / FIELD_H;
/** Room for that headroom above a field box filling its parent's width, as a `padding-top`
 *  (a percentage padding is of the parent's width). */
export const FIELD_ART_HEADROOM_PADDING = `${(FIELD_ART_HEADROOM / FIELD_ASPECT) * 100}%`;
const ART_STYLE: React.CSSProperties = {
    position: "absolute",
    width: `${(ART.width / FIELD_W) * 100}%`,
    height: `${(ART.height / FIELD_H) * 100}%`,
    left: `${(-ART.left / FIELD_W) * 100}%`,
    top: `${(-ART.top / FIELD_H) * 100}%`,
    maxWidth: "none",
};

/** The field art, laid over a positioned `aspect-703/369` field box and overflowing it on every
 *  side. The host leaves `FIELD_ART_HEADROOM_PADDING` above the box and clips the sides. */
export function FieldArt() {
    return (
        <div className="absolute inset-0 pointer-events-none">
            <img src="/images/games/Field 3D.webp" alt="" style={ART_STYLE} className="select-none" />
        </div>
    );
}

/** Percentages of the field box, measured from the art's white base markers. */
const BASES = {
    first: [81.9, 46.1],
    second: [49.9, 18.4],
    third: [17.8, 46.1],
} as const;
const HOME: readonly [number, number] = [49.9, 82.4];

/** Where each fielder stands. The art is in perspective, so the outfield is deep: the outfielders
 *  stand in the headroom above the box (negative y), on the grass in front of the wall. The corner
 *  outfielders play out toward the lines and the middle infielders off the bag, so the cards
 *  spread over the whole fan instead of crowding second base. */
const DEFENSE_SPOTS: Record<keyof DefenseAlignment, readonly [number, number]> = {
    pitcher: [49.9, 43.2],
    catcher: [49.9, 97],
    first: [84, 32.1],
    second: [69.4, 14],
    third: [15.7, 32.1],
    shortstop: [30.4, 14],
    left: [13.5, -4],
    center: [49.9, -16.1],
    right: [86.3, -4],
};

/** Fielder tags shrink with depth to match the art's perspective: full size at the catcher,
 *  `FIELDER_DEPTH_MIN_SCALE` in center field. Only the tags. The cards keep one size so their
 *  container-query layouts and stat lines stay readable. */
const FIELDER_DEPTH_MIN_SCALE = 0.85;
const FIELDER_DEPTH_Y = { near: DEFENSE_SPOTS.catcher[1], far: DEFENSE_SPOTS.center[1] };
const fielderDepthScale = (y: number) =>
    FIELDER_DEPTH_MIN_SCALE + (1 - FIELDER_DEPTH_MIN_SCALE) * (y - FIELDER_DEPTH_Y.far) / (FIELDER_DEPTH_Y.near - FIELDER_DEPTH_Y.far);

/** Position abbreviations for the defense slots, used for the card's defensive rating lookup. */
const DEFENSE_POSITIONS: Record<keyof DefenseAlignment, string> = {
    pitcher: "P", catcher: "C", first: "1B", second: "2B", third: "3B",
    shortstop: "SS", left: "LF", center: "CF", right: "RF",
};

/** Stacking order on the field: runners on the bases sit lowest, then the pitch/swing dice, then
 *  the pitcher and the hitter at the plate. Each die is docked inside a positioned wrapper (the
 *  pitcher's, or its own at the plate), which is what puts it on the `die`/`battery` layer —
 *  `DieDock` then tucks it behind the card it belongs to within that wrapper. Fielders other
 *  than the pitcher stay on the default layer. */
const FIELD_Z = { runner: 1, die: 2, battery: 3 } as const;

const atPercent = ([x, y]: readonly [number, number]): React.CSSProperties => ({
    left: `${x}%`,
    top: `${y}%`,
});

/** Linear blend between two field coordinates — parks a retiring player a fraction of the way
 *  along the path they were running (toward first on a ground out, toward the next base on a
 *  runner thrown out) before they fade out, instead of teleporting or vanishing on the spot. */
const lerpSpot = (
    [ax, ay]: readonly [number, number],
    [bx, by]: readonly [number, number],
    t: number,
): [number, number] => [ax + (bx - ax) * t, ay + (by - ay) * t];

/** Every spot an offensive occupant (runner or batter) can render at — the three bases plus the
 *  plate, used both as "about to bat" and as "just scored" (a different visual moment, same x/y). */
const SPOTS: Record<RunnerSpot, readonly [number, number]> = {
    // A runner on second sits well above the bag (deeper on the field)
    first: BASES.first, second: [BASES.second[0], BASES.second[1] - 7], third: BASES.third, plate: HOME, home: HOME,
};

type FieldOccupant = {
    key: string;
    player: PlayerRef;
    spot: RunnerSpot;
    isOut?: boolean;
    /** Playback-only exit choreography for a retirement:
     *   - "poof"  — fade out in place, promptly (a strikeout: the batter just leaves the box).
     *   - "drift" — break a fraction of the way toward `driftTo` while fading (a ball put in
     *               play for an out heads up the first-base line; a runner thrown out
     *               advancing/stealing breaks for the next base).
     *  Undefined = the pre-existing behaviour (the presence list fades them where they stand). */
    exit?: "poof" | "drift";
    /** Destination for `exit: "drift"` — the runner covers part of the way there, then fades. */
    driftTo?: RunnerSpot;
};

const STRIKEOUT_EVENT = /strikeout/;
const IN_PLAY_OUT_EVENT = /(groundout|flyout|lineout|pop\s?out|forceout|force out|field out|fielders? choice|grounded into|double play|triple play|sac fly|sac bunt|bunt)/;

/**
 * One offensive occupant per base PLUS the batter, keyed by player identity rather than by base
 * slot. Keying the batter with the exact identity they'll have as a runner (`runnerKey` ignores
 * which spot it's asked about when the player has an id) is what turns a single or a walk into
 * one DOM node whose `left`/`top` changes — the card runs to first — instead of two markers
 * swapping out. `transition`/`pendingPlay` (playback only) also add back a departing player for a
 * beat so their exit has something to animate:
 *   - a scoring runner holds on their base through the pre-result beats, then (once `phase` is
 *     "runners"/"settle") travels to "home" and fades — `useRunnerMovement` animates the trip so
 *     they leave at the same instant as everyone else advancing on the play;
 *   - a runner retired on the bases starts at `move.from` and, when the base they were breaking
 *     for is known (`move.attemptedTo`), gets `exit: "drift"` toward the next base along that
 *     path — otherwise (stranded at a half-inning's end, or a data gap) they just fade in place;
 *   - the batter's own retirement isn't a `move` at all (they were never on a base to leave), so
 *     it's read straight off `pendingPlay.event`: a strikeout "poof"s in place, anything else put
 *     in play for an out "drift"s toward first.
 * Without a transition (live polling) a departure simply disappears when `situation` stops
 * reporting it, same as today.
 */
function buildFieldOccupants(
    situation: GameView["situation"],
    transition: FrameTransition | undefined,
    pendingPlay: PlayEntry | undefined,
    phase: PlayPhase,
): FieldOccupant[] {
    if (!situation) return [];
    const occupants = new Map<string, FieldOccupant>();
    // Runners don't leave their base until the "runners" beat — before then a scoring runner
    // holds where they stood at first pitch, so the whole play breaks at once.
    const moving = phase === "runners" || phase === "settle";

    // On a half-inning changeover the outgoing half's runners are wiped as the inning-flip
    // animation plays (the "runners" beat) — dropping them from the occupant list here fades
    // them out then, in sync with the arrow flip, rather than leaving them greyed on the field
    // until the frame commits and the next hitter is already stepping in.
    const clearingHalfInning = !!transition?.halfInningBreak && moving;

    (["first", "second", "third"] as const).forEach((slot) => {
        const player = situation.bases[slot];
        if (!player || clearingHalfInning) return;
        const key = runnerKey(player, slot);
        occupants.set(key, { key, player, spot: slot });
    });

    if (situation.batter) {
        const key = runnerKey(situation.batter, "plate");
        occupants.set(key, { key, player: situation.batter, spot: "plate" });
    }

    for (const move of transition?.moves ?? []) {
        if (move.to === "home") {
            occupants.set(move.key, {
                key: move.key, player: move.player,
                spot: moving ? "home" : (move.from ?? "home"),
            });
        } else if (move.to === null && move.from) {
            if (clearingHalfInning) continue;
            const driftTo = move.attemptedTo && move.attemptedTo !== move.from
                ? basePathBetween(move.from, move.attemptedTo)[0]
                : undefined;
            occupants.set(move.key, {
                key: move.key, player: move.player, spot: move.from, isOut: true,
                exit: driftTo ? "drift" : undefined, driftTo,
            });
        }
    }

    // The batter's retirement — classified from the resolving play, since it produces no `move`.
    if (situation.batter && transition && pendingPlay) {
        const key = runnerKey(situation.batter, "plate");
        const batterMoved = transition.moves.some((m) => m.key === key);
        if (!batterMoved) {
            const event = (pendingPlay.event ?? "").toLowerCase();
            if (STRIKEOUT_EVENT.test(event)) {
                occupants.set(key, { key, player: situation.batter, spot: "plate", isOut: true, exit: "poof" });
            } else if (IN_PLAY_OUT_EVENT.test(event)) {
                occupants.set(key, { key, player: situation.batter, spot: "plate", isOut: true, exit: "drift", driftTo: "first" });
            }
        }
    }

    return [...occupants.values()];
}

/** How long each individual base-to-base hop takes at 1x. A HR (plate→home, 4 hops) then takes 4x
 *  this, which is intentional — covering more ground should visibly take longer, not less per hop.
 *  Divided by the playback speed like the phase beats are, or at 2x/4x the frame commits before a
 *  multi-base run finishes and the card snaps the rest of the way. */
const BASE_HOP_MS = 220;

/**
 * Drives the on-field position of every ADVANCING / ARRIVING / SCORING runner for the duration of
 * a transition, returning a per-runner-key override of which stop to render at RIGHT NOW. Two jobs:
 *
 *  1. Nothing moves until the "runners" phase begins. Before then the cards hold where they were at
 *     first pitch — so when they DO push off, the batter leaving the box and every runner ahead of
 *     them start at the same instant, rather than a two-base runner jumping the moment the
 *     transition is assembled while the batter waits for the frame to commit.
 *  2. A move spanning more than one base is stepped through its intermediate stops (`BASE_HOP_MS`
 *     apart) so the card rounds each base instead of cutting a diagonal across the infield grass. A
 *     single-base move is left to one direct CSS transition.
 *
 * Every override is HELD until `transition` itself changes (the frame commits, or the next play
 * starts) — `situation` doesn't reflect an arrival ONTO a base until commit, so releasing the
 * override sooner would snap the card back to where it started for the rest of the beat.
 *
 * Retirements (`move.to === null`) are NOT handled here — `buildFieldOccupants` + `GameField` play
 * those: a short break toward the base the runner was going for, then a fade.
 */
function useRunnerMovement(
    transition: FrameTransition | undefined,
    phase: PlayPhase,
    hopMs: number,
): Record<string, RunnerSpot> {
    // "runners" is when the cards translate; "settle" holds them at their destination while the
    // score/outs catch up, until the frame commits and `situation` takes over. Before "runners"
    // there are no overrides at all, so the cards sit at their first-pitch spots.
    const moving = phase === "runners" || phase === "settle";

    // The FIRST stop of every move is known synchronously — computed during render, not in an
    // effect, so a card never renders one frame at its old spot after "runners" begins before the
    // animation has a target.
    const initialOverrides = useMemo(() => {
        const initial: Record<string, RunnerSpot> = {};
        if (!transition || !moving) return initial;
        for (const move of transition.moves) {
            if (!move.to || !move.from) continue; // an out, or a fresh off-field arrival — not stepped
            const path = basePathBetween(move.from, move.to); // excludes `from`, includes `to`
            initial[move.key] = path[0] ?? move.to;
        }
        return initial;
    }, [transition, moving]);

    // Later stops of a multi-base move land on a delay — an effect + timers, with every `setState`
    // happening inside a `setTimeout` callback (never synchronously in the effect body). Each stop,
    // the last included, is held until `transition` itself changes; `situation` doesn't reflect an
    // arrival onto a base until the frame commits, so releasing sooner would snap the card back.
    const [laterState, setLaterState] = useState<{
        transition: FrameTransition | undefined;
        overrides: Record<string, RunnerSpot>;
    }>({ transition: undefined, overrides: {} });
    const timersRef = useRef<ReturnType<typeof setTimeout>[]>([]);

    useEffect(() => {
        timersRef.current.forEach(clearTimeout);
        timersRef.current = [];
        if (!transition || !moving) return;

        const timers: ReturnType<typeof setTimeout>[] = [];
        for (const move of transition.moves) {
            if (!move.to || !move.from) continue;
            const path = basePathBetween(move.from, move.to);
            path.forEach((stop, i) => {
                if (i === 0) return; // first leg is the synchronous `initialOverrides` entry
                timers.push(setTimeout(() => {
                    setLaterState((prev) => {
                        const base = prev.transition === transition ? prev.overrides : {};
                        return { transition, overrides: { ...base, [move.key]: stop } };
                    });
                }, i * hopMs));
            });
        }

        timersRef.current = timers;
        return () => timers.forEach(clearTimeout);
    }, [transition, moving, hopMs]);

    const merged: Record<string, RunnerSpot> = { ...initialOverrides };
    if (laterState.transition === transition) Object.assign(merged, laterState.overrides);
    return merged;
}

/** Where a play's result pops: just above the batter, on the line from the mound to the plate, so
 *  it lands where the swing die did and the runners leave from under it. */
const PLATE_FLASH_SPOT = lerpSpot(DEFENSE_SPOTS.pitcher, HOME, 0.55);

const FLASH_SHELL = `
    absolute left-1/2 z-30 -translate-x-1/2
    pointer-events-none select-none whitespace-nowrap max-w-[calc(100%-1rem)]
    rounded-control border font-display uppercase shadow-overlay
    transition-[opacity,transform] duration-300 ease-out
`;

/** The half-inning changeover, shown on the play-less break frame: a caret + inning number that
 *  flips from the half just finished to the half about to start as the bases clear. `▲` = top
 *  (visitors bat), `▼` = bottom (home bats); when the inning number itself changes (a bottom half
 *  ending) the digit rolls up to the next one. Driven by `phase` so it tracks playback speed —
 *  the outgoing half holds through "result", then flips on "runners" as the bases clear. */
function HalfInningFlash({ brk, phase, visible }: {
    brk: NonNullable<FrameTransition["halfInningBreak"]>;
    phase: PlayPhase;
    visible: boolean;
}) {
    const flipped = phase === "runners" || phase === "settle";
    const isTop = flipped ? brk.toIsTop : brk.fromIsTop;
    const inningChanges = brk.fromInning !== brk.toInning;

    return (
        <div
            key={`brk-${brk.toInning}-${brk.toIsTop}`}
            aria-hidden={!visible}
            className={`
                ${FLASH_SHELL} top-[6%]
                flex items-center gap-2 px-4 py-1.5 text-sm
                bg-(--background-secondary)/95 border-(--divider) text-(--primary)
                ${visible ? "opacity-100 translate-y-0 result-pop" : "opacity-0 -translate-y-2"}
            `}
        >
            <FaCaretUp
                className="text-(--live) transition-transform duration-500 ease-out"
                style={{ transform: isTop ? "rotate(0deg)" : "rotate(180deg)" }}
            />
            <span className={`inline-block h-[1.15em] overflow-hidden tabular-nums ${SLANT_ROOM_CLASS}`}>
                <span
                    className="block transition-transform duration-500 ease-out"
                    style={{ transform: flipped && inningChanges ? "translateY(-50%)" : "translateY(0)" }}
                >
                    <span className="block h-[1.15em] leading-[1.15em]">{ordinal(brk.fromInning)}</span>
                    <span className="block h-[1.15em] leading-[1.15em]">{ordinal(brk.toInning)}</span>
                </span>
            </span>
        </div>
    );
}

/** Temporary badge announcing what's resolving — a play result ("Double", "Home Run",
 *  "Strikeout"), a runner-only beat on a sim ("Stolen Base", "Extra Base" — see
 *  `transition.beatLabel`), or the inning changeover on the half-inning break (see
 *  `HalfInningFlash`). Visible for the stretch of the phase machine where the field is actually
 *  animating, then it fades. Absent entirely outside playback (`phase` stays "idle" when there's
 *  nothing to reveal), so a plain live view never shows it. */
function ResultFlash({ play, phase, transition, isFocused }: { play: PlayEntry | undefined; phase: PlayPhase; transition?: FrameTransition; isFocused: boolean }) {
    const visible = phase === "result" || phase === "runners";

    // The half-inning-break frame carries no `play` — flip the inning arrow instead.
    if (!play && transition?.halfInningBreak) {
        return <HalfInningFlash brk={transition.halfInningBreak} phase={phase} visible={visible} />;
    }

    // A runner-only beat (a sim's pre-pitch steal or post-hit extra-base send) has no `play` of
    // its own — the flash reads its `beatLabel` so the animation isn't silent.
    const beatLabel = !play ? transition?.beatLabel : undefined;
    if (!play && !beatLabel) return null;

    const isBig = !!play && transition?.severity === "big";
    const label = play
        ? (isBig && play.isScoringPlay && !/[!?]$/.test(play.event) ? `${play.event}!` : play.event)
        : beatLabel;
    // A caught-stealing / thrown-out beat gets the accent border so a negative result reads
    // differently from a clean steal or extra base.
    const negativeBeat = !play && !!transition?.moves.some((m) => m.kind === "out");
    const key = play ? play.id : `beat-${transition?.fromIndex}-${transition?.toIndex}`;

    return (
        <div
            key={key}
            aria-hidden={!visible}
            // A play's result pops at the plate, where its die landed; a runner-only beat (its die on
            // the mound) keeps the top of the field.
            style={play ? { top: `${PLATE_FLASH_SPOT[1]}%` } : undefined}
            className={`
                ${FLASH_SHELL}
                ${play ? "-translate-y-1/2" : `top-[6%] ${visible ? "translate-y-0" : "-translate-y-2"}`}
                ${visible ? "opacity-100 result-pop" : "opacity-0"}
                ${isBig
                    ? "bg-(--live) border-(--live) text-white text-base px-5 py-2"
                    : `bg-(--background-secondary)/95 text-(--primary) text-xs px-3.5 py-1.5 ${negativeBeat ? "border-(--live)" : "border-(--divider)"}`}
            `}
        >
            {isFocused && <FocusAnchor />}
            <FitText as="span" className="block" minScale={0.7}>{label}</FitText>
        </div>
    );
}

/** Pins a sim die to the left of the player marker it sits inside (the marker's wrapper is the
 *  positioned ancestor), vertically centered on the card. The negative z-index keeps it behind
 *  that marker if they overlap, while the wrapper's own layer keeps it above the runners. */
function DieDock({ isFocused, children }: {
    /** The board's focus is on this die (`BoardFocus`). */
    isFocused: boolean;
    children: ReactNode;
}) {
    return (
        <div className="absolute right-full top-1/2 -z-10 -translate-y-1/2 pr-1">
            <div className="relative">
                {isFocused && <FocusAnchor />}
                {children}
            </div>
        </div>
    );
}

type DefenseZone = "OF" | "IF" | "CA";

/** Which defense total a throw on the bases tests (see `SimRunnerRolls`). */
const ZONE_BY_RUNNER_ROLL: Record<RunnerRoll["kind"], DefenseZone> = { steal: "CA", advance: "OF", double_play: "IF" };

/** Where each defense total is etched (`at`, box %, the label's center), on the ground it covers,
 *  and how far it's tipped back onto that ground (`tilt`, degrees). The stands look down steeply at
 *  the plate and shallowly at the outfield, so the farther a label is, the more it lies back.
 *  - OF: out on the outfield grass, as deep as `OF_DEEPEST_Y` when the score track leaves it in
 *    view. Collapsed, the deep outfield tucks under the track (`GameBoard`'s `OUTFIELD_TUCK`, all of
 *    it on a narrow board; `--field-top-cover` says how much), so it's never higher than `at`, the
 *    grass just past the infield dirt, which always shows.
 *  - IF: the infield dirt behind second, or in front of it with a runner there
 *    (`IF_SPOT_RUNNER_ON_SECOND`), whose card would cover it.
 *  - CA: the foul grass behind the plate on the third-base side, clear of the hitter's card, which
 *    covers the plate's dirt circle. */
const ZONE_SPOTS: Record<DefenseZone, { at: readonly [number, number]; tilt: number }> = {
    OF: { at: [49.9, 5.5], tilt: 60 },
    IF: { at: [49.9, 13], tilt: 54 },
    CA: { at: [32.5, 92], tilt: 36 },
};

/** The IF etching's spot with a runner on second: on the dirt in front of the bag, below the
 *  runner's card and short of the pitcher's. */
const IF_SPOT_RUNNER_ON_SECOND = { at: [49.9, 27] as const, tilt: 50 };

/** The deepest the OF etching goes: well out on the grass, short of the center fielder's tag. */
const OF_DEEPEST_Y = -8;

/** The OF etching's `top`: as deep as the score track leaves in view (with room for the label),
 *  between `OF_DEEPEST_Y` and its spot just past the dirt. A `top` % is of the box's height, which
 *  is what `FIELD_ART_HEADROOM` (the outfield above the box) is a share of. */
const OF_TOP = `clamp(${OF_DEEPEST_Y}%, var(--field-top-cover, 0px) - ${FIELD_ART_HEADROOM * 100}% + 1.25em, ${ZONE_SPOTS.OF.at[1]}%)`;

/** Lays a label back onto the ground by `tilt` degrees, tipped away from the viewer, so it's
 *  shorter than it's wide and its top edge sits a touch farther off. */
const groundTilt = (tilt: number) => `perspective(32em) rotateX(${tilt}deg)`;

/** The fielding side's OF / IF / CA defense totals, each etched into the part of the field it
 *  covers (`ZONE_SPOTS`) and tipped back onto the ground, so they read as part of the field rather
 *  than a panel on it. While a throw on the bases tests one of them (`litZone`), that one darkens
 *  and the others fade. With `onToggleExpanded` each etching is a button that brings out every
 *  fielder. Null when there's no rating to show. */
function DefenseSummary({
    defense, cardMap, expanded, litZone, onToggleExpanded, isSecondTaken = false,
}: {
    defense: DefenseAlignment;
    /** A runner stands on second, over the IF etching's usual spot. */
    isSecondTaken?: boolean;
    cardMap: CardMap;
    expanded: boolean;
    litZone?: DefenseZone | null;
    onToggleExpanded?: () => void;
}) {
    const ratingFor = (slot: keyof DefenseAlignment): number | null => {
        const player = defense[slot];
        const card = cardMap[resolveCardKey(player?.id, "H") ?? ""]?.card;
        return defenseAtPosition(card?.positions_and_defense, DEFENSE_POSITIONS[slot]);
    };

    const sumFor = (positions: readonly string[]): number | null => {
        const slots = (Object.keys(DEFENSE_POSITIONS) as (keyof DefenseAlignment)[])
            .filter((slot) => positions.includes(DEFENSE_POSITIONS[slot]));
        const ratings = slots.map(ratingFor).filter((rating): rating is number => rating != null);
        return ratings.length ? ratings.reduce((total, rating) => total + rating, 0) : null;
    };

    const totals: Record<DefenseZone, number | null> = {
        OF: sumFor(OF_POSITIONS),
        IF: sumFor(IF_POSITIONS),
        CA: ratingFor("catcher"),
    };

    if (Object.values(totals).every((value) => value == null)) return null;

    const action = expanded ? "Show battery only" : "Show all fielders";
    const etch = "field-etched whitespace-nowrap font-display-upright text-[clamp(13px,3cqw,24px)] uppercase leading-none";

    return (
        <>
            {(Object.keys(ZONE_SPOTS) as DefenseZone[]).map((zone) => {
                const value = totals[zone];
                const label = `${zone} ${value == null ? "–" : `${value >= 0 ? "+" : ""}${value}`}`;
                const state = litZone === zone ? "field-etched-lit" : litZone ? "field-etched-dim" : "";
                const spot = zone === "IF" && isSecondTaken ? IF_SPOT_RUNNER_ON_SECOND : ZONE_SPOTS[zone];
                return (
                    <div
                        key={zone}
                        className="absolute transition-[top,transform] duration-300 ease-out"
                        style={{ ...atPercent(spot.at), ...(zone === "OF" && { top: OF_TOP }), transform: `translate(-50%, -50%) ${groundTilt(spot.tilt)}` }}
                    >
                        {onToggleExpanded ? (
                            <button
                                type="button"
                                onClick={onToggleExpanded}
                                aria-label={`${zone} ${value ?? "none"}. ${action}`}
                                title={action}
                                className={`${etch} ${state} cursor-pointer px-1 py-0.5`}
                            >
                                {label}
                            </button>
                        ) : (
                            <div className={`${etch} ${state}`}>{label}</div>
                        )}
                    </div>
                );
            })}
        </>
    );
}

/** Plain-text recap of the most recent completed play, tucked into the field's bottom-right
 * corner. Its wrapper spans from the field's horizontal center
 * (roughly where the batter stands) to the right edge, so the box widens with its parent
 * instead of being pinned to a fixed fraction. Clamped to three lines so a wordy description
 * never pushes into the field art. */
function LastPlaySummary({ play }: { play: PlayEntry }) {
    const description = play.description?.trim();
    if (!description && !play.event) return null;

    return (
        <div className="w-full rounded-card border border-(--divider) bg-(--background-secondary)/30 px-2 py-1 text-right text-[10px] leading-snug text-(--primary)">
            <p className="line-clamp-3">
                {play.event && <span className="font-bold text-(--primary)">{play.event}</span>}
                {description && description !== play.event && <span className="ml-0.5">{description}</span>}
            </p>
        </div>
    );
}

/** The field's bottom corners, which hold its controls. A host can lift them (`--field-corner-lift`)
 *  and push them out past the field's sides (`--field-corner-reach`); see `GameBoard`. */
const CORNER_CLASS = "absolute z-20 flex items-end gap-2 transition-[bottom,left,right] duration-300 ease-out";
const CORNER_BOTTOM = "var(--field-corner-lift, 0px)";
const CORNER_OUTSET = "calc(-1 * var(--field-corner-reach, 0px))";
const CORNER_RIGHT_STYLE = { bottom: CORNER_BOTTOM, right: CORNER_OUTSET };
const CORNER_LEFT_STYLE = { bottom: CORNER_BOTTOM, left: CORNER_OUTSET };

/** A marker's own layer for the waiting-to-roll bob (`.field-roller-up`), inside the wrapper that
 *  places and scales it, so the bob never fights those transforms. */
function RollerUp({ isUp, isFramed, children }: {
    isUp: boolean;
    /** The other player's roll is waited on: they have no die out yet, so the brackets go on whoever
     *  rolls it. Outside the bob, so the frame holds still. */
    isFramed: boolean;
    children: ReactNode;
}) {
    return (
        <div className="relative">
            {isUp && isFramed && <FocusAnchor />}
            <div className={isUp ? "field-roller-up" : undefined}>{children}</div>
        </div>
    );
}

/** A hand-thrown die at its dock: on the host's throw when it keeps one, else on its own. */
function HandDieAt({ label, input, toss, onRoll }: { label: string; input: HandTossInput; toss?: HandToss; onRoll?: () => void }) {
    return toss
        ? <HandDieFace label={label} value={input.value} isBusy={input.isBusy} onRoll={onRoll} toss={toss} />
        : <HandDie label={label} {...input} onRoll={onRoll} />;
}

export default function GameField({ game, cardMap, onCardSelect, expanded = false, onToggleExpanded, isLoadingCards, transition, pendingPlay, phase = "idle", lastPlay, advantage, isDimmed = false, playbackSpeed, onPlayClick, rollPrompt, rollerUp, focus, swingChart, isHandThrown = false, handTosses, hideFieldArt = false, corner, cornerLeft, drawer, zoom = 1, plopIn = false, className = "" }: GameFieldProps) {
    const situation = game.situation;
    // A prompt only stands in while nothing is animating; once a play resolves the toss takes over.
    const prompt = pendingPlay ? undefined : rollPrompt;
    // A game people play keeps one die at each dock from the tap through the play it decides, so a
    // throw started on the tap carries on while the play loads, and only the die that was waited on
    // is thrown (the pitch die just holds its face through the swing).
    const handInputs = handTossInputs(rollPrompt, pendingPlay);
    // The defense total a throw on the bases is testing, waiting on its die or playing out.
    const runnerRollKind = prompt?.throw?.kind ?? transition?.runnerRolls?.[0]?.kind;
    const litZone = runnerRollKind ? ZONE_BY_RUNNER_ROLL[runnerRollKind] : null;
    const isRollerFramed = !!focus?.isWaiting;
    const isDieFocused = (die: "pitch" | "swing") => focus?.target === die && !focus.isWaiting;
    const pitchDie = isHandThrown
        ? (
            <HandDieAt label="Pitch" input={handInputs.pitch} toss={handTosses?.pitch} onRoll={prompt?.kind === "pitch" ? prompt.onRoll : undefined} />
        )
        : <SimFieldDie kind="pitch" pendingPlay={pendingPlay} phase={phase} speed={playbackSpeed} />;

    // Markers mounted during the plop window get the drop; the class comes off once everyone has
    // landed so later arrivals use their own entrances.
    const [isPlopping, setIsPlopping] = useState(plopIn);
    useEffect(() => {
        if (!plopIn) return;
        const timer = window.setTimeout(() => setIsPlopping(false), FIELD_PLOP_MS);
        return () => window.clearTimeout(timer);
    }, [plopIn]);
    const plopClass = isPlopping ? "field-plop" : "";
    // if (!situation) return null;

    // The fielding side is whichever team isn't batting — used for the pitcher's line score.
    const fieldingSide = situation?.isTop ? game.home : game.away;
    const pitcherLine = fieldingSide.boxscore?.pitching.find((line) => line.id === situation?.pitcher?.id);
    const defense = situation?.defense;

    const occupants = useMemo(
        () => buildFieldOccupants(situation, transition, pendingPlay, phase),
        [situation, transition, pendingPlay, phase],
    );
    // Exit hold covers the longest possible base-running path (plate→home, 4 hops) plus a fade
    // tail, so a runner scoring or getting thrown out has time to finish the whole trip and fade
    // before `usePresenceList` drops them — this is a JS-side mirror of that timing, not a second
    // source of truth for how long the actual CSS transitions run.
    const presentOccupants = usePresenceList(occupants, BASE_HOP_MS * 4 + 300);
    const hopMs = BASE_HOP_MS / (playbackSpeed ?? 1);
    const pathOverrides = useRunnerMovement(transition, phase, hopMs);

    return (
        <div className={`@container relative w-full ${className}`}>
            {/* The top padding is the art's deep outfield, where the outfielders stand when the
                field is expanded. Expanded also pads the bottom for the catcher; that padding's
                transition is what makes the expand/collapse feel like the field is growing rather
                than snapping to a new size. */}
            <div className={`relative px-1 transition-[padding] duration-300 ease-out ${expanded ? "pb-12" : "pb-0"}`} style={{ paddingTop: `calc(${FIELD_ART_HEADROOM_PADDING} * ${zoom})` }}>
                {/* Zoomed, the box overhangs both sides equally, so home stays centered; the
                    summaries below stay pinned to the host's own corners. */}
                {/* Always its own stacking group (`isolate`), so muting it with a filter while a
                    roll is read on the cards never reorders it against the corners above it */}
                <div
                    className={`relative isolate aspect-703/369 w-full overflow-visible transition-[width,margin,filter] duration-300 ease-out ${isDimmed ? "brightness-[0.85] saturate-[0.55]" : ""}`}
                    style={{ width: `${zoom * 100}%`, marginLeft: `${(1 - zoom) * 50}%` }}
                >
                    {!hideFieldArt && <FieldArt />}

                    {/* Etched into the ground, so under every player. */}
                    {defense && (
                        <DefenseSummary
                            defense={defense}
                            cardMap={cardMap}
                            expanded={expanded}
                            litZone={litZone}
                            onToggleExpanded={onToggleExpanded}
                            isSecondTaken={!!situation?.bases.second}
                        />
                    )}

                    {/* Defense — the battery is always mounted; the rest of the alignment stays
                        mounted too (so it can fade/scale in instead of popping in) but is hidden
                        and inert until expanded. */}
                    {defense && (Object.keys(DEFENSE_SPOTS) as (keyof DefenseAlignment)[])
                        .map((slot) => {
                            const player = defense[slot];
                            if (!player) return null;
                            const isBattery = slot === "pitcher";
                            const isVisible = expanded || isBattery;
                            return (
                                <div
                                    key={slot}
                                    aria-hidden={!isVisible}
                                    className={`absolute -translate-x-1/2 -translate-y-1/2 transition-[opacity,transform] duration-300 ease-out ${
                                        isVisible ? "opacity-100 scale-100" : "pointer-events-none scale-75 opacity-0"
                                    } ${isVisible ? plopClass : ""}`}
                                    style={{ ...atPercent(DEFENSE_SPOTS[slot]), zIndex: isBattery ? FIELD_Z.battery : undefined, ...plopDelay(isBattery ? 0 : 1) }}
                                >
                                    {isBattery ? (
                                        <>
                                            <RollerUp isUp={rollerUp === "pitcher"} isFramed={isRollerFramed}>
                                            <FieldMarker
                                                player={player}
                                                role="P"
                                                cardMap={cardMap}
                                                onCardSelect={onCardSelect}
                                                isLoadingCards={isLoadingCards}
                                                tone="defense"
                                                detailStat1Category="defense"
                                                fieldPosition={DEFENSE_POSITIONS[slot]}
                                                liveIp={pitcherLine?.inningsPitched}
                                                backgroundSettings="bg-secondary"
                                                hasAdvantage={advantage === "pitcher"}
                                                grounded
                                            />
                                            </RollerUp>
                                            <DieDock isFocused={isDieFocused("pitch")}>{pitchDie}</DieDock>
                                        </>
                                    ) : (
                                        // The rest of the defense is a small tag, so the battery,
                                        // the batter and the runners stay the cards that stand out.
                                        <div className="origin-bottom" style={{ transform: `scale(${fielderDepthScale(DEFENSE_SPOTS[slot][1])})` }}>
                                            <FielderMarker
                                                player={player}
                                                position={DEFENSE_POSITIONS[slot]}
                                                cardMap={cardMap}
                                                onCardSelect={onCardSelect}
                                                isLoadingCards={isLoadingCards}
                                            />
                                        </div>
                                    )}
                                </div>
                            );
                        })}

                    {/* Pitcher without an alignment (sim, or a defense the feed hasn't set yet). */}
                    {!defense && situation?.pitcher && (
                        <div className={`absolute -translate-x-1/2 -translate-y-1/2 ${plopClass}`} style={{ ...atPercent(DEFENSE_SPOTS.pitcher), zIndex: FIELD_Z.battery }}>
                            <RollerUp isUp={rollerUp === "pitcher"} isFramed={isRollerFramed}>
                            <FieldMarker
                                player={situation.pitcher}
                                role="P"
                                cardMap={cardMap}
                                onCardSelect={onCardSelect}
                                isLoadingCards={isLoadingCards}
                                tone="defense"
                                detailStat1Category="defense"
                                liveIp={pitcherLine?.inningsPitched}
                                hasAdvantage={advantage === "pitcher"}
                                grounded
                            />
                            </RollerUp>
                            <DieDock isFocused={isDieFocused("pitch")}>{pitchDie}</DieDock>
                        </div>
                    )}

                    {/* Runners + batter, one identity-keyed list. A player keeps the same DOM node
                        (and so animates via `left`/`top` rather than unmount/remount) whenever
                        they're the same person across renders — most valuably, the batter card
                        already sitting at the plate IS the runner card that slides to first on a
                        single or walk, because both use the same `runnerKey`. A multi-base move
                        (double, triple, scoring from first) is stepped through its intermediate
                        bases by `pathOverrides` rather than left to a straight-line CSS
                        interpolation, so the card visibly rounds each base instead of cutting
                        across the infield — the position transition duration matches one hop
                        (`BASE_HOP_MS`) so each leg of a multi-base run reads as a distinct step. */}
                    {presentOccupants.map((occ) => {
                        // Still stepping through `pathOverrides` = still mid-run on a real advance.
                        const isMidPath = pathOverrides[occ.key] !== undefined;
                        const renderSpot = pathOverrides[occ.key] ?? occ.spot;

                        // A retirement's exit choreography ("poof" / "drift", set in
                        // `buildFieldOccupants`) only plays once the result has been revealed —
                        // through the "pitch" beat everyone still stands where they were at first
                        // pitch. After the frame commits the occupant is "leaving" and we keep
                        // playing it out until the presence list drops it.
                        const exiting = !!occ.exit
                            && (phase === "result" || phase === "runners" || phase === "settle" || occ.presence === "leaving");

                        let [x, y] = SPOTS[renderSpot];
                        if (exiting && occ.exit === "drift" && occ.driftTo) {
                            // Batter grounds/flies out → a step up the first-base line. Runner
                            // gunned down advancing → a break toward the next base. Then they fade.
                            [x, y] = lerpSpot(SPOTS[occ.spot], SPOTS[occ.driftTo], occ.spot === "plate" ? 0.4 : 0.45);
                        }

                        // The next hitter walks in from the third-base side rather than fading in
                        // on the spot — paired with the outgoing batter's prompt exit above.
                        const walkingIn = occ.presence === "entering" && occ.spot === "plate";
                        if (walkingIn) x -= 16;

                        // A retired runner with no exit of their own (stranded at inning's end)
                        // still reads as "tagged" where they stood.
                        const taggedOut = occ.isOut && !occ.exit && occ.presence === "present" && !isMidPath;

                        const posDur = walkingIn ? 450 : occ.exit === "drift" ? 600 : hopMs;
                        const opacityDur = occ.exit === "poof" ? 200 : occ.exit === "drift" ? 520 : 300;

                        const stateClass = occ.presence === "entering"
                            ? (walkingIn ? "opacity-0" : "opacity-0 scale-90")
                            : exiting
                                ? (occ.exit === "poof" ? "opacity-0 scale-95"
                                    : occ.spot === "plate" ? "opacity-0 scale-90"
                                    : "opacity-0 scale-90 grayscale")
                                : occ.presence === "leaving"
                                    ? (occ.isOut ? "opacity-0 scale-75 grayscale" : "opacity-0 scale-110")
                                    : taggedOut ? "opacity-50 scale-90 grayscale"
                                    : "opacity-100 scale-100";

                        // The hitter this play resolves — they carry the advantage glow with them as
                        // they leave the plate (the swing die stays at the plate, below).
                        const isPendingBatter = pendingPlay?.batterId != null && String(occ.player.id) === String(pendingPlay.batterId);
                        // Who holds the hitter's advantage: that hitter while a play resolves, else the one
                        // at the plate (a game people play shows the pitch's advantage before the swing,
                        // with no play yet)
                        const isAdvantageBatter = pendingPlay ? isPendingBatter : situation?.batter?.id != null && String(occ.player.id) === String(situation.batter.id);

                        return (
                            <div
                                key={occ.key}
                                style={{
                                    left: `${x}%`,
                                    top: `${y}%`,
                                    zIndex: renderSpot === "plate" ? FIELD_Z.battery : FIELD_Z.runner,
                                    transitionDuration: `${posDur}ms, ${posDur}ms, ${opacityDur}ms, 300ms`,
                                    ...plopDelay(PLOP_ORDER[occ.spot]),
                                }}
                                className={`
                                    absolute -translate-x-1/2 -translate-y-1/2
                                    transition-[left,top,opacity,transform] ease-in-out
                                    ${stateClass}
                                    ${occ.presence === "leaving" ? "" : plopClass}
                                `}
                            >
                                <RollerUp isUp={rollerUp === "batter" && occ.spot === "plate" && occ.presence === "present"} isFramed={isRollerFramed}>
                                    <FieldMarker
                                        player={occ.player}
                                        role="H"
                                        cardMap={cardMap}
                                        onCardSelect={onCardSelect}
                                        isLoadingCards={isLoadingCards}
                                        tone="offense"
                                        detailStat1Category="hr"
                                        hasAdvantage={advantage === "hitter" && isAdvantageBatter}
                                        grounded
                                    />
                                </RollerUp>
                            </div>
                        );
                    })}

                    {/* The swing die stays put at the plate (same width as a marker, so the dock
                        lines up) rather than riding the hitter around the bases. A game people play
                        keeps it mounted, so the throw started on the tap lands on the play's roll. */}
                    {(isHandThrown ? !!situation?.batter : presentOccupants.some((occ) => pendingPlay?.batterId != null && String(occ.player.id) === String(pendingPlay.batterId))) && (
                        <div
                            className="absolute -translate-x-1/2 -translate-y-1/2 w-18 @[380px]:w-24 @[520px]:w-30 @[650px]:w-40 h-px pointer-events-none"
                            style={{ left: `${SPOTS.plate[0]}%`, top: `${SPOTS.plate[1]}%`, zIndex: FIELD_Z.die }}
                        >
                            <DieDock isFocused={isDieFocused("swing")}>
                                {isHandThrown ? (
                                    <HandDieAt label="Swing" input={handInputs.swing} toss={handTosses?.swing} onRoll={prompt?.kind === "swing" ? prompt.onRoll : undefined} />
                                ) : (
                                    <SimFieldDie kind="swing" pendingPlay={pendingPlay} phase={phase} speed={playbackSpeed} />
                                )}
                            </DieDock>
                        </div>
                    )}

                    {/* The chart the swing is rolled on, beside the batter opposite the die: the die
                        lands, the marker stops on its face, the result pops above, and the runners
                        leave from here, so the eye stays at the plate for the whole swing. */}
                    {swingChart && situation?.batter && (
                        <div
                            className="absolute -translate-x-1/2 -translate-y-1/2 w-18 @[380px]:w-24 @[520px]:w-30 @[650px]:w-40 h-px pointer-events-none"
                            style={{ left: `${SPOTS.plate[0]}%`, top: `${SPOTS.plate[1]}%`, zIndex: FIELD_Z.die }}
                        >
                            <div className="absolute left-full top-1/2 -translate-y-1/2 pl-1.5 result-pop">
                                <div className="relative w-20 @[380px]:w-24 @[520px]:w-28 @[650px]:w-32 rounded-plate bg-(--background-primary)/80 p-0.5">
                                    {focus?.target === "chart" && <FocusAnchor />}
                                    <ChartFaceStrip chart={swingChart.chart} die={swingChart.die} roll={swingChart.roll} result={swingChart.result} className="h-2.5 @[520px]:h-3" />
                                </div>
                            </div>
                        </div>
                    )}

                    <ResultFlash play={pendingPlay} phase={phase} transition={transition} isFocused={focus?.target === "result"} />

                    {/* Big, unmissable play prompt — a finished sim otherwise just sits parked on
                        the first pitch with nothing on the field itself hinting that pressing play
                        is what reveals the game. Centered over the diamond, above every marker
                        (z-40); its overlay shadow keeps it legible over whatever is behind it. */}
                    {onPlayClick && (
                        <div className="absolute inset-0 z-40 flex items-center justify-center pointer-events-none">
                            <button
                                type="button"
                                onClick={onPlayClick}
                                aria-label="Play sim"
                                className="
                                    pointer-events-auto group
                                    flex h-16 w-16 items-center justify-center rounded-full
                                    bg-(--showdown-blue-fill) text-white shadow-overlay
                                    cursor-pointer transition-transform duration-150 ease-out
                                    hover:scale-110 active:scale-95
                                "
                            >
                                <FaPlay size={22} className="translate-x-0.5" />
                            </button>
                        </div>
                    )}
                </div>

                {/* Sim steal / extra-base / double-play dice, floated over the middle of the diamond
                    (the mound) for the length of the beat so the roll is where the eye already is.
                    Above every marker (z-30), below the play prompt (z-40); keyed on the beat so
                    each new roll pops in fresh. */}
                {/* A throw on a runner waiting on its die, in the same spot its roll will play out. */}
                {prompt?.throw && (
                    <div
                        className="absolute z-30 -translate-x-1/2 -translate-y-1/2 result-pop"
                        style={atPercent(DEFENSE_SPOTS.pitcher)}
                    >
                        <PendingRunnerRoll attempt={prompt.throw} onRoll={prompt.onRoll} isBusy={prompt.isBusy} focus={focus} />
                    </div>
                )}

                {transition?.runnerRolls && (
                    <div
                        key={`runner-rolls-${transition.toIndex}`}
                        className="absolute z-30 -translate-x-1/2 -translate-y-1/2 result-pop"
                        style={atPercent(DEFENSE_SPOTS.pitcher)}
                    >
                        <SimRunnerRolls rolls={transition.runnerRolls} beatId={`beat-${transition.toIndex}`} phase={phase} speed={playbackSpeed} plateDice={isHandThrown ? 0 : 2} isFramed={focus?.target === "throw"} />
                    </div>
                )}

                {/* Raised clear of a host's cards over the field's bottom edge (`GameBoard`'s
                    `--field-corner-lift`) */}
                {corner ? (
                    <div className={CORNER_CLASS} style={CORNER_RIGHT_STYLE}>{corner}</div>
                ) : lastPlay && (
                    <div className="absolute bottom-0 left-3/4 right-0 pl-1">
                        <LastPlaySummary play={lastPlay} />
                    </div>
                )}
                {cornerLeft && (
                    <div className={CORNER_CLASS} style={CORNER_LEFT_STYLE}>{cornerLeft}</div>
                )}
                {drawer && <div className="absolute inset-x-0 bottom-0 z-40">{drawer}</div>}
            </div>
        </div>
    );
}
