/**
 * @fileoverview Live games: games people play by hand, a turn at a time. Two seats (away, home),
 * each holding any club (one of your teams, a public team, a club from baseball history) and played
 * by a person or by the sim. Mirrors the `/sim/live*` routes in `mlb_showdown_bot/api/live_games.py`
 * and the models in `core/simulation/live_game.py`, so field names are snake_case.
 *
 * The server owns every die. A Roll only says "go", and each response carries the whole game as it
 * now stands (`LiveGameState`), rebuilt from the actions so far.
 */
import type { SimGameLogEntryJson, SimGameResultJson, SimTeamIdentityJson } from "../domain/adapters/fromSim";
import type { ShowdownBotCardAPIResponse } from "./showdownBotCard";
import type { ManagerPreference } from "./manager";

/** Live games are hidden in the UI until they're released. Flip to true to show the Play Live button
 * on a team page and the /teams/live and /teams/play pages. */
export const LIVE_GAMES_ENABLED = true;

const API_BASE = import.meta.env.PROD ? "/api" : "http://127.0.0.1:5000/api";

export type LiveSide = "away" | "home";
/** The defense rolls the pitch and every throw on the bases (`steal`, `advance`); the offense the swing. */
export type RollKind = "pitch" | "swing" | "steal" | "advance";
/** A throw on the bases. */
export type ThrowKind = Extract<RollKind, "steal" | "advance">;
/** Queued until they apply: a sub, a steal before a pitch, a pinch runner, a defensive change. Calls
 *  the game waits on: `send` (the club at bat sends runners or holds them), `throw_at` (the defense
 *  picks who it throws at), `answer_change` (the club at bat pinch hits after a pitching change, or
 *  doesn't) and `set_defense` (a club taking the field without a legal defense sets one). */
export type LiveActionKind =
    | "roll" | "pitching_change" | "pinch_hit" | "autopilot" | "steal" | "send" | "throw_at"
    | "pinch_run" | "defense" | "answer_change" | "set_defense"
    | "intentional_walk" | "bunt" | "icon";
/** A call the game waits on. `icon`: the club may call an icon on the swing's result. */
export type LiveDecision = Extract<LiveActionKind, "send" | "throw_at" | "answer_change" | "set_defense" | "icon">;

/** A card icon a manager calls, in a game played with icons (`core/simulation/icons.py`). */
export type IconCode = "20" | "RP" | "G" | "SB" | "V" | "HR" | "S" | "K";

/** The nine spots in a lineup, as the engine names them (`CA` is the catcher). */
export const LINEUP_SLOTS = ["CA", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "DH"] as const;
export type LineupSlot = (typeof LINEUP_SLOTS)[number];

/** One batting slot after a defensive change: who holds it now, who holds it after (the same player,
 *  or a bench player coming in), and where he plays. */
export type DefenseAssignment = { for_player_id: string; player_id: string; position: LineupSlot };

export type LiveAction = {
    side: LiveSide;
    kind: LiveActionKind;
    roll?: RollKind | null;
    player_id?: string | null;
    /** `steal` / `send`: the runners going. An empty send holds everyone. */
    player_ids?: string[] | null;
    for_player_id?: string | null;
    /** `defense` / `set_defense`: every batting slot after the change. */
    defense?: DefenseAssignment[] | null;
    /** Icons called: 20 / RP with the pitch roll, G with a throw's roll, SB with a steal, the one
     *  picked on an `icon` turn (empty passes). */
    icons?: IconCode[] | null;
    enabled?: boolean | null;
    by_timeout?: boolean;
};

/** Idle timer choices, in minutes. `null` is "take your time": the game waits as long as it takes. */
export const IDLE_AUTOPILOT_CHOICES = [null, 2, 5, 15, 60] as const;
export type IdleAutopilotMinutes = (typeof IDLE_AUTOPILOT_CHOICES)[number];

