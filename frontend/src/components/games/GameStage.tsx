/**
 * @fileoverview The game screen's layout: the top bar, the `GameBoard` and a rail of tabs holding
 * the play-by-play, box score and game info. Purely presentational over the current playback frame,
 * so any host with a `GameTimeline` can use it. What differs between hosts arrives as slots: the
 * box score panel, the top bar's controls and anything under the bar.
 */
import { useCallback, useContext, useMemo, useRef, useState, type Key, type ReactNode } from "react";
import { FaRing } from "react-icons/fa";
import { FaArrowRightArrowLeft, FaGear, FaStar } from "react-icons/fa6";

import type { ShowdownBotCardAPIResponse } from "../../api/showdownBotCard";
import { bannerTokens, NEUTRAL_TEAM_COLOR, NEUTRAL_TEAM_COLOR_SECONDARY } from "../../functions/colors";
import type { GameView } from "../../domain/game";
import { advantageSideOf, type AdvantageSide, type PlayEntry } from "../../domain/play";
import type { RunnerRoll } from "../../domain/timeline";
import { FIELD_TOSS_MS, HAND_DIE_REVEAL_MS, useDieToss } from "../../hooks/useDieToss";
import type { GamePlaybackControls, GamePlaybackState } from "../../hooks/useGamePlayback";
import { useGamePacing } from "../../hooks/useGamePacing";
import { useHandToss, type HandToss } from "../../hooks/useHandToss";
import { useHasHeld } from "../../hooks/useHasHeld";
import { useIsWiderThan } from "../../hooks/useIsWiderThan";
import { useMediaQuery } from "../../hooks/useMediaQuery";
import { useResizablePanel } from "../../hooks/useResizablePanel";
import { CardDetail } from "../cards/CardDetail";
import BackButton from "../shared/BackButton";
import { Eyebrow } from "../shared/Eyebrow";
import { Heading } from "../shared/Heading";
import { Modal } from "../shared/Modal";
import { ResizeHandle } from "../shared/ResizeHandle";
import { Tabs as TabButtons, type TabItem } from "../shared/Tabs";
import { buttonVariantClass } from "../shared/buttonStyles";
import FocusFrame, { FocusAnchor, type BoardFocus } from "./FocusFrame";
import GameBoard, { NARROW_FIELD_ZOOM, type BoardSpotlight } from "./GameBoard";
import { LineupUpContext } from "./lineupUpContext";
import { lineupUp, withLineupDefense } from "../../domain/lineup";
import ScoreboardIsland, { type TeamAnnouncement, type TeamStatus } from "./ScoreboardIsland";
import { GameScoreTrack, LastPlayLine } from "./GameBoardPanels";
import GameField, { type RollPrompt } from "./GameField";
import GameLinescore from "./GameLinescore";
import { handTossInputs, isDieShown, type BoardDie } from "./boardDie";
import GameSettingsModal from "./GameSettingsModal";
import GameMatchup, { MatchupSide, type MatchupRollDice, type MatchupRollFocus, type MatchupTeamFrame } from "./GameMatchup";
import { cardKeyOf, MatchupCardImagesContext } from "./matchupCardImages";
import MatchupCenterPanel from "./MatchupCenterPanel";
import { plateAppearanceSteps, runnerRollKey } from "./plateAppearanceSteps";
import PlayByPlayLog from "./PlayByPlayLog";
import { resolveMatchup } from "./resolveMatchup";
import GameFinalSummary from "./detail/GameFinalSummary";
import ScoreHeader from "./detail/ScoreHeader";
import TopBarButton from "./detail/TopBarButton";
import type { StrategyBoardSlots } from "./strategy/strategyBoard";
import type { GameStageState, RailTab } from "./useGameStage";

/** A phone's tabs: the field, then the rail's panels, each taking the whole page. */
type PhoneTab = 'field' | RailTab;
const FIELD_TAB: TabItem<PhoneTab> = { id: 'field', label: 'Field' };

const RAIL_TABS: TabItem<RailTab>[] = [
    { id: 'playbyplay', label: 'Plays' },
    { id: 'boxscore', label: 'Box Score' },
    { id: 'info', label: 'Info' },
];

/** Room for two full cards along the bottom edge. Narrower than this the board stacks. */
const WIDE_BOARD_MIN_WIDTH = 736;

/** The rail sits beside the board from `md` up, resized by its width with the board keeping enough
 *  room to stay usable. Below that a phone swaps between them with tabs (`PhoneTab`). */
const SIDE_RAIL_QUERY = '(width >= 48rem)';
const RAIL_MIN_WIDTH = 288;
const BOARD_MIN_WIDTH = 360;
const railMaxWidth = (container: number) => Math.min(960, container - BOARD_MIN_WIDTH);

/** With `splitsWideRail`, a rail at least this wide shows the plays and the box score side by side
 *  rather than as tabs. Opens at `SPLIT_RAIL_WIDTH` when that still leaves the board wide. */
const RAIL_SPLIT_MIN_WIDTH = 600;
const SPLIT_RAIL_WIDTH = 640;

const RAIL_PANEL_CLASS = 'min-h-0 flex-1 overflow-y-auto p-4 pb-[calc(1rem+var(--safe-bottom))] scrollbar-hide';

