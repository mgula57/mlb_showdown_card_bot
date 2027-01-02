/**
 * @fileoverview Reading a live game's state for the screen: whose turn it is, who's at the plate and
 * on the mound right now, and what a player's pending moves are.
 */
import { LINEUP_SLOTS, type DefenseAssignment, type IconCode, type LiveAction, type LiveDecision, type LiveGame, type LiveGameState, type LiveSeat, type LiveSide, type LiveSideState, type RollKind, type RunnerOption } from "../../../api/liveGame";
import type { SimTimelineLiveEdge } from "../../../domain/adapters/fromSim";
import type { PlayerRef } from "../../../domain/game";
import type { PendingRunnerThrow } from "../../games/SimRunnerRolls";

export const LIVE_SIDES: LiveSide[] = ["away", "home"];
export const otherSide = (side: LiveSide): LiveSide => (side === "away" ? "home" : "away");

/** Who runs a seat, as the board names it: "CPU" for the sim's seat, else the player's username. */
export const controllerLabel = (seat: LiveSeat): string =>
    seat.controller === "sim" ? "CPU" : seat.username || "Player";

/** The club batting and the club in the field in the half-inning being played. */
export function sidesInPlay(state: LiveGameState): { batting: LiveSide; fielding: LiveSide } | null {
    if (!state.situation) return null;
    const batting: LiveSide = state.situation.is_top ? "away" : "home";
    return { batting, fielding: otherSide(batting) };
}

const ref = (state: LiveGameState, id?: string | null): PlayerRef | undefined =>
    id ? { id, name: state.player_names[id] ?? "" } : undefined;

/** Where the field stands now, for `fromSimTimeline`. Undefined once the game is final. */
export function liveEdgeOf(state: LiveGameState): SimTimelineLiveEdge | undefined {
    const sides = sidesInPlay(state);
    if (!sides || !state.situation || state.is_final) return undefined;
    const pending = state.pending;
    // Past the pitch roll the matchup is locked in, whoever's up next by the lineup.
    const batter = pending?.hitter_id ?? state.sides[sides.batting].due_up_id;
    // A send is decided with the ball in play on the field, as a send's throw is rolled.
    const awaiting = pending?.decision === "send" ? "advance" : pending?.roll === "swing" || pending?.roll === "advance" ? pending.roll : null;
    const runnerId = state.sides[sides.batting].runner_ids?.[0] ?? (pending?.roll === "steal" ? pending.runner_id : undefined);
    return {
        // Only read before anyone has batted in the half-inning, when a runner on can only be one it started with.
        placedRunner: state.play_in_progress?.placed_runner ? undefined : ref(state, runnerId),
        inning: state.situation.inning,
        isTop: state.situation.is_top,
        batter: ref(state, batter),
        pitcher: ref(state, state.sides[sides.fielding].pitcher_id),
        playInProgress: state.play_in_progress && awaiting ? { entry: state.play_in_progress, awaiting } : undefined,
    };
}

/** The throw on a runner the game is waiting on (a steal, or a runner sent for an extra base), for
 *  the field to set out with its die. Undefined while it waits on the pitch or the swing. */
export function pendingThrowOf(state: LiveGameState): PendingRunnerThrow | undefined {
    const pending = state.pending;
    if (!pending || (pending.roll !== "steal" && pending.roll !== "advance") || !pending.runner_id || pending.base == null) return undefined;
    return {
        kind: pending.roll,
        runner: { id: pending.runner_id, name: pending.runner || state.player_names[pending.runner_id] || "" },
        base: pending.base,
        defense: pending.defense ?? undefined,
        target: pending.target ?? undefined,
    };
}

/** The seat this viewer acts for right now: the one being waited on if it's theirs, else their own
 *  (the away seat, for someone playing both). Null for a spectator. */
export function actingSide(game: LiveGame): LiveSide | null {
    if (game.my_sides.length === 0) return null;
    const pending = game.state?.pending?.side;
    return pending && game.my_sides.includes(pending) ? pending : game.my_sides[0];
}

/** True while the game waits on a roll this player makes: their own, or one for a side on autopilot
 *  (the sim's seat, or an idle player's), which any player in the game rolls. */
export const isMyTurn = (game: LiveGame) => {
    const pending = game.state?.pending?.side;
    if (!pending || game.my_sides.length === 0) return false;
    return game.my_sides.includes(pending) || isRollingFor(game);
};

/** True while this player rolls for a side that isn't theirs, one on autopilot. */
export function isRollingFor(game: LiveGame): boolean {
    const pending = game.state?.pending?.side;
    return !!pending && game.my_sides.length > 0 && !game.my_sides.includes(pending) && !!game.state?.sides[pending].autopilot;
}

/** A seat's club by name, or what the seat is waiting for. */
export function seatName(seat: LiveSeat | undefined, side: LiveSide): string {
    if (seat?.identity?.name) return seat.identity.name;
    if (seat?.is_open) return "An opponent's team";
    return side === "away" ? "Away" : "Home";
}