/** What a game allows (`core/simulation/rules.py` `GameRules`). Sent as a partial over the
 *  tabletop's rules; every field comes back filled in. */
export type GameRules = {
    /** The cards' icons are in play. */
    icons: boolean;
    /** Who pays for a pitcher left in past his IP: a club a person manages, every club, or none. */
    fatigue: "managed" | "always" | "off";
    random_roll_adjustments: boolean;
    platoon_roll_adjustment: number;
    /** The first inning a backup can take the field or pinch hit in. */
    backup_inning: number;
};

export type LiveGameSettings = {
    idle_autopilot_minutes: IdleAutopilotMinutes;
    /** Every roll waits for a button, a side on autopilot's too (any seated player rolls for it). Off
     *  only for games stored before it. */
    every_roll_by_hand?: boolean;
    rules: GameRules;
};

/** A runner who can go: the base he'd leave and the throw's test (out when `defense` + roll >
 *  `target`). `blocked_by` is the runner on the base ahead, who has to go too. */
export type RunnerOption = {
    runner_id: string;
    runner: string;
    base: number;
    defense: number;
    target: number;
    blocked_by?: string | null;
};

/** The turn the game waits on: a roll, or (`decision`) a baserunning call. */
export type PendingRoll = {
    side: LiveSide;
    /** Null while the game waits on a call rather than a die. */
    roll?: RollKind | null;
    decision?: LiveDecision | null;
    /** `throw_at`: whether the runners are stealing or trying for an extra base. */
    throw_kind?: ThrowKind | null;
    /** The runners the call is about. */
    options?: RunnerOption[];
    /** A roll: icons that can be called with it. `icon`: the icons on offer, whose they are, and the
     *  result they'd change. */
    icon_options?: IconCode[];
    icon_player_id?: string | null;
    swing_result?: string | null;
    /** A swing on a sacrifice bunt: read off the pitcher's chart, no pitch. */
    call?: "bunt" | "ibb" | null;
    /** `set_defense`: the sim's legal defense, and what's wrong with the one on the field. */
    suggested_defense?: DefenseAssignment[];
    problems?: string[];
    /** Set on every roll after the pitch: the matchup is locked in. */
    pitcher_id?: string | null;
    hitter_id?: string | null;
    /** The dice already rolled in this plate appearance, once they have been. */
    pitch_roll?: number | null;
    /** "padv" (pitcher's advantage) or "hadv" (hitter's). */
    pitch_result?: string | null;
    swing_roll?: number | null;
    /** A throw: the runner, the base he's leaving, and the test (out when `defense` + roll > `target`). */
    runner_id?: string | null;
    runner?: string | null;
    base?: number | null;
    defense?: number | null;
    target?: number | null;
};

export type LiveSideState = {
    side: LiveSide;
    autopilot: boolean;
    pitcher_id: string;
    pitcher_fatigue: number;
    pitcher_is_tired: boolean;
    available_reliever_ids: string[];
    bench_ids: string[];
    lineup_ids: string[];
    due_up_id: string;
    at_bat_id?: string | null;
    queued: LiveAction[];
    /** The club at bat, while the defense is about to pitch: the runners who can steal on it, and
     *  every runner on base (who can be pinch run for). */
    steal_options?: RunnerOption[];
    runner_ids?: string[];
    /** Each lineup player's spot, and the spots each lineup or bench player may play. */
    positions?: Record<string, LineupSlot>;
    eligible_positions?: Record<string, LineupSlot[]>;
    /** Starters who haven't batted, so can't be pinch hit for yet. */
    unbatted_ids?: string[];
    /** Bench players bought at the bench discount: no pinch hitting or fielding before the 7th. */
    backup_ids?: string[];
    backups_can_pinch_hit?: boolean;
    backups_can_field?: boolean;
    /** The inning the club next takes the field in. */
    field_inning?: number;
    /** The club at bat, while the defense is about to pitch: it can lay down a bunt. */
    can_bunt?: boolean;
    /** In a game with icons: what each player in the game can still call (V once per use left). */
    icons_left?: Record<string, IconCode[]>;
};