type GameStageProps = {
    stage: GameStageState;
    game: GameView;
    /** Plays revealed so far, newest first. */
    plays: PlayEntry[];
    playbackState: GamePlaybackState;
    playbackControls: GamePlaybackControls;
    isReplaying: boolean;
    /** Null hides the transport strip. */
    playbackBar: ReactNode;
    /** The label `ScoreHeader` shows once the game is final. */
    detailedState: string;
    cardMap: Record<string, ShowdownBotCardAPIResponse>;
    isLoadingCards: boolean;
    /** Opens parked on the first pitch (a sim, or a real game opened as a replay), so the field
     *  offers its big Play button. */
    isSim: boolean;
    /** Remounts the play log when the game changes, so its scroll position doesn't carry over. */
    gameKey: Key;
    title: string;
    /** Sits beside the title, e.g. a beta badge. */
    titleAccessory?: ReactNode;
    /** Set while a mode (a sim, a replay) owns the top bar: it fills with this color. */
    modeBarColor?: string;
    onBack: () => void;
    topBarStatus?: ReactNode;
    topBarActions?: ReactNode;
    boxScorePanels: ReactNode;
    /** Once the rail has the room, the plays and the box score sit side by side in it instead of
     *  behind tabs, and the rail opens that wide when the board stays wide beside it. */
    splitsWideRail?: boolean;
    /** The rail's Info tab. Left out, the tab is too. */
    infoPanel?: ReactNode;
    /** The player's next move, a thumb-sized button in the field's bottom-right corner beside
     *  `boardTools` on every board (a live game's roll, the same one the die on the field offers). */
    boardAction?: ReactNode;
    /** The game waits on a call this player makes from `boardAction` (its panel closed), so the
     *  board's focus goes to that button. */
    isActionDue?: boolean;
    /** Whose turn it is, grown out of the scoreboard (`ScoreboardIsland`) under the club the game
     *  is waiting on. `key` changes with the message, so a new one pops in. */
    boardTurn?: TeamStatus | null;
    /** The field's bottom-right corner on every board, e.g. the button that opens a live game's
     *  moves. */
    boardTools?: ReactNode;
    /** What each club just did (a strategy card, a substitution), dropped from under its side of
     *  the scoreboard (see `ScoreboardIsland`). */
    teamAnnouncements?: TeamAnnouncement[];
    /** Strategy cards on the board: the hand bottom left, its tray over the field, and played cards
     *  on the matchup (see `StrategyBoardSlots`). Hidden behind the recap. */
    strategy?: StrategyBoardSlots;
    /** A live game waiting on a die: see `GameField`'s `rollPrompt`. */
    rollPrompt?: RollPrompt;
    /** A live game's dice are thrown one at a time: see `GameField`'s `isHandThrown`. */
    isHandThrown?: boolean;
    /** A live game's pitch, rolled but not yet swung at. Passed once the field has caught up to it:
     *  from then its die is thrown (if it wasn't already), its winner shows a beat after the number,
     *  and card images hold on their commands meanwhile. One already made when the board opens
     *  shows straight away. */
    heldPitch?: { roll: number; advantage?: AdvantageSide };
    /** Shown on the board when no one is up yet, e.g. the probable pitchers. */
    preGamePanel?: ReactNode;
    /** Who plays each club (a username, or "CPU"). Given, the matchup cards are framed in the color
     *  of the club they play for in this game, with this and the club's name on the frame. */
    teamControllers?: Record<'away' | 'home', string>;
    className?: string;
    /** Host-owned modals. */
    children?: ReactNode;
};