export const teamName = (game: LiveGame, side: LiveSide) => seatName(game.seats[side], side);

/** A queued move in words, e.g. "Smith pinch hits for Jones" or "Rivera comes in to pitch". */
export function describeQueued(action: LiveAction, names: Record<string, string>): string {
    const name = (id?: string | null) => (id && names[id]) || "Player";
    if (action.kind === "pinch_hit") return `${name(action.player_id)} pinch hits for ${name(action.for_player_id)}`;
    if (action.kind === "pitching_change") return `${name(action.player_id)} comes in to pitch`;
    if (action.kind === "steal") {
        const ids = action.player_ids ?? [];
        return `${listNames(ids.map(name))} ${ids.length > 1 ? "steal" : "steals"} on the pitch${action.icons?.includes("SB") ? ", with his SB icon" : ""}`;
    }
    if (action.kind === "pinch_run") return `${name(action.player_id)} pinch runs for ${name(action.for_player_id)}`;
    if (action.kind === "bunt") return "A sacrifice bunt on the next pitch";
    if (action.kind === "defense") {
        const changes = (action.defense ?? []).filter((a) => a.player_id !== a.for_player_id).map((a) => `${name(a.player_id)} in at ${a.position}`);
        return `Defensive change${changes.length ? `: ${changes.join(", ")}` : ""}, when you next take the field or change pitchers`;
    }
    return "";
}

/** The lineup as it stands, as a defense to edit. */
export const currentDefense = (mine: LiveSideState): DefenseAssignment[] =>
    mine.lineup_ids.map((id) => ({ for_player_id: id, player_id: id, position: mine.positions?.[id] ?? "DH" }));

/** First inning a backup can take the field or pinch hit in (`defense.py`'s `BACKUP_INNING`). */
export const BACKUP_INNING = 7;

/** The note for backups who can't do something yet. */
export const backupNote = (count: number, doing: string, from: string) =>
    `${count === 1 ? "Your backup" : `Your ${count} backups`} can ${doing} from ${from}.`;

/** What keeps `rows` from being a legal defense when this club next takes the field, as sentences.
 *  Mirrors `DefenseRules.problems` (`core/simulation/defense.py`), which the server checks again. */
export function defenseProblems(rows: DefenseAssignment[], mine: LiveSideState, names: Record<string, string>): string[] {
    const name = (id: string) => names[id] || "A player";
    const problems: string[] = [];
    for (const slot of LINEUP_SLOTS) {
        const held = rows.filter((row) => row.position === slot);
        if (held.length === 0) problems.push(`No one is at ${slot}.`);
        else if (held.length > 1) problems.push(`${listNames(held.map((row) => name(row.player_id)))} are both at ${slot}.`);
    }
    const backups = new Set(mine.backup_ids ?? []);
    for (const row of rows) {
        const isEntering = row.player_id !== row.for_player_id;
        if (!(mine.eligible_positions?.[row.player_id] ?? []).includes(row.position)) problems.push(`${name(row.player_id)} can't play ${row.position}.`);
        else if (backups.has(row.player_id) && !mine.backups_can_field && (row.position !== "DH" || isEntering)) {
            problems.push(`${name(row.player_id)} is a backup and can't come in before the ${BACKUP_INNING}th.`);
        }
    }
    return problems;
}

/** "Smith", "Smith and Jones". */
export const listNames = (names: string[]): string => names.join(" and ");

/** The rolls of the d20 a runner is safe on: out when `defense` + roll > `target`. */
export const safeRolls = (option: Pick<RunnerOption, "defense" | "target">): number =>
    Math.min(Math.max(option.target - option.defense, 0), 20);

/** Runners picked from `options` who can't go because the runner ahead of them isn't going. */
export const blockedRunners = (options: RunnerOption[], picked: Set<string>): RunnerOption[] =>
    options.filter((option) => picked.has(option.runner_id) && option.blocked_by && !picked.has(option.blocked_by));

/** The Manager panel's tabs. */
export type SubPickerMode = "pitcher" | "pinch" | "run" | "steal" | "defense" | "calls";

/** What each icon does when it's called. */
export const ICON_EFFECT: Record<IconCode, string> = {
    "20": "+3 Control on this pitch",
    RP: "+3 Control the rest of this inning",
    G: "+10 on this throw",
    SB: "steal without a throw",
    V: "reroll the swing",
    HR: "make it a home run",
    S: "make it a double",
    K: "make it a strikeout",
};

/** "V ×2, HR" for a player's icons left. */
export function iconsLeftLabel(icons: IconCode[]): string {
    const counts = icons.reduce<Record<string, number>>((all, icon) => ({ ...all, [icon]: (all[icon] ?? 0) + 1 }), {});
    return Object.entries(counts).map(([icon, count]) => (count > 1 ? `${icon} ×${count}` : icon)).join(", ");
}