export type LiveGameState = {
    seq: number;
    game: SimGameResultJson;
    is_final: boolean;
    winner_side: LiveSide | null;
    pending: PendingRoll | null;
    /** The plate appearance the game stopped in the middle of, as far as it's got (a steal, a
     *  swing), while it waits on a throw or the swing. Not in `game.log`, which is finished plays. */
    play_in_progress?: SimGameLogEntryJson | null;
    situation: { inning: number; is_top: boolean; outs: number } | null;
    player_names: Record<string, string>;
    sides: Record<LiveSide, LiveSideState>;
};

export type LiveGameStatus = "invited" | "active" | "final" | "cancelled";

/** Which club takes a seat. `random_historical` lands on a historical club when the game is made. */
export type TeamRef =
    | { kind: "saved"; team_id: string }
    | { kind: "historical"; season: number; team_id: number; sport_id?: number }
    | { kind: "era"; era: string; team_id: number; sport_id?: number }
    | { kind: "random_historical"; season?: number; sport_id?: number };

export type SeatController = "human" | "sim";

export type LiveSeat = {
    controller: SeatController;
    /** The club in the seat; null while an invitee is still to bring their own. */
    identity: SimTeamIdentityJson | null;
    is_mine: boolean;
    /** Who plays the seat. Null for the sim's seat or one nobody has taken yet. */
    username?: string | null;
    /** A person's seat nobody has taken yet. */
    is_open: boolean;
};

export type LiveGameContext = { kind: string; ref: string | null };

export type LiveGame = {
    live_game_id: string;
    status: LiveGameStatus;
    context: LiveGameContext;
    settings: LiveGameSettings;
    seats: Record<LiveSide, LiveSeat>;
    /** The seats this viewer plays: none for a spectator, both for someone playing themselves. */
    my_sides: LiveSide[];
    invite_code: string | null;
    is_creator: boolean;
    last_action_at: string | null;
    state: LiveGameState | null;
};

export type LiveGameInvite = {
    live_game_id: string;
    status: LiveGameStatus;
    open_side: LiveSide | null;
    seats: Record<LiveSide, LiveSeat>;
    /** Null: the invitee brings their own team. */
    open_seat_team_ref: TeamRef | null;
    settings: LiveGameSettings;
    is_mine: boolean;
};

export type LiveGameListItem = {
    live_game_id: string;
    status: LiveGameStatus;
    context: LiveGameContext;
    identities: Record<LiveSide, SimTeamIdentityJson | null>;
    controllers: Record<LiveSide, SeatController>;
    my_sides: LiveSide[];
    is_my_turn: boolean;
    winner_side: LiveSide | null;
    invite_code: string | null;
    last_action_at: string | null;
};

export type LiveSeatChoice = {
    team?: TeamRef;
    starter_card_id?: string;
    manager?: ManagerPreference;
};

/** Who plays the other seat: whoever opens the invite, the sim, or the creator too. */
export type OpponentController = "invite" | "sim" | "me";

export type CreateLiveGamePayload = LiveSeatChoice & {
    team: TeamRef;
    my_side: LiveSide;
    opponent: LiveSeatChoice & { controller: OpponentController };
    idle_autopilot_minutes: IdleAutopilotMinutes;
    /** The game's rules, over the tabletop's. */
    rules?: Partial<GameRules>;
    /** The set a club from history is built in. */
    showdown_set: string;
};

const authHeaders = (token?: string): HeadersInit => (token ? { Authorization: `Bearer ${token}` } : {});

/** Carries the HTTP status, so the caller can tell "the game moved on" (409) from a real failure. */
export class LiveGameError extends Error {
    readonly status: number;

    constructor(message: string, status: number) {
        super(message);
        this.status = status;
    }
}

async function parse<T>(res: Response, fallback: string): Promise<T> {
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new LiveGameError(err.error || `${fallback}: ${res.status}`, res.status);
    }
    return res.json();
}