export default function GameStage({
    stage, game: gameView, plays, playbackState, playbackControls, isReplaying, playbackBar, detailedState,
    cardMap, isLoadingCards, isSim, gameKey, title, titleAccessory, modeBarColor, onBack,
    topBarStatus, topBarActions, boxScorePanels, splitsWideRail = false, infoPanel, boardAction, isActionDue = false, boardTurn, boardTools, teamAnnouncements, strategy, rollPrompt, isHandThrown, heldPitch, preGamePanel, teamControllers, className, children,
}: GameStageProps) {
    const {
        selectedCard, setSelectedCard, isFieldExpanded, setIsFieldExpanded, railTab, setRailTab, railSide, swapRailSide, isPhoneFieldShown, setIsPhoneFieldShown,
        simPlayStarted, setSimPlayStarted, isRecapDismissed, setIsRecapDismissed,
    } = stage;
    const pacing = useGamePacing();
    const [isSettingsOpen, setIsSettingsOpen] = useState(false);
    const [boardRef, isWideBoard] = useIsWiderThan<HTMLDivElement>(WIDE_BOARD_MIN_WIDTH);
    /* A sim or live game doesn't send its defensive alignment, so it's filled in from the box score,
       which is what puts the defense totals and the full field of fielders on the board. */
    const game = useMemo(() => withLineupDefense(gameView), [gameView]);

    // From `md` up the plays/box score rail sits beside the board, on whichever side the user picked,
    // and can be dragged wider by its inner edge. Until then it keeps its CSS width. Below `md` it's a page of its own (see `PhoneTab`).
    const panesRef = useRef<HTMLDivElement>(null);
    const isSideRail = useMediaQuery(SIDE_RAIL_QUERY);
    const railResize = useResizablePanel({ storageKey: 'gameRailWidthPct:v1', edge: railSide === 'left' ? 'start' : 'end', containerRef: panesRef, defaultSize: null, minSize: RAIL_MIN_WIDTH, maxSize: railMaxWidth });
    // With `splitsWideRail`, the rail opens wide enough for two columns when the board stays wide
    // beside it, and splits whenever it is that wide (opened so, or dragged).
    const [measurePanes, hasRoomForSplit] = useIsWiderThan<HTMLDivElement>(WIDE_BOARD_MIN_WIDTH + SPLIT_RAIL_WIDTH);
    const setPanes = useCallback((element: HTMLDivElement | null) => {
        panesRef.current = element;
        return measurePanes(element);
    }, [measurePanes]);
    const [railRef, isRailWideEnoughToSplit] = useIsWiderThan<HTMLDivElement>(RAIL_SPLIT_MIN_WIDTH);
    const isRailSplit = splitsWideRail && isSideRail && isRailWideEnoughToSplit;
    const railWidth = !isSideRail ? undefined
        : railResize.size ?? (splitsWideRail && hasRoomForSplit ? SPLIT_RAIL_WIDTH : undefined);
    const showsBoard = isSideRail || isPhoneFieldShown;
    const showsRail = isSideRail || !isPhoneFieldShown;

    /* `ScoreHeader` and `GameScoreTrack` read `detailedState` off the `GameView` it's given, so the host's label rides
       along on a shallow-copied view rather than as a prop. It's a no-op on every non-terminal
       playback frame — those report `state: "LIVE"`, and `ScoreHeader` only reads `detailedState`
       once state is FINAL. */
    const headerView = { ...game, detailedState };

    /* The in-progress plate appearance, pinned atop the log. Only while the game is genuinely live
       at the cursor's position — a finished game has no "current" matchup, and scrubbing back to an
       earlier point (`isReplaying`) would otherwise pin that frame's on-deck batter as if it were
       happening now. */
    const currentMatchup = !isReplaying && game.state === "LIVE" && game.situation?.batter
        ? game.situation
        : undefined;

    /* The recap waits for the final frame to finish animating, so the last out still plays out on
       the field before it fades back behind the summary. */
    const isRecapAvailable = game.state === "FINAL" && !isReplaying && playbackState.phase === "idle";
    const showRecap = isRecapAvailable && !isRecapDismissed;

    /* Recap ⇄ Field toggle, docked in the center of the scoreboard under "Final". */
    const recapToggle = isRecapAvailable ? (
        <button
            type="button"
            onClick={() => setIsRecapDismissed((dismissed) => !dismissed)}
            className={`flex items-center gap-1.5 rounded-control px-2.5 py-1 text-[11px] font-semibold ${buttonVariantClass('secondary')}`}
        >
            {showRecap ? <FaRing size={10} /> : <FaStar size={10} />}
            {showRecap ? 'Show field' : 'Recap'}
        </button>
    ) : undefined;

    /* A swing that sends a runner for an extra base, or ends the half-inning, leaves the box empty
       until the next hitter steps in. The plate appearance isn't over for the matchup until then:
       its cards, chart and steps stay up through the send, read off the play just swung. */
    const lastPlay = plays[0];
    const swungPlay = game.state !== "FINAL" && game.situation && !game.situation.batter && lastPlay?.roll
        && lastPlay.inning === game.situation.inning && lastPlay.isTop === game.situation.isTop ? lastPlay : undefined;
    const matchupGame = useMemo<GameView>(
        () => swungPlay && game.situation
            ? { ...game, situation: { ...game.situation, batter: { id: swungPlay.batterId, name: swungPlay.batterName } } }
            : game,
        [game, swungPlay],
    );

    /* Who won the pitch roll, flagged on the matching cards from the moment the result reveals until
       the play commits — before that the dice are still in the air, and after it the cursor has
       moved on to the next plate appearance. The swing's result shows on the chart from the "read"
       beat; the field (and the throws on runners) reacts a beat later, from "result". */
    const isResultRevealed = playbackState.phase === "read" || playbackState.phase === "result" || playbackState.phase === "runners" || playbackState.phase === "settle";
    const situation = matchupGame.situation;
    const matchupKey = situation ? `${situation.inning}|${situation.isTop}|${situation.batter?.id}|${situation.pitcher?.id}` : null;
    /* A live game's held pitch is timed from when it shows on the board, not from when it came in,
       so one that arrived while the field was still playing out the last play is still thrown,
       read and zoomed into rather than having run its course unseen. */
    const heldPitchKey = heldPitch ? `${matchupKey}|${heldPitch.roll}` : null;
    const pitchRevealMs = HAND_DIE_REVEAL_MS + pacing.dieLands + pacing.pitchTotal;
    const isHeldPitchRevealed = useHasHeld(heldPitchKey, pitchRevealMs);
    const isHeldPitchRead = useHasHeld(heldPitchKey, pitchRevealMs + pacing.advantage);
    const heldAdvantage = isHeldPitchRevealed ? heldPitch?.advantage : undefined;
    /* A sim's pitch reads the same way inside its "pitch" beat: the die lands, the sum holds on its
       own for the read beat, then the winner shows on the commands for the rest of the beat. The
       swing's result waits for the "result" beat after it. Not a hand-thrown game's: its "pitch"
       beat is the swing, the pitch having been read while it was held. */
    const simPitchKey = !isHandThrown && playbackState.phase === 'pitch' && playbackState.pendingPlay?.roll ? playbackState.pendingPlay.id : null;
    const isSimPitchDecided = useHasHeld(simPitchKey, (FIELD_TOSS_MS + pacing.dieLands + pacing.pitchTotal) / playbackState.effectiveSpeed);
    const advantage = isResultRevealed || isSimPitchDecided ? advantageSideOf(playbackState.pendingPlay) : playbackState.phase === "idle" ? heldAdvantage : undefined;
    const swingResult = isResultRevealed ? playbackState.pendingPlay?.roll?.swingResult : swungPlay?.roll?.swingResult;
    const swingRoll = isResultRevealed ? playbackState.pendingPlay?.roll?.swingRoll : swungPlay?.roll?.swingRoll;
    /* The face the pitch die landed on: the play's own while its result shows, or a live game's
       pitch held for the swing once its winner has been revealed. */
    const pitchRoll = isResultRevealed || isSimPitchDecided ? playbackState.pendingPlay?.roll?.pitchRoll : heldAdvantage ? heldPitch?.roll : swungPlay?.roll?.pitchRoll;
    /* Once a plate appearance's advantage is known the matchup keeps it until the next one, so
       through a live game's separate swing toss (when `advantage` is briefly unknown again) the
       winner keeps its glow, the other card stays faded, and card images hold on the chart instead
       of zooming back out to the command. */
    const [settled, setSettled] = useState<{ key: string | null; side: AdvantageSide; pitchRoll?: number } | null>(null);
    if (advantage != null && (settled?.key !== matchupKey || settled.side !== advantage || (pitchRoll != null && settled.pitchRoll !== pitchRoll))) {
        setSettled({ key: matchupKey, side: advantage, pitchRoll: pitchRoll ?? (settled?.key === matchupKey ? settled.pitchRoll : undefined) });
    }
    const settledHere = matchupKey != null && settled?.key === matchupKey ? settled : undefined;
    const matchupAdvantage = advantage ?? settledHere?.side ?? advantageSideOf(swungPlay);
    const matchupPitchRoll = pitchRoll ?? settledHere?.pitchRoll;
    const isAdvantageSettled = matchupAdvantage != null;
    /* Card images zoom in for the pitch, both to their command, and rest on the whole card through
       the swing (read on the field), zooming the winner to its chart once the play has settled. A
       live game's pitch zooms in once its die is down (`isPitchOnCards`). */
    const isPitchInPlay = (rollPrompt?.kind === 'pitch' && !!rollPrompt.isBusy) || (heldPitchKey != null && !isHeldPitchRead);
    const isSwingInPlay = rollPrompt?.kind === 'swing' && !!rollPrompt.isBusy;
    const isPitchRolling = isPitchInPlay || (playbackState.phase === 'pitch' && (!isAdvantageSettled || isSimPitchDecided));
    /* The swing is watched on the field: from the tap (or a sim's swing toss) until the runners have
       moved, it's read on the strip beside the batter, and the bottom row holds still (no chart
       zoom, no result, no die, a paused glow) so nothing there pulls the eye down while the play
       plays out. It catches up once the play settles. */
    const isSwingOnField = isSwingInPlay || (!!playbackState.pendingPlay?.roll && (
        playbackState.phase === 'read' || playbackState.phase === 'result' || playbackState.phase === 'runners'
        // A hand-thrown game's "pitch" beat is the swing; a sim's swing is tossed once its pitch is read
        || (playbackState.phase === 'pitch' && (isHandThrown || isSimPitchDecided))
    ));
    const settledSwingResult = isSwingOnField ? undefined : swingResult;
    const settledSwingRoll = isSwingOnField ? undefined : swingRoll;

    /* The throws on runners so far in this plate appearance, for its steps: each one as its die
       lands, and a steal the board opened on. Kept until the next plate appearance. */
    const seenRunnerRolls: RunnerRoll[] = [
        ...(isResultRevealed && playbackState.phase !== 'read' ? playbackState.transition?.runnerRolls ?? [] : []),
        ...(playbackState.phase === 'idle' ? (playbackState.frame.transition?.runnerRolls ?? []).filter((roll) => roll.kind === 'steal') : []),
    ];
    const [paThrows, setPaThrows] = useState<{ key: string | null; rolls: RunnerRoll[] }>({ key: matchupKey, rolls: seenRunnerRolls });
    if (paThrows.key !== matchupKey) {
        setPaThrows({ key: matchupKey, rolls: seenRunnerRolls });
    } else {
        const newRolls = seenRunnerRolls.filter((roll) => !paThrows.rolls.some((seen) => runnerRollKey(seen) === runnerRollKey(roll)));
        if (newRolls.length > 0) setPaThrows({ key: matchupKey, rolls: [...paThrows.rolls, ...newRolls] });
    }
    const steps = plateAppearanceSteps({
        throws: paThrows.key === matchupKey ? paThrows.rolls : [],
        pendingThrow: rollPrompt?.throw,
        pitch: { roll: matchupPitchRoll, advantage: matchupAdvantage },
        swing: { result: settledSwingResult, roll: settledSwingRoll },
    });

    /* The pitch and swing dice, kept here so the field's die and every copy of it on the board
       (`RollMirrors`) run off one throw and land on the same frame: a live game's hand throws (the
       field's `HandDie` is handed these), or a sim's tosses (the same clock its `RollDie` runs on). */
    const pendingPlay = playbackState.pendingPlay;
    const fieldPrompt = showRecap || !rollPrompt ? undefined : { ...rollPrompt, heldPitchThrowKey: heldPitchKey };
    /* Whoever the board waits on to roll bobs on the field while nothing is moving: the batter for
       the swing, the pitcher for the pitch or a throw on a runner (its die sits on the mound). It
       stops the moment a roll is on its way, and waits out a held pitch still being read. */
    const isWaitingOnRoll = !!fieldPrompt && !fieldPrompt.isBusy && !pendingPlay && playbackState.phase === 'idle' && (heldPitchKey == null || isHeldPitchRead);
    const rollerUp = isWaitingOnRoll ? (fieldPrompt.kind === 'swing' ? 'batter' : 'pitcher') : undefined;
    const handInputs = handTossInputs(fieldPrompt, pendingPlay);
    const pitchHandToss = useHandToss(handInputs.pitch);
    const swingHandToss = useHandToss(handInputs.swing);
    const speed = playbackState.effectiveSpeed;
    const pitchSimToss = useDieToss({ playId: pendingPlay?.id ?? '', phase: playbackState.phase, speed, staggerIndex: 0 });
    const swingSimToss = useDieToss({ playId: pendingPlay?.id ?? '', phase: playbackState.phase, speed, staggerIndex: 1 });
    const handDie = (kind: string, toss: HandToss, value: number | null | undefined): BoardDie | undefined =>
        toss.phase === 'rest' && value == null ? undefined : { key: `${kind}|${toss.throwCount}|${value ?? ''}`, value: value ?? null, isTumbling: toss.phase !== 'rest', speed: 1 };
    const simRoll = pendingPlay?.roll;
    const dice: { pitch?: BoardDie; swing?: BoardDie } = isHandThrown
        ? { pitch: handDie('pitch', pitchHandToss, handInputs.pitch.value), swing: handDie('swing', swingHandToss, handInputs.swing.value) }
        : simRoll && pendingPlay ? {
            // A sacrifice bunt has no pitch die.
            pitch: simRoll.pitchRoll == null ? undefined : { key: `${pendingPlay.id}|pitch`, value: simRoll.pitchRoll, isTumbling: pitchSimToss.isTumbling, speed },
            swing: { key: `${pendingPlay.id}|swing`, value: simRoll.swingRoll, isTumbling: swingSimToss.isTumbling, speed },
        } : {};

    /* The die in the air, or just down with its number up (`GamePacing.dieLands`). It has the board
       to itself: the cards step in, the field mutes and the focus moves on only after, so nothing
       pulls the eye off it. A sim tosses both dice together, so its pitch die stands for the pair
       (a bunt has only a swing). */
    const dieHoldMs = pitchSimToss.isStatic ? 0 : pacing.dieLands / speed;
    const pitchShownKey = isDieShown(dice.pitch) ? dice.pitch.key : null;
    const swingShownKey = isDieShown(dice.swing) ? dice.swing.key : null;
    const isPitchDieSeen = useHasHeld(pitchShownKey, dieHoldMs);
    const isSwingDieSeen = useHasHeld(swingShownKey, dieHoldMs);
    const rollOnDie: 'pitch' | 'swing' | undefined = pitchSimToss.isStatic ? undefined
        : dice.pitch?.isTumbling || (pitchShownKey && !isPitchDieSeen) ? 'pitch'
        : (dice.swing?.isTumbling || (swingShownKey && !isSwingDieSeen)) && (isHandThrown || !dice.pitch) ? 'swing' : undefined;
    /* The roll is down and being read: the pitch on both cards' commands, the swing on the winner's chart. */
    const isPitchOnCards = isPitchRolling && rollOnDie !== 'pitch';
    const isRollRead = !rollOnDie && !pitchSimToss.isStatic && !showRecap && (isPitchInPlay || isSwingInPlay
        || ((playbackState.phase === 'pitch' || playbackState.phase === 'read') && !!pendingPlay?.roll));

    /* With card images on a wide board, a roll is read on the real cards brought to the middle of
       the bottom row, right under the plate (`GameBoard`'s `spotlight`): both for the pitch, meeting
       on their commands, then the winner for the swing, on its chart, from when it's the roll to
       make until the play settles. The loser goes back to its corner. Without images, or on a narrow
       board, the swing is read on the strip beside the batter and the bottom row holds still. Not
       when the dice don't animate (reduced motion, 4x and up), where it would only shuttle. */
    const cardImageFor = useContext(MatchupCardImagesContext);
    const isSpotlightBoard = isWideBoard && !!cardImageFor && !pitchSimToss.isStatic && !showRecap;
    const isSwingSpotlit = isSpotlightBoard && !!matchupAdvantage && (isSwingOnField || fieldPrompt?.kind === 'swing');
    /* While a roll is read down on the cards the field mutes, then comes back to full color as the
       result lands on it: the cue to look back up. Not for a swing read on the strip beside the
       batter, which is on the field itself, nor when the dice don't animate, where it would strobe. */
    const isFieldDimmed = isRollRead && (isPitchOnCards || isSpotlightBoard);
    const spotlight: BoardSpotlight | undefined = !isSpotlightBoard ? undefined
        : isPitchOnCards ? 'both'
        : isSwingSpotlit ? (matchupAdvantage === 'pitcher' ? 'left' : 'right')
        : undefined;
    /* While the swing waits to be rolled, the center panel stays, in the corner the winner's card left. */
    const isCenterBeside = isSwingSpotlit && !isSwingOnField;
    const cardSwingResult = isSpotlightBoard ? swingResult : settledSwingResult;
    /* Both cards zoom to their command for the pitch. The winner zooms to its chart while it's
       spotlit for the swing, or else once the swing has played out on the field, and holds there
       until the next hitter steps in. */
    const rollFocus: Partial<Record<AdvantageSide, MatchupRollFocus>> = isPitchOnCards
        ? { pitcher: 'command', hitter: 'command' }
        : matchupAdvantage && (isSwingSpotlit || cardSwingResult) ? { [matchupAdvantage]: 'chart' } : {};

    /* The one thing to look at now, which the board's frame glides to (`FocusFrame`). It follows
       what's moving: the die until its number is up, where that's read, then the result popping at
       the plate. Nothing while the runners go. Then whatever is waited on. Only the last when the
       dice don't animate, where the rest would strobe. */
    const isThrowPlaying = !pitchSimToss.isStatic && !!playbackState.transition?.runnerRolls?.length && (
        playbackState.phase === 'result'
        // A double-play turn rides the swing, which is read on its chart first
        || ((playbackState.phase === 'pitch' || playbackState.phase === 'read') && !pendingPlay?.roll)
    );
    const boardFocus: BoardFocus | undefined = showRecap ? undefined
        : isThrowPlaying || (fieldPrompt?.throw && fieldPrompt.isBusy) ? { target: 'throw' }
        : rollOnDie ? { target: rollOnDie }
        : isRollRead ? { target: isPitchOnCards ? 'matchup' : 'chart' }
        : playbackState.phase === 'result' && pendingPlay?.roll && !pitchSimToss.isStatic ? { target: 'result' }
        : isActionDue ? { target: 'action' }
        : !isWaitingOnRoll ? undefined
        : fieldPrompt.throw ? (fieldPrompt.onRoll ? { target: 'throwDie' } : { target: 'throw', isWaiting: true })
        : { target: fieldPrompt.kind === 'swing' ? 'swing' : 'pitch', isWaiting: !fieldPrompt.onRoll };
    const isPairFramed = boardFocus?.target === 'matchup';

    const railTabs = infoPanel ? RAIL_TABS : RAIL_TABS.filter((tab) => tab.id !== 'info');
    /* The Info tab can leave while it's open: a host hides it mid-replay to avoid spoilers. */
    const activeRailTab = railTabs.some((tab) => tab.id === railTab) ? railTab : 'playbyplay';
    const phoneTabs: TabItem<PhoneTab>[] = [FIELD_TAB, ...railTabs];
    /* A split rail shows the plays and the box score together, so they share one tab (and with no
       Info tab, there are no tabs: each column is labeled instead). */
    const splitRailTabs: TabItem<RailTab>[] = [{ id: 'playbyplay', label: 'Plays & Box Score' }, ...railTabs.filter((tab) => tab.id === 'info')];
    const sideRailTab = isRailSplit && activeRailTab === 'boxscore' ? 'playbyplay' : activeRailTab;
    const showsPlays = sideRailTab === 'playbyplay';
    const showsBoxScore = isRailSplit ? showsPlays : sideRailTab === 'boxscore';
    const selectPhoneTab = (tab: PhoneTab) => {
        setIsPhoneFieldShown(tab === 'field');
        if (tab !== 'field') setRailTab(tab);
    };

    const matchup = resolveMatchup(matchupGame, cardMap, isReplaying);
    /* The chart the swing is rolled on, set beside the batter from when it's the roll to make until
       the play has played out, so the swing is read where it's rolled. Not when the winner's card
       image is brought to the middle for it instead (`spotlight`). */
    const swingChart = matchupAdvantage ? matchup?.[matchupAdvantage].response?.card?.chart : undefined;
    const fieldSwingChart = swingChart && !showRecap && !isSpotlightBoard && (isSwingOnField || fieldPrompt?.kind === 'swing')
        ? { chart: swingChart, die: dice.swing, roll: swingRoll, result: swingResult }
        : undefined;

    /* Field and recap share a spot, with the field faded behind. Behind the recap the field is just
       the diamond: no runners, batter or defense left standing on it. */
    const field = (
        <div className={`self-center transition-[opacity,filter] duration-500 ${showRecap ? 'opacity-40 blur-[1px] pointer-events-none' : ''}`} aria-hidden={showRecap}>
            <GameField
                game={showRecap ? { ...game, situation: undefined } : game}
                cardMap={cardMap}
                onCardSelect={setSelectedCard}
                expanded={isFieldExpanded}
                onToggleExpanded={() => setIsFieldExpanded((expanded) => !expanded)}
                isLoadingCards={isLoadingCards}
                corner={showRecap ? undefined : (boardTools || boardAction) && (
                    <>
                        {boardTools}
                        {boardAction && (
                            <div className="relative">
                                {boardFocus?.target === 'action' && <FocusAnchor />}
                                {boardAction}
                            </div>
                        )}
                    </>
                )}
                cornerLeft={showRecap ? undefined : strategy?.hand}
                drawer={showRecap ? undefined : strategy?.tray}
                // Expanded zooms back out, so all nine fielders fit.
                zoom={isWideBoard || isFieldExpanded ? 1 : NARROW_FIELD_ZOOM}
                transition={playbackState.transition}
                pendingPlay={playbackState.pendingPlay}
                phase={playbackState.phase}
                advantage={advantage}
                isDimmed={isFieldDimmed}
                playbackSpeed={playbackState.effectiveSpeed}
                rollPrompt={fieldPrompt}
                rollerUp={rollerUp}
                focus={boardFocus}
                swingChart={fieldSwingChart}
                isHandThrown={isHandThrown}
                handTosses={{ pitch: pitchHandToss, swing: swingHandToss }}
                onPlayClick={isSim && playbackState.cursor === 0 && !simPlayStarted ? () => {
                    setSimPlayStarted(true);
                    playbackControls.seekToStart();
                    playbackControls.play();
                } : undefined}
            />
        </div>
    );

    /* The tab under the middle of the scoreboard: the last play, out for a few seconds after it
       lands. Whose turn it is hangs under that club instead (`boardTurn`). */
    const islandPlay = showRecap ? undefined : lastPlay;
    const islandContent = islandPlay ? <LastPlayLine play={islandPlay} /> : null;
    const islandKey = islandPlay?.id ?? '';

    const recap = showRecap ? (
        <GameFinalSummary
            game={game}
            cardMap={cardMap}
            onCardSelect={setSelectedCard}
            isLoadingCards={isLoadingCards}
            className="relative self-start"
        />
    ) : undefined;

    /* Where each card carries a copy of the roll playing out on it: the pitch over both cards
       zoomed to their commands, the swing on the chart the winner's card is zoomed to. */
    const pitchCompare = dice.pitch && {
        die: dice.pitch,
        control: matchup?.pitcher.response?.card?.chart.command,
        onbase: matchup?.hitter.response?.card?.chart.command,
        advantage: matchupAdvantage,
    };
    const rollDiceFor = (side: AdvantageSide): MatchupRollDice => ({
        pitch: rollFocus[side] === 'command' && pitchCompare ? { ...pitchCompare, perspective: side } : undefined,
        chart: rollFocus[side] === 'chart' && rollOnDie !== 'swing' ? dice.swing : undefined,
    });
    const rollDice: Record<AdvantageSide, MatchupRollDice> = { pitcher: rollDiceFor('pitcher'), hitter: rollDiceFor('hitter') };
    /* A card opened from the board shows the render a host already made for it (card images), or
       waits for the one on its way, rather than generating another. */
    const selectedCardKey = cardKeyOf(cardMap, selectedCard);
    const selectedCardImage = selectedCardKey ? cardImageFor?.(selectedCardKey) : undefined;
    /* Who's up for each club, for the box score tables to mark (see `LineupUpContext`). */
    const lineup = useMemo(() => lineupUp(game, plays), [game, plays]);
    /* Each card framed in the club it's playing for here: the home club fields in the top half. */
    const teamFrameOf = (teamSide: 'away' | 'home'): MatchupTeamFrame | undefined => teamControllers && {
        color: matchupGame[teamSide].team.primaryColor ?? NEUTRAL_TEAM_COLOR,
        secondaryColor: matchupGame[teamSide].team.secondaryColor ?? matchupGame[teamSide].team.primaryColor ?? NEUTRAL_TEAM_COLOR_SECONDARY,
        controller: teamControllers[teamSide],
        teamName: matchupGame[teamSide].team.name,
    };
    const isTopHalf = matchupGame.situation?.isTop ?? true;
    const teamFrames: Record<AdvantageSide, MatchupTeamFrame | undefined> = {
        pitcher: teamFrameOf(isTopHalf ? 'home' : 'away'),
        hitter: teamFrameOf(isTopHalf ? 'away' : 'home'),
    };
    /* The bottom row's glow pauses while the swing is watched on the field (`isSwingOnField`),
       unless the swing is read on the cards themselves (`spotlight`). */
    const stillClass = `contents ${isSwingOnField && !isSpotlightBoard ? 'board-still' : ''}`;
    const cornerCard = (side: "pitcher" | "hitter") => matchup && (
        <div className={stillClass}>
        <MatchupSide
            side={matchup[side]}
            isLoadingCards={isLoadingCards}
            onCardSelect={setSelectedCard}
            hideTrend={isReplaying}
            hasAdvantage={matchupAdvantage === side}
            isAdvantageSettled={isAdvantageSettled}
            chartHighlight={matchupAdvantage === side ? cardSwingResult : undefined}
            accessory={strategy?.played?.[side]}
            rollFocus={rollFocus[side]}
            rollDice={rollDice[side]}
            teamFrame={teamFrames[side]}
            spotlitAs={isSwingSpotlit && matchupAdvantage === side ? side : undefined}
            isFocused={isPairFramed || (boardFocus?.target === 'chart' && isSwingSpotlit && matchupAdvantage === side)}
        />
        </div>
    );

    return (
        <LineupUpContext.Provider value={lineup}>
        <div className={`flex flex-col tall:h-[calc(100dvh-var(--app-nav-offset,2.5rem))] overflow-hidden ${className ?? ''}`}>
            {/* Above the board (z-10), below the app's panels (the Manager drawer, z-30; slide-overs,
                z-40+), so a panel opened from the board isn't cut off by this bar */}
            <div
                className={`relative z-20 px-4 py-1 border-b border-(--divider) shrink-0 flex items-center gap-3 ${modeBarColor ? '' : 'bg-(--background-primary)'}`}
                style={modeBarColor ? { backgroundColor: modeBarColor } : undefined}
            >
                <BackButton onBack={onBack} className="py-1" />
                <div className="flex items-center gap-2">
                    <Heading level="section" as="h1" className="hidden sm:inline" style={modeBarColor ? { color: bannerTokens(modeBarColor).fill } : undefined}>{title}</Heading>
                    {titleAccessory}
                </div>
                {topBarStatus}
                <div className="ml-auto flex min-w-0 items-center gap-2">
                    {topBarActions}
                    {/* Every host's board with dice runs on the same pacing, so its settings live here */}
                    {(isSim || isHandThrown || !!teamControllers) && (
                        <TopBarButton
                            label="Game settings"
                            icon={<FaGear />}
                            onClick={() => setIsSettingsOpen(true)}
                            className={`h-7 rounded-control px-2 py-1 ${modeBarColor ? bannerTokens(modeBarColor).btnClass : buttonVariantClass('secondary')}`}
                            isIconOnly
                        />
                    )}
                </div>
            </div>

            {/* A phone's tabs sit right under the top bar, where they're easy to find, and each one
                takes the whole page: the field, or the plays, box score or info instead of it. */}
            {!isSideRail && (
                <div className="shrink-0 border-b border-(--divider) bg-(--background-primary)">
                    <TabButtons tabs={phoneTabs} value={isPhoneFieldShown ? 'field' : activeRailTab} onChange={selectPhoneTab} className="px-2" fullWidth />
                </div>
            )}

            {/* From `md` up the board and the rail sit side by side, so the situation never leaves
                the screen. Whether the board itself is wide is measured rather than breakpointed,
                since the sidebar takes a varying share of the width. */}
            <div ref={setPanes} className={`flex min-h-0 flex-1 flex-col short:flex-none short:h-[calc(100dvh-var(--app-nav-offset,2.5rem))] ${railSide === 'left' ? 'md:flex-row-reverse' : 'md:flex-row'}`}>
                <div ref={boardRef} className={`relative min-h-0 flex-1 overflow-y-auto scrollbar-hide md:min-w-0 ${showsBoard ? '' : 'hidden'}`}>
                    <FocusFrame focus={boardFocus} />
                    <GameBoard
                        isWide={isWideBoard}
                        track={
                            <ScoreboardIsland content={islandContent} contentKey={islandKey} status={showRecap ? null : boardTurn} announcements={showRecap ? undefined : teamAnnouncements} isNarrow={!isWideBoard}>
                                {isWideBoard
                                    ? <GameScoreTrack game={headerView} centerAction={recapToggle} />
                                    : <ScoreHeader game={headerView} compact centerAction={recapToggle} />}
                            </ScoreboardIsland>
                        }
                        field={field}
                        overlay={recap}
                        footer={playbackBar && <div className={isWideBoard ? '' : 'mx-2'}>{playbackBar}</div>}
                        isFieldExpanded={isFieldExpanded}
                        bottomLeft={cornerCard("pitcher")}
                        bottomRight={cornerCard("hitter")}
                        bottomCenter={matchup && (
                            <MatchupCenterPanel
                                matchup={matchup}
                                game={matchupGame}
                                cardMap={cardMap}
                                isLoadingCards={isLoadingCards}
                                onCardSelect={setSelectedCard}
                                advantage={matchupAdvantage}
                                pitchRoll={matchupPitchRoll}
                                swingResult={settledSwingResult}
                                steps={steps}
                                // The swing is watched on the field, so the panel only takes its result
                                dice={{ pitch: rollOnDie === 'pitch' ? undefined : dice.pitch }}
                            />
                        )}
                        cardView={cardImageFor ? 'image' : 'item'}
                        spotlight={spotlight}
                        isCenterBeside={isCenterBeside}
                        bottomSpan={matchup ? undefined : preGamePanel}
                        below={
                            <>
                                {preGamePanel && <div className="mx-2">{preGamePanel}</div>}
                                {!showRecap && (
                                    <div className={stillClass}>
                                    <GameMatchup
                                        game={matchupGame}
                                        cardMap={cardMap}
                                        isLoadingCards={isLoadingCards}
                                        onCardSelect={setSelectedCard}
                                        hideStatlines={isReplaying}
                                        advantage={matchupAdvantage}
                                        isAdvantageSettled={isAdvantageSettled}
                                        swingResult={settledSwingResult}
                                        accessories={strategy?.played}
                                        rollFocus={rollFocus}
                                        rollDice={rollDice}
                                        teamFrames={teamControllers && teamFrames}
                                        isPairFramed={isPairFramed}
                                    />
                                    </div>
                                )}
                            </>
                        }
                    />
                </div>

                <div
                    ref={railRef}
                    className={`relative min-h-0 min-w-0 flex-1 flex-col bg-(--background-primary) md:w-80 md:flex-none ${railSide === 'left' ? 'md:border-r' : 'md:border-l'} md:border-(--divider) xl:w-90 ${showsRail ? 'flex' : 'hidden'}`}
                    style={railWidth !== undefined ? { width: railWidth } : undefined}
                >
                    {isSideRail && (
                        <>
                            <ResizeHandle {...railResize.handleProps} label="Resize plays and box score" />
                            <div className="flex shrink-0">
                                {isRailSplit && !infoPanel ? (
                                    <div className="flex min-w-0 flex-1 border-b border-(--divider)">
                                        <Eyebrow className="flex-1 px-4 py-2.5">Plays</Eyebrow>
                                        <Eyebrow className="flex-1 px-4 py-2.5">Box Score</Eyebrow>
                                    </div>
                                ) : (
                                    <TabButtons tabs={isRailSplit ? splitRailTabs : railTabs} value={sideRailTab} onChange={setRailTab} className="min-w-0 flex-1 px-2" fullWidth />
                                )}
                                <button
                                    type="button"
                                    onClick={swapRailSide}
                                    title={`Move to the ${railSide === 'right' ? 'left' : 'right'} of the field`}
                                    aria-label={`Move plays and box score to the ${railSide === 'right' ? 'left' : 'right'} of the field`}
                                    className={`shrink-0 border-b border-(--divider) px-3 ${buttonVariantClass('ghost')}`}
                                >
                                    <FaArrowRightArrowLeft className="size-3.5" />
                                </button>
                            </div>
                        </>
                    )}

                    {/* All three stay mounted so each keeps its scroll position across tabs. Split,
                        the plays and the box score are two columns of one row. */}
                    <div className={`min-h-0 flex-1 ${isRailSplit ? 'flex-row divide-x divide-(--divider)' : 'flex-col'} ${showsPlays || showsBoxScore ? 'flex' : 'hidden'}`}>
                        <div className={`${RAIL_PANEL_CLASS} ${showsPlays ? '' : 'hidden'}`}>
                            <PlayByPlayLog
                                key={gameKey}
                                plays={plays}
                                cardMap={cardMap}
                                onCardSelect={setSelectedCard}
                                isLoadingCards={isLoadingCards}
                                currentMatchup={currentMatchup}
                                maxHeightClassName="max-h-none"
                            />
                        </div>
                        <div className={`${RAIL_PANEL_CLASS} space-y-4 ${showsBoxScore ? '' : 'hidden'}`}>
                            {/* A wide board already carries the linescore on its track. */}
                            {!isWideBoard && <GameLinescore game={game} />}
                            {boxScorePanels}
                        </div>
                    </div>
                    {infoPanel && (
                        <div className={`${RAIL_PANEL_CLASS} ${sideRailTab === 'info' ? '' : 'hidden'}`}>
                            {infoPanel}
                        </div>
                    )}
                </div>
            </div>

            <div className={selectedCard ? '' : 'hidden pointer-events-none'}>
                <Modal onClose={() => setSelectedCard(null)} isVisible={!!selectedCard}>
                    <CardDetail
                        showdownBotCardData={selectedCard}
                        styleOverrides={selectedCardImage?.status === 'ready' ? { storagePath: selectedCardImage.image.storage_path } : undefined}
                        isImagePending={selectedCardImage?.status === 'loading'}
                        hideTrendGraphs={true}
                        context="game_detail"
                        parent='game_detail'
                    />
                </Modal>
            </div>

            {isSettingsOpen && <GameSettingsModal onClose={() => setIsSettingsOpen(false)} />}

            {children}
        </div>
        </LineupUpContext.Provider>
    );
}

/** The sim transport in the top bar. The sim already opens parked on the first pitch, so the first
 *  button is a one-click "start playing": from frame 0 it reads "Watch"; once the cursor has moved
 *  it becomes "Restart" and jumps back to the top. */
export function SimTopBarControls({ cursor, controls, isMidReplay, onExit, buttonClass }: {
    cursor: number;
    controls: GamePlaybackControls;
    /** Offers the jump to the end, which resolves the final score and box score at once. */
    isMidReplay: boolean;
    onExit: () => void;
    buttonClass: string;
}) {
    return (
        <div className="flex min-w-0 items-center gap-2">
            <TopBarButton
                label={cursor === 0 ? 'Watch' : 'Restart'}
                shortLabel={cursor === 0 ? 'Play' : 'Restart'}
                onClick={() => {
                    controls.seekToStart();
                    controls.play();
                }}
                className={buttonClass}
            />
            {isMidReplay && (
                <TopBarButton label="Skip to result" shortLabel="Skip to end" onClick={() => controls.seekToLive()} className={buttonClass} />
            )}
            <TopBarButton label="Exit Sim" shortLabel="Exit" onClick={onExit} className={buttonClass} />
        </div>
    );
}