/** Which move the Manager panel opens on: the one this club can make right now, a pitching change
 *  while it's in the field and a pinch hitter while it's at bat. */
export function defaultPickerMode(game: LiveGame): SubPickerMode {
    const side = actingSide(game);
    const inPlay = game.state ? sidesInPlay(game.state) : null;
    return side && inPlay?.fielding === side ? "pitcher" : "pinch";
}

export type LiveTurn = { label: string; isWaiting: boolean };

/** Each roll or call as a turn: "Your throw", "Waiting on the Yankees to throw". */
const TURN_VERB: Record<RollKind | LiveDecision, string> = {
    pitch: "pitch", swing: "swing", steal: "throw", advance: "throw", send: "send runners", throw_at: "pick a throw",
    answer_change: "answer the pitching change", set_defense: "set its defense", icon: "decide on an icon",
};

/** Whose turn it is, for a call this player makes. */
const DECISION_TURN_LABEL: Record<LiveDecision, string> = {
    send: "Send runners or hold them", throw_at: "Pick your throw",
    answer_change: "Pinch hit, or let him hit", set_defense: "Set your defense", icon: "Use an icon?",
};

/** What the next-move button says for each call. */
export const DECISION_BUTTON_LABEL: Record<LiveDecision, string> = { send: "Send", throw_at: "Throw", answer_change: "Answer", set_defense: "Defense", icon: "Icon" };

/** Calls about the lineup rather than the bases. */
export const isLineupDecision = (decision?: LiveDecision | null): boolean => decision === "answer_change" || decision === "set_defense";

/** What the next-move button says for each roll. */
export const ROLL_BUTTON_LABEL: Record<RollKind, string> = { pitch: "Pitch", swing: "Swing", steal: "Throw", advance: "Throw" };

/** Whose turn it is, in words, or null between turns (a roll still being played out). */
export function liveTurnLabel(game: LiveGame): LiveTurn | null {
    const pending = game.state && !game.state.is_final ? game.state.pending : null;
    if (!pending) return null;
    const verb = TURN_VERB[pending.decision ?? pending.roll ?? "pitch"];
    if (pending.decision) {
        return game.my_sides.includes(pending.side)
            ? { label: DECISION_TURN_LABEL[pending.decision], isWaiting: false }
            : { label: `Waiting on ${teamName(game, pending.side)} to ${verb}`, isWaiting: true };
    }
    if (isRollingFor(game)) return { label: `Roll the ${verb} for ${teamName(game, pending.side)}`, isWaiting: false };
    if (isMyTurn(game)) return { label: `Your ${verb}`, isWaiting: false };
    return { label: `Waiting on ${teamName(game, pending.side)} to ${verb}`, isWaiting: true };
}

/** A club's substitution, read off the change between two states. `seq` is the state it showed up
 *  in, so the board can hold it until the field has caught up to that move. */
export type LiveTeamMove = { side: LiveSide; key: string; seq: number; label: string; text: string };

/** The substitutions each club made between `before` and `after`: a new pitcher on the mound, anyone
 *  who took over a spot in the batting order (a pinch hitter or runner while the club is at bat, a
 *  defensive sub in the field), and anyone who moved to a new spot. */
export function teamMovesBetween(before: LiveGameState, after: LiveGameState): LiveTeamMove[] {
    const name = (id: string) => after.player_names[id] || before.player_names[id] || "Player";
    const batting = sidesInPlay(after)?.batting;
    const moves: LiveTeamMove[] = [];
    for (const side of LIVE_SIDES) {
        const was = before.sides[side];
        const now = after.sides[side];
        const move = (label: string, text: string, playerId: string) =>
            moves.push({ side, label, text, seq: after.seq, key: `${after.seq}:${side}:${playerId}` });

        if (was.pitcher_id && now.pitcher_id && was.pitcher_id !== now.pitcher_id) {
            move("Pitching change", `${name(now.pitcher_id)} in for ${name(was.pitcher_id)}`, now.pitcher_id);
        }
        now.lineup_ids.forEach((id, slot) => {
            const replaced = was.lineup_ids[slot];
            // A pitcher batting for himself moves with the pitching change above.
            if (!replaced || id === now.pitcher_id) return;
            if (replaced === id) {
                const from = was.positions?.[id];
                const to = now.positions?.[id];
                if (from && to && from !== to) move("Defensive change", `${name(id)} to ${to}`, `${id}:${to}`);
                return;
            }
            const label = side !== batting ? "Defensive change"
                : (now.runner_ids ?? []).includes(id) || (was.runner_ids ?? []).includes(replaced) ? "Pinch runner" : "Pinch hitter";
            move(label, `${name(id)} for ${name(replaced)}`, id);
        });
    }
    return moves;
}