const postJson = (path: string, body: unknown, token: string) => fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders(token) },
    body: JSON.stringify(body),
});

/** The link the challenger sends. */
export const inviteUrl = (inviteCode: string) => `${window.location.origin}/teams/play/${inviteCode}`;

export async function createLiveGame(payload: CreateLiveGamePayload, token: string) {
    return parse<{ live_game_id: string; invite_code: string | null }>(await postJson("/sim/live", payload, token), "Failed to create game");
}

export async function fetchLiveGameInvite(inviteCode: string, token?: string) {
    return parse<LiveGameInvite>(await fetch(`${API_BASE}/sim/live/invite/${inviteCode}`, { headers: authHeaders(token) }), "Failed to load invite");
}

export async function acceptLiveGame(inviteCode: string, payload: LiveSeatChoice & { showdown_set?: string }, token: string) {
    return parse<{ live_game_id: string }>(await postJson(`/sim/live/invite/${inviteCode}/accept`, payload, token), "Failed to accept invite");
}

export async function cancelLiveGame(liveGameId: string, token: string) {
    return parse<{ cancelled: boolean }>(await postJson(`/sim/live/${liveGameId}/cancel`, {}, token), "Failed to cancel invite");
}

/** The game as it stands. With `since`, an unchanged game answers `null` instead of the whole state. */
export async function fetchLiveGame(liveGameId: string, token?: string, since?: number): Promise<LiveGame | null> {
    const query = since === undefined ? "" : `?since=${since}`;
    const data = await parse<LiveGame | { unchanged: true }>(
        await fetch(`${API_BASE}/sim/live/${liveGameId}${query}`, { headers: authHeaders(token) }),
        "Failed to load game",
    );
    return "unchanged" in data ? null : data;
}

export async function postLiveAction(liveGameId: string, expectedSeq: number, action: LiveAction, token: string) {
    return parse<LiveGame>(await postJson(`/sim/live/${liveGameId}/actions`, { expected_seq: expectedSeq, action }, token), "That move didn't go through");
}

/** Every card in the game, as frozen when it began, keyed by card id. */
export async function fetchLiveGameCards(liveGameId: string, token?: string): Promise<Record<string, ShowdownBotCardAPIResponse>> {
    const { cards } = await parse<{ cards: Record<string, ShowdownBotCardAPIResponse["card"]> }>(
        await fetch(`${API_BASE}/sim/live/${liveGameId}/cards`, { headers: authHeaders(token) }),
        "Failed to load cards",
    );
    return Object.fromEntries(Object.entries(cards).map(([id, card]) => [id, { card, error: null, error_for_user: null }]));
}

/** [x, y, width, height] as fractions of a card image. */
export type CardImageBox = [number, number, number, number];

/** A card rendered as a full Showdown card image, with where each chart result (keyed by result,
 *  "1B+") and the Onbase/Control badge sit on it. */
export type LiveCardImage = {
    image_url: string;
    /** The render's `card_images` storage path, for `CardDetail`'s `styleOverrides.storagePath`. */
    storage_path: string;
    chart_cells: Record<string, CardImageBox>;
    command_box: CardImageBox;
};

/** One of the game's cards as an image, rendered with the viewer's image libraries. The first ask
 *  renders it (a few seconds); after that it's stored. */
export async function fetchLiveGameCardImage(liveGameId: string, cardId: string, token?: string): Promise<LiveCardImage> {
    return parse<LiveCardImage>(
        await fetch(`${API_BASE}/sim/live/${liveGameId}/cards/${encodeURIComponent(cardId)}/image`, { headers: authHeaders(token) }),
        "Failed to load card image",
    );
}

export async function fetchMyLiveGames(token: string) {
    return (await parse<{ games: LiveGameListItem[] }>(await fetch(`${API_BASE}/sim/live/mine`, { headers: authHeaders(token) }), "Failed to load games")).games;
}
