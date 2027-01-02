/**
 * @fileoverview Typed wrappers for the `/api/leagues` routes: leagues, their slots, the draft, and
 * season play. Every call takes the session token. Reading a league that's open to view also works signed out, with an
 * empty token: account ids then come back as stand-ins, and there are no profile photos.
 */

import type { RuleChoices } from './gameRules';
import type { ManagerPreference } from './manager';
import type { SeasonAwards, SeasonSimSummary } from './sim';
import type { Team } from './userTeams';
import type { RosterMove } from '../domain/roster';
import type { PlayerFilters } from '../domain/playerFilters';

const API_BASE = import.meta.env.PROD ? "/api" : "http://127.0.0.1:5000/api";

// =============================================================================
// MARK: - TYPES
// =============================================================================

export type LuxuryTaxType = 'linear' | 'exponential';

/** Makes `pts_cap` a soft cap: picks may go over it, and every team pays the buy-in plus a tax
 *  on the points it's over the cap. */
export type LuxuryTax = {
    buy_in: number;
    type: LuxuryTaxType;
};

export const DEFAULT_LUXURY_TAX: LuxuryTax = { buy_in: 50, type: 'linear' };

/** `draft` picks teams from the card pool; `bring` has each manager enter a Team Builder team that fits the rules. */
export type LeagueRosterMode = 'draft' | 'bring';
/** Where the card pool comes from: the league's Release Builder editions, or every card of its Showdown set. */
export type LeaguePoolSource = 'RELEASE' | 'BOT' | 'WOTC';

/** What brought teams may share: any card, not the same season of a player, or not the same player at all. */
export type LeagueTeamOverlap = 'allowed' | 'card' | 'player';

/** `mlb` plays a real season's schedule, each team taking one of the 30 clubs. */
export type LeagueScheduleSource = 'round_robin' | 'mlb';
/** Whose cards a brought team may use: anyone's, its own MLB club's franchise, or the clubs the commissioner sets for it. */
export type LeagueCardTeamLimit = 'none' | 'club' | 'custom';

/** In the order they're listed. Matches `LeagueAward` in `core/league/settings.py`. */
export const LEAGUE_AWARDS = ['mvp', 'cy_young', 'rookie_of_year', 'silver_sluggers', 'gold_gloves', 'series_mvps'] as const;
export type LeagueAward = typeof LEAGUE_AWARDS[number];
/** No Rookie of the Year: cards come from any point in a career, so nobody is really a rookie. */
export const DEFAULT_LEAGUE_AWARDS: LeagueAward[] = LEAGUE_AWARDS.filter(award => award !== 'rookie_of_year');

export type LeagueSettings = {
    team_count: number;
    roster_size: number;
    min_bench: number;
    min_bullpen: number;
    num_starters: number;
    pts_cap: number | null;
    /** Null for no tax (a hard cap). Needs `pts_cap`. */
    luxury_tax?: LuxuryTax | null;
    draft_order_mode: 'random' | 'manual';
    /** CPU teams take the seats still open when the first draft starts. Missing (off) on older leagues. */
    cpu_fill?: boolean;
    /** Fixed once the league is created, like `pool_source`. Missing (draft) on older leagues. */
    roster_mode?: LeagueRosterMode;
    /** From when a league had just one, and always the first of `pool_sources`. Read them with `leaguePoolSources`. */
    pool_source?: LeaguePoolSource;
    /** Every card source the pool mixes. */
    pool_sources?: LeaguePoolSource[];
    /** The sets a WOTC card pool mixes. Missing or empty is just the league's `showdown_set`: read them with `leagueSets`. */
    wotc_sets?: string[];
    /** Which players the card pool is limited to. Unset limits may come back as nulls or empty lists. */
    player_filters?: PlayerFilters;
    /** Drafting any of a player's cards takes all of them. Draft leagues only. */
    one_card_per_player?: boolean;
    /** Brought teams only. Missing (allowed) on older leagues. */
    team_overlap?: LeagueTeamOverlap;
    /** A team may hold a single season of each player. Brought teams only. */
    one_version_per_player?: boolean;
    /** What a bench card costs, as a share of its points. Fixed for drafts. */
    bench_pts_multiplier?: number;
    /** What a two-way player's pitching card costs next to his hitting card. Fixed for drafts. */
    two_way_pts_multiplier?: number;
    /** Missing (round robin) on older leagues, like the three below. */
    schedule_source?: LeagueScheduleSource;
    /** The MLB season whose schedule is played. */
    schedule_year?: number | null;
    /** Division names for a round robin, or empty for one table. An MLB schedule uses the clubs' own. */
    divisions?: string[];
    card_team_limit?: LeagueCardTeamLimit;
    /** Given out once a season is over, or empty for none. Missing (the default ones) on older leagues. */
    awards?: LeagueAward[];
    /** What every game is simmed under. Any left out play `leagueRuleCatalog`'s defaults. Missing on older leagues: read it with `leagueGameRules`. */
    game_rules?: RuleChoices;
};

export const DEFAULT_LEAGUE_SETTINGS: LeagueSettings = {
    team_count: 8,
    roster_size: 20,
    min_bench: 2,
    min_bullpen: 5,
    num_starters: 4,
    pts_cap: null,
    luxury_tax: null,
    draft_order_mode: 'random',
    cpu_fill: true,
    roster_mode: 'draft',
    pool_source: 'BOT',
    pool_sources: ['BOT'],
    wotc_sets: [],
    player_filters: {},
    one_card_per_player: false,
    team_overlap: 'allowed',
    one_version_per_player: false,
    bench_pts_multiplier: 0.2,
    two_way_pts_multiplier: 0.5,
    schedule_source: 'round_robin',
    schedule_year: null,
    divisions: [],
    card_team_limit: 'none',
    awards: DEFAULT_LEAGUE_AWARDS,
    game_rules: {},
};

/** A league's simulation settings. Ones from before it had any play without fatigue, as they always did. Matches `LeagueSettings.game_rules`. */
export const leagueGameRules = (settings: LeagueSettings): RuleChoices => settings.game_rules ?? { fatigue: 'off' };

/** A league's rules as its next season will play them, or as a season started with them. */
export type LeagueRulesSnapshot = {
    settings: LeagueSettings;
    showdown_set: string;
    edition_ids: string[];
};

/** A change to a league's rules: when, and the ones it replaced. */
export type LeagueRuleUpdate = { changed_at: string; rules: LeagueRulesSnapshot };

export type LeagueStatus = 'open' | 'active' | 'archived';
/** Who can find a league: `invite` needs its code or link, `viewable` lets anyone look, signed in or not, but needs the code to
 *  join, and `public` is viewable too, and listed for anyone to join while it has seats. */
export type LeagueVisibility = 'invite' | 'viewable' | 'public';
/** Who can find and join, as the commissioner sets it. Approval holds every join, by code or not. `is_listed` shows the
 *  league in Public Leagues, and only counts while anyone can view it. */
export type LeagueAccess = { visibility: LeagueVisibility; requires_approval: boolean; is_listed: boolean };
/** A league's own logo and colors, apart from its teams'. Null until the commissioner sets them. */
export type LeagueLook = { logo_url: string | null; primary_color: string | null; secondary_color: string | null };
export type LeagueRequestStatus = 'pending' | 'declined';
export type LeagueSeasonStatus = 'drafting' | 'setup' | 'regular' | 'postseason' | 'complete';
export type LeagueJobStatus = 'idle' | 'running' | 'failed';

/** The head commissioner names the co-commissioners, who can do everything else the head can. */
export type CommissionerRole = 'head' | 'co';

export type League = LeagueAccess & LeagueLook & LeagueRulesSnapshot & {
    league_id: string;
    name: string;
    /** The head commissioner. */
    commissioner_user_id: string;
    co_commissioner_user_ids: string[];
    /** Null when looking in on a public league you aren't in. */
    join_code: string | null;
    /** Teams show their MLB club's abbreviation and colors, in a league on an MLB schedule. */
    uses_club_looks: boolean;
    /** Changes since the last season started, or since it ended once it has, oldest first. */
    rule_changes: LeagueRuleUpdate[];
    status: LeagueStatus;
    /** False when a release in the card pool is private or unpublished, which keeps the league from being public. */
    is_pool_shared: boolean;
    created_at: string;
    updated_at: string;
};

/** A team on a league's list tile. Teams come in standings order once games are played, with
 *  the champion first; before that, in draft order. */
export type LeagueListTeam = {
    team_id: string;
    /** Null for a CPU team. */
    user_id: string | null;
    name: string;
    abbreviation: string;
    primary_color: string | null;
    secondary_color: string | null;
    logo_url: string | null;
    /** Its manager's avatar. Null for a CPU team. */
    avatar_url: string | null;
    wins: number;
    losses: number;
    win_pct: number;
    is_champion: boolean;
    is_on_the_clock: boolean;
    /** Only means something while the season is in `setup`, as on `LeagueTeam`. */
    is_ready: boolean;
};

export type LeagueListItem = Omit<League, 'join_code' | 'is_pool_shared' | 'uses_club_looks'> & {
    commissioner_name: string | null;
    /** Your request to join, for a league you aren't in. */
    my_request_status: LeagueRequestStatus | null;
    member_count: number;
    current_season_number: number | null;
    current_season_name: string | null;
    current_season_is_test: boolean;
    current_season_status: LeagueSeasonStatus | null;
    /** The latest season's teams. Empty before the first draft starts. */
    teams: LeagueListTeam[];
    /** The next overall pick and the draft's length, null unless a draft is running. */
    draft_pick: number | null;
    draft_total_picks: number | null;
    games_played: number;
    games_per_team: number | null;
    /** There's a replay of my team's games to watch first, so the teams have no records or champion yet. */
    has_replay: boolean;
};

/** One team's place in a league for as long as it runs, and who manages it now. Someone can manage several. */
export type LeagueSlot = {
    slot_id: string;
    league_id: string;
    /** Null for a CPU team. */
    user_id: string | null;
    display_name: string;
    draft_slot: number | null;
    joined_at: string;
    /** The CPU drafts for this manager until it's switched off. */
    is_cpu_controlled: boolean;
    username: string | null;
    avatar_url: string | null;
    /** The club whose schedule and division it plays, in a league on an MLB schedule. */
    mlb_club: string | null;
    /** Its division, in a league that names its own. */
    division: string | null;
    /** The clubs its cards are limited to, in a league that sets that per team. */
    card_teams: string[];
    /** Every team code its cards may have, old names of a franchise included. Null for any. */
    allowed_card_teams: string[] | null;
    /** The last season and day whose games its manager has watched the replay of. */
    recap_season: number;
    recap_day: number;
    /** How the sim runs the team. Null when that's neutral, and for any team but the viewer's own. */
    manager_preference: ManagerPreference | null;
};

/** What `updateLeagueSlot` can set. Only what the league's settings call for. */
export type LeagueSlotPlacement = Partial<{ mlb_club: string; division: string; card_teams: string[] }>;

export type MlbClub = {
    abbreviation: string;
    name: string;
    league: string;
    /** "AL EAST" */
    division: string;
};

export type LeagueJoinRequest = {
    user_id: string;
    display_name: string;
    status: LeagueRequestStatus;
    requested_at: string;
    username: string | null;
    avatar_url: string | null;
};

export type BracketConfig = {
    /** 0, 2, 4, 6, 8, 12 or 16. 6 gives the top 2 seeds a first-round bye, 12 the top 4. */
    teams: number;
    /** One odd length per round, first round first. */
    series_lengths: number[];
};

export type SeasonConfig = {
    games_per_team: number;
    postseason: BracketConfig;
};

export const DEFAULT_SEASON_CONFIG: SeasonConfig = {
    games_per_team: 162,
    postseason: { teams: 4, series_lengths: [5, 7] },
};

export type LeagueSeason = {
    season_id: string;
    league_id: string;
    season_number: number;
    /** What the commissioner calls it. Null to go by its number (`seasonName`). */
    name: string | null;
    /** Left out of the league's history. */
    is_test: boolean;
    status: LeagueSeasonStatus;
    config: Partial<SeasonConfig>;
    /** The league's rules when it started, which it keeps however they change later. */
    rules: LeagueRulesSnapshot;
    seed: number | null;
    champion_team_id: string | null;
    /** Null until the season is complete, here and in `summary`, or when the league gives none out. */
    awards: SeasonAwards | null;
    /** Standings, leaders and postseason so far - null until the first games are played. */
    summary: SeasonSimSummary | null;
    /** The last day with games played, 0 before the first. */
    last_day: number;
    /** When every team counts as ready to start. Null without a deadline. */
    ready_by: string | null;
    created_at: string;
    completed_at: string | null;
    job_status: LeagueJobStatus;
    job_progress: number;
    job_total: number;
    job_error: string | null;
    job_started_at: string | null;
};

export type LeagueTeam = {
    season_id: string;
    slot_id: string;
    team_id: string;
    user_id: string | null;
    display_name: string;
    /** Who runs it, as shown: "@username", "CPU", or their name here when they have no username. */
    manager: string;
    draft_slot: number | null;
    /** The CPU drafts for this team's manager until it's switched off. */
    is_cpu_controlled: boolean;
    name: string;
    abbreviation: string;
    primary_color: string | null;
    secondary_color: string | null;
    logo_url: string | null;
    /** Its abbreviation and colors are its MLB club's, so its manager can't change them. */
    has_club_look: boolean;
    /** While rosters are being finalized: its manager said so, the deadline passed, or the CPU runs it. */
    is_ready: boolean;
};

/** The team a manager has in for the next season of a league without a draft. */
export type LeagueEntry = Pick<LeagueTeam, 'slot_id' | 'team_id' | 'name' | 'abbreviation' | 'primary_color' | 'secondary_color' | 'logo_url'> & {
    /** Whose Team Builder team it is, who's the one that can edit it. */
    owner_user_id: string;
    /** What keeps it from playing, from a rule change or an edit since it was entered. */
    problems: string[];
};

/** What a league team's points go to. The bench counts with the lineup. */
export type TeamPointsGroup = 'lineup' | 'rotation' | 'bullpen';

/** A league team at a glance, for its tile in the Teams tab. */
export type LeagueTeamPreview = {
    team_id: string;
    /** Its cards only get images once every roster spot is filled. */
    is_full: boolean;
    /** As the league prices them. */
    points: number;
    points_by_group: Record<TeamPointsGroup, number>;
    /** Its best three, one per player. No `thumbnail_path` until it has been rendered (`fetchLeagueTeamThumbnail`). */
    top_cards: { card_id: string; name: string; thumbnail_path: string | null }[];
};

/** One of my own teams against a league's rules. No problems means it can be entered. */
export type LeagueTeamOption = {
    team_id: string;
    /** As the league prices it. Null when that couldn't be worked out. */
    points: number | null;
    problems: string[];
};

/** A team that couldn't join as a CPU team. No name when it isn't one the commissioner may use. */
export type SkippedCpuTeam = { team_id: string; name: string | null; problems: string[] };

export type LeagueState = {
    league: League;
    slots: LeagueSlot[];
    /** Commissioner only, until the first draft. Pending first. */
    join_requests: LeagueJoinRequest[];
    /** Always empty in a league that drafts. */
    entries: LeagueEntry[];
    /** The clubs teams can be given. Empty unless the league's schedule or card limits use them. */
    mlb_clubs: MlbClub[];
    season: LeagueSeason | null;
    /** Every season so far, oldest first. */
    seasons: Pick<LeagueSeason, 'season_number' | 'name' | 'is_test'>[];
    teams: LeagueTeam[];
    /** The slots I manage. Empty when looking in on a public league. */
    my_slot_ids: string[];
    /** Head or co. */
    is_commissioner: boolean;
    is_head_commissioner: boolean;
    /** Other people's messages in the league's chat I haven't read. 0 for someone looking in. */
    chat_unread_count: number;
};

/** What someone sees of a league before joining. */
export type LeaguePreview = Omit<LeagueAccess, 'is_listed'> & LeagueLook & {
    league_id: string;
    name: string;
    status: LeagueStatus;
    showdown_set: string;
    settings: LeagueSettings;
    commissioner_name: string | null;
    slots: { display_name: string; avatar_url: string | null; is_bot: boolean; commissioner_role: CommissionerRole | null }[];
    editions: { edition_id: string; name: string; release_name: string; card_count: number }[];
    /** The team this code hands over, when it's an invite to one and not the league's own. */
    invited_team: {
        /** Null before the first season. */
        name: string | null;
        /** Null for a CPU team. */
        manager_name: string | null;
        is_mine: boolean;
    } | null;
    is_member: boolean;
    my_request_status: LeagueRequestStatus | null;
};

/** The league you're looking to join: by its code, or a public one by id. */
export type LeagueJoinTarget = { code: string } | { leagueId: string };

/** You're in (`state`), or waiting on the commissioner (`preview`, with your request on it). */
export type JoinLeagueResult = { state: LeagueState; preview?: undefined } | { preview: LeaguePreview; state?: undefined };

export type DraftPick = {
    overall_pick: number;
    round: number;
    slot_id: string;
    release_card_id: string;
    source_card_id: string | null;
    card_source?: LeaguePoolSource | null;
    is_auto: boolean;
    picked_at?: string;
    name: string;
    year?: string | null;
    team?: string | null;
    points: number;
    player_type?: string | null;
    bref_id?: string | null;
    positions_and_defense?: Record<string, number> | null;
    roster_position?: string;
};

/** What one of my teams still needs. */
export type DraftMyRoster = {
    picks_left: number;
    points: number;
    open_field_positions: string[];
    open_rotation_roles: string[];
    bullpen_count: number;
    bench_count: number;
    hard_needs: number;
    slack: number;
};

export type DraftState = {
    status: LeagueSeasonStatus;
    total_picks: number;
    rounds: number;
    next_pick: number | null;
    current_round: number | null;
    on_the_clock_slot_id: string | null;
    upcoming: { overall_pick: number; round: number; slot_id: string }[];
    teams: LeagueTeam[];
    picks: DraftPick[];
    /** Each of my teams, by slot id. */
    my_rosters: Record<string, DraftMyRoster>;
};

export type DraftPayload = {
    season: LeagueSeason;
    draft: DraftState;
};

export type SeasonPayload = {
    season: LeagueSeason;
    teams: LeagueTeam[];
    is_commissioner: boolean;
};

export type SimTarget = 'day' | 'week' | 'month' | 'regular_end' | 'round' | 'postseason_end';

export type LeagueGame = {
    game_index: number;
    day: number;
    round: string;
    series_id: string | null;
    home_key: string;
    away_key: string;
    home_score: number | null;
    away_score: number | null;
    status: 'scheduled' | 'final';
    result?: Record<string, unknown> | null;
};

export type LeagueRecapGame = {
    date: string;
    /** 'REG', or a postseason round. */
    round: string;
    opponent: string;
    is_home: boolean;
    runs_scored: number;
    runs_allowed: number;
    is_win: boolean;
    /** The regular-season record after this game. */
    wins: number;
    losses: number;
    /** Simmed since its manager last watched. */
    is_new: boolean;
};

/** One of my teams' season so far, with the games I haven't watched marked. */
export type LeagueRecap = {
    slot_id: string;
    season_number: number;
    /** Pass back to `markRecapsSeen`. */
    through_day: number;
    games_per_team: number | null;
    team: LeagueTeam;
    games: LeagueRecapGame[];
};

export type LeagueHistoryEntry = {
    season_id: string;
    season_number: number;
    name: string | null;
    is_test: boolean;
    status: LeagueSeasonStatus;
    awards: SeasonAwards | null;
    completed_at: string | null;
    champion_team_id: string | null;
    champion_name: string | null;
    champion_abbreviation: string | null;
    champion_primary_color: string | null;
    champion_secondary_color: string | null;
    champion_manager: string | null;
    /** The rules it was played by. */
    rules: LeagueRulesSnapshot;
};

/** The last round a team got to, `CHAMPION` for winning it all, or null for missing the postseason. */
export type LeagueFinish = 'WC' | 'DIV' | 'CS' | 'WS' | 'CHAMPION' | null;

/** One team's results in one season. */
export type LeagueTeamSeason = Pick<LeagueTeam, 'slot_id' | 'team_id' | 'user_id' | 'display_name' | 'manager' | 'name' | 'abbreviation' | 'primary_color' | 'secondary_color' | 'logo_url'> & {
    season_number: number;
    season_name: string | null;
    is_test: boolean;
    status: LeagueSeasonStatus;
    /** Its key in the schedule. */
    team_key: string;
    wins: number;
    losses: number;
    runs_scored: number;
    runs_allowed: number;
    is_division_winner: boolean;
    playoff_seed: number | null;
    finish: LeagueFinish;
    postseason_wins: number;
    postseason_losses: number;
    longest_win_streak: number;
    longest_losing_streak: number;
};

type WinLoss = { wins: number; losses: number };

/** Whether a result was good or bad, and whether the card or luck had more to do with it. */
export type ReportVerdict = 'good_card' | 'good_luck' | 'even' | 'bad_luck' | 'bad_card';

/** Runs above or below the league's average for the same position: `card_runs` is what the chart should have
 *  given, `luck_runs` the rest. */
type ReportRuns = { runs: number; card_runs: number; luck_runs: number; verdict: ReportVerdict };

/** A lineup position, the rotation ('SP') or the bullpen ('RP'). Ranks are among the league's teams, best and most points first. */
export type ReportSpot = ReportRuns & { spot: string; rank: number; points: number; points_rank: number; players: ReportSpotPlayer[] };

/** Someone the team used at a spot, most playing time there first. `share` (0-1) is of the team's time at the spot,
 *  and `runs` is only what they did there, so a spot's players add up to it. */
export type ReportSpotPlayer = { card_id: string; name: string; card_year: string | null; share: number; runs: number };

/** The catcher's arm on steals, the infield on double plays and the outfield on runners trying for an extra base.
 *  `card_runs` is what the rating is worth over the league's average one, `luck_runs` the dice and how fast the runners were. */
export type ReportDefense = ReportRuns & {
    group: 'CA' | 'IF' | 'OF';
    rank: number;
    rating: number;
    league_rating: number;
    /** Times a runner could have gone, or a double play could have been turned. */
    chances: number;
    attempts: number;
    outs: number;
    /** What the league's average team would have faced in as many chances. */
    league_attempts: number;
    league_out_rate: number;
};

/** What a report needs to name a card and open it. */
export type ReportCardIdentity = {
    card_id: string;
    card_source: string;
    player_id: string;
    player_type: 'Hitter' | 'Pitcher';
    name: string;
    card_year: string | null;
    card_team: string | null;
    points: number;
    command: number;
};

export type ReportCard = ReportRuns & ReportCardIdentity & {
    /** Where it played, most often first. */
    spots: string[];
    stats: Record<string, number>;
    /** Against, for a pitcher. */
    ops: number;
    expected_ops: number | null;
    /** What its Fielding or Arm was worth, already in its runs. Null for pitchers, and for a season played before defense was tracked. */
    fielding_runs: number | null;
    /** Its cost, plus or minus its luck runs at the league's going rate (`points_per_run`). Null without enough playing
     *  time, and for a season played before defense was tracked. */
    sim_points: number | null;
};

type PitcherUsage = ReportCardIdentity & WinLoss & {
    games: number;
    innings: number;
    /** Null for a pitcher who never got in, like `era`. */
    innings_per_game: number | null;
    era: number | null;
    saves: number;
    blown_saves: number;
};

/** Games started only. A pitcher who also came in as a reliever has a `BullpenUsage` too. */
export type StarterUsage = PitcherUsage & {
    /** The IP on the card. */
    card_ip: number | null;
    /** Starts someone else had to finish that ended before the card's IP. */
    short_starts: number | null;
    /** Starts that went past it. */
    long_starts: number | null;
};

export type BullpenUsage = PitcherUsage & {
    innings_share: number;
    /** First and last inning of the middle half of his entrances. Empty if there weren't any. */
    entered: number[];
    /** The score as he came in. */
    ahead: number;
    tied: number;
    behind: number;
    /** Within 3 runs either way. */
    close: number;
    /** Games that came a day after another one. */
    back_to_back: number;
};

/** Every game is a start: the sim never pinch hits or pinch runs. */
export type BenchUsage = ReportCardIdentity & {
    games: number;
    games_share: number;
    pa: number;
    ops: number | null;
    /** Most often first. */
    positions: { position: string; games: number }[];
    filled_in_for: { card_id: string; name: string; games: number }[];
};

/** Regular season, most used first. A card that never played is in here with 0 games. */
export type TeamUsage = {
    games: number;
    starters: StarterUsage[];
    bullpen: BullpenUsage[];
    bench: BenchUsage[];
    /** Some relievers came in mid-inning before the score was kept, so theirs is from the start of the inning. */
    is_entry_score_estimated: boolean;
};

/** Cards on other teams that did better at a position than the one this team used, for about the same points. */
export type ReportIdea = { spot: string; current: ReportCard & { team_key: string }; cards: (ReportCard & { team_key: string })[] };

export type LeagueTeamReport = {
    season_number: number;
    team: LeagueTeamSeason;
    team_count: number;
    record: {
        /** What the runs it scored and allowed point to. */
        expected_wins: number;
        runs_scored_rank: number;
        runs_allowed_rank: number;
        splits: Record<'home' | 'road' | 'one_run' | 'winning_teams', WinLoss>;
        months: (WinLoss & { month: number })[];
    };
    /** Worst first. */
    spots: ReportSpot[];
    /** Null for a season played before this was tracked. */
    defense: ReportDefense[] | null;
    /** Points for each run over `FULL_SEASON_PA`. Kinds of card without a going rate are left out. */
    points_per_run: Partial<Record<'hitter' | 'SP' | 'RP', number>>;
    /** Worst first. */
    cards: ReportCard[];
    usage: TeamUsage;
    /** Null unless I manage the team. */
    ideas: ReportIdea[] | null;
};

export type LeagueAllTimeTeam = WinLoss & {
    slot_id: string;
    /** Its most recent season. */
    latest: LeagueTeamSeason;
    win_pct: number;
    runs_scored: number;
    runs_allowed: number;
    championships: number;
    pennants: number;
    division_titles: number;
    playoff_trips: number;
    /** Oldest first. */
    seasons: Pick<LeagueTeamSeason, 'season_number' | 'season_name' | 'status' | 'wins' | 'losses' | 'finish' | 'playoff_seed' | 'is_division_winner' | 'name' | 'abbreviation' | 'user_id' | 'manager'>[];
};

export type LeagueLeaderBoard = {
    key: string;
    label: string;
    player_type: 'Hitter' | 'Pitcher';
    entries: { card_id: string; card_year: string | null; name: string; value: number; teams: string[]; seasons: number[];
        /** Everyone who managed it, one per person. */
        managers: string[];
        /** Average over finished regular seasons. Null for rates and awards. */
        per_season: number | null }[];
};

export type LeagueRecord = {
    label: string;
    value: string;
    holders: { season_number: number; slot_id: string; abbreviation: string; name: string; manager: string; opponent?: string }[];
};

export type LeagueHistoryTotals = {
    standings: LeagueAllTimeTeam[];
    /** `awards` counts wins, over every season. */
    leaders: Record<'career' | 'season' | 'awards', LeagueLeaderBoard[]>;
    records: LeagueRecord[];
};

/** One card's season with one team. */
export type LeaguePlayerSeason = {
    season_number: number;
    season_name: string | null;
    /** Listed, but not in the totals or awards. */
    is_test: boolean;
    slot_id: string;
    team: Pick<LeagueTeam, 'team_id' | 'name' | 'abbreviation' | 'primary_color' | 'secondary_color'>;
    manager: string;
    regular: Record<string, number> | null;
    postseason: Record<string, number> | null;
};

/** One card's whole time in a league. A player's other cards are apart. */
export type LeaguePlayer = {
    card_id: string;
    card_source: string;
    card_year: string | null;
    card_team: string | null;
    name: string;
    player_type: 'Hitter' | 'Pitcher';
    points: number;
    command: number;
    /** Storage path of its rendered image. Null when there isn't one yet (`fetchLeagueCardImage`). */
    image_path: string | null;
    /** One per team, newest first. */
    seasons: LeaguePlayerSeason[];
    regular: Record<string, number> | null;
    postseason: Record<string, number> | null;
    awards: { season_number: number; label: string }[];
};

/** One player's box score line in one game. */
export type LeaguePlayerGame = Omit<LeagueGame, 'result'> & { date: string; line: { stats: { summary?: string } } };

// =============================================================================
// MARK: - REQUESTS
// =============================================================================

async function request<T>(path: string, token: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
    // A form (an upload) goes as it is: the browser sets its content type, boundary included
    const form = init.body instanceof FormData ? init.body : null;
    const res = await fetch(`${API_BASE}${path}`, {
        method: init.method ?? 'GET',
        headers: {
            ...(token ? { Authorization: `Bearer ${token}` } : {}),
            ...(init.body !== undefined && !form ? { 'Content-Type': 'application/json' } : {}),
        },
        body: form ?? (init.body !== undefined ? JSON.stringify(init.body) : undefined),
    });
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new LeagueRequestError(err.error || `Request failed: ${res.status}`, res.status);
    }
    return res.json();
}

/** A failed league request. `status` 409 means the board or season moved - refetch and retry. */
export class LeagueRequestError extends Error {
    status: number;
    constructor(message: string, status: number) {
        super(message);
        this.status = status;
    }
}

const leaguePath = (leagueId: string) => `/leagues/${leagueId}`;
const seasonPath = (leagueId: string, seasonNumber: number) => `${leaguePath(leagueId)}/seasons/${seasonNumber}`;

// Leagues

export const fetchMyLeagues = (token: string) =>
    request<LeagueListItem[]>('/leagues/mine', token);

/** Public leagues with a seat left that you aren't in, closest to full first. */
export const fetchOpenLeagues = (token: string) =>
    request<LeagueListItem[]>('/leagues/open', token);

/** Leagues shown in Public Leagues for anyone to look through, latest changed first. Works signed out, with an empty token. */
export const fetchPublicLeagues = (token: string) =>
    request<LeagueListItem[]>('/leagues/public', token);

/** `edition_ids` for a RELEASE card pool, `showdown_set` for a BOT one, and `settings.wotc_sets` for a WOTC one. */
export const createLeague = (token: string, payload: { name: string; edition_ids?: string[]; showdown_set?: string; settings: Partial<LeagueSettings>; display_name?: string; primary_color?: string; secondary_color?: string } & LeagueAccess) =>
    request<LeagueState>('/leagues', token, { method: 'POST', body: payload });

/** What a league's cards come from, and the rules on them, as creating or updating one sends it. */
export type CardPoolPayload = { settings: Partial<LeagueSettings>; showdown_set?: string; edition_ids?: string[] };

/** How many cards a league's rules have to draw on, against how many its teams need. */
export type CardPoolSize = {
    available: number;
    needed: number;
    /** The teams `needed` covers: 1 when teams may share cards. */
    team_count: number;
    /** Counts players rather than cards, since each can only go once. */
    counts_players: boolean;
    /** The kind of roster spot with the least to spare. */
    thinnest: { spots: string; needed: number; available: number; is_thin: boolean } | null;
    /** Why the pool can't fill the rosters. */
    problem: string | null;
};

/** `leagueId` when changing a league's rules, as its commissioner. */
export const fetchCardPoolSize = (token: string, payload: CardPoolPayload, leagueId?: string) =>
    request<CardPoolSize>('/leagues/card_pool/size', token, { method: 'POST', body: { ...payload, league_id: leagueId } });

export const fetchLeague = (token: string, leagueId: string) =>
    request<LeagueState>(leaguePath(leagueId), token);

/** Any team in the league, which `fetchTeam` won't return: league teams are private outside it. */
export const fetchLeagueTeam = (token: string, leagueId: string, teamId: string) =>
    request<Team>(`${leaguePath(leagueId)}/teams/${teamId}`, token);

/** Previews of the season's teams, or between seasons the ones entered for the next (none of those for visitors). */
export const fetchLeagueTeamPreviews = (token: string, leagueId: string) =>
    request<LeagueTeamPreview[]>(`${leaguePath(leagueId)}/team_previews`, token);

/** The small image of one of a full team's top cards. The first ask renders it (a few seconds). */
export const fetchLeagueTeamThumbnail = (token: string, leagueId: string, teamId: string, cardId: string) =>
    request<{ thumbnail_path: string }>(`${leaguePath(leagueId)}/teams/${teamId}/cards/${encodeURIComponent(cardId)}/thumbnail`, token);

export const updateLeague = (token: string, leagueId: string, payload: { name?: string; settings?: Partial<LeagueSettings>; showdown_set?: string; edition_ids?: string[]; primary_color?: string; secondary_color?: string; uses_club_looks?: boolean } & Partial<LeagueAccess>) =>
    request<LeagueState>(leaguePath(leagueId), token, { method: 'PATCH', body: payload });

/** Set the league's logo. Commissioner only. */
export function uploadLeagueLogo(token: string, leagueId: string, file: File) {
    const body = new FormData();
    body.append('logo', file);
    return request<LeagueState>(`${leaguePath(leagueId)}/logo`, token, { method: 'POST', body });
}

export const deleteLeagueLogo = (token: string, leagueId: string) =>
    request<LeagueState>(`${leaguePath(leagueId)}/logo`, token, { method: 'DELETE' });

export const previewLeague = (token: string, target: LeagueJoinTarget) =>
    request<LeaguePreview>('code' in target ? `/leagues/code/${encodeURIComponent(target.code.trim())}` : `${leaguePath(target.leagueId)}/preview`, token);

export const joinLeague = (token: string, target: LeagueJoinTarget, displayName?: string) =>
    request<JoinLeagueResult>(
        'code' in target ? `/leagues/join/${encodeURIComponent(target.code.trim())}` : `${leaguePath(target.leagueId)}/join`,
        token, { method: 'POST', body: { display_name: displayName } },
    );

export const withdrawLeagueRequest = (token: string, leagueId: string) =>
    request<{ withdrawn: boolean }>(`${leaguePath(leagueId)}/join`, token, { method: 'DELETE' });

export const answerLeagueRequest = (token: string, leagueId: string, userId: string, approve: boolean) =>
    request<LeagueState>(`${leaguePath(leagueId)}/requests/${encodeURIComponent(userId)}`, token, { method: 'POST', body: { approve } });

/** Give someone already in the league another team to manage, before the first season starts. Commissioner only. */
export const addLeagueSlot = (token: string, leagueId: string, userId: string) =>
    request<LeagueState>(`${leaguePath(leagueId)}/slots`, token, { method: 'POST', body: { user_id: userId } });

/** Remove a team, or give up your own. Someone's last team takes them out of the league. */
export const removeLeagueSlot = (token: string, leagueId: string, slotId: string) =>
    request<LeagueState>(`${leaguePath(leagueId)}/slots/${slotId}`, token, { method: 'DELETE' });

/** Set a team's MLB club, division or card limits between seasons. The commissioner's, except that a manager
 *  can take an open club for their own team before the first season. */
export const updateLeagueSlot = (token: string, leagueId: string, slotId: string, placement: LeagueSlotPlacement) =>
    request<LeagueState>(`${leaguePath(leagueId)}/slots/${slotId}`, token, { method: 'PATCH', body: placement });

/** Hand a team to someone else in the league. Past seasons stay with whoever ran it then. Commissioner only. */
export const setSlotManager = (token: string, leagueId: string, slotId: string, userId: string) =>
    request<LeagueState>(`${leaguePath(leagueId)}/slots/${slotId}/manager`, token, { method: 'PUT', body: { user_id: userId } });

/** The code that lets whoever uses it take a team over: the one it has, or a new one. Commissioner only. */
export const createSlotInvite = (token: string, leagueId: string, slotId: string) =>
    request<{ code: string }>(`${leaguePath(leagueId)}/slots/${slotId}/invite`, token, { method: 'POST' });

export type InvitableUser = {
    username: string;
    avatar_url: string | null;
    primary_color: string | null;
    is_in_league: boolean;
    /** What keeps them from being invited. */
    problem: string | null;
};

/** Who goes by exactly this username, if anyone. Commissioner only. */
export const findUserToInvite = (token: string, leagueId: string, slotId: string, username: string) =>
    request<{ user: InvitableUser | null }>(`${leaguePath(leagueId)}/slots/${slotId}/invite/user?${new URLSearchParams({ username })}`, token);

/** Send someone a team's invite as a notification. */
export const inviteUserToSlot = (token: string, leagueId: string, slotId: string, username: string) =>
    request<{ invited: boolean }>(`${leaguePath(leagueId)}/slots/${slotId}/invite/user`, token, { method: 'POST', body: { username } });

export const cancelSlotInvite = (token: string, leagueId: string, slotId: string) =>
    request<{ cancelled: boolean }>(`${leaguePath(leagueId)}/slots/${slotId}/invite`, token, { method: 'DELETE' });

/** Make someone in the league a co-commissioner, its head commissioner, or (null) an ordinary member. Head commissioner only, except stepping down. */
export const setCommissioner = (token: string, leagueId: string, userId: string, role: CommissionerRole | null) =>
    request<LeagueState>(`${leaguePath(leagueId)}/commissioners/${userId}`, token, { method: 'PUT', body: { role } });

/** Hand a team's drafting to the CPU, or give it back: your own, or anyone's as commissioner. */
export const setSlotCpuControl = (token: string, leagueId: string, slotId: string, enabled: boolean) =>
    request<LeagueState>(`${leaguePath(leagueId)}/slots/${slotId}/cpu`, token, { method: 'PUT', body: { enabled } });

/** Set how the sim runs one of your own teams, at any time. Games already being simmed finish with the old one. */
export const setSlotManagerPreference = (token: string, leagueId: string, slotId: string, manager: ManagerPreference) =>
    request<LeagueState>(`${leaguePath(leagueId)}/slots/${slotId}/manager_preference`, token, { method: 'PUT', body: { manager } });

export const fetchLeagueHistory = (token: string, leagueId: string) =>
    request<LeagueHistoryEntry[]>(`${leaguePath(leagueId)}/history`, token);

// Reports

/** All-time standings, leaders and records. */
/** Just the all-time standings, best record first. Much quicker than all the totals. */
export const fetchLeagueAllTimeStandings = (token: string, leagueId: string) =>
    request<LeagueAllTimeTeam[]>(`${leaguePath(leagueId)}/history/standings`, token);

export const fetchLeagueHistoryTotals = (token: string, leagueId: string) =>
    request<LeagueHistoryTotals>(`${leaguePath(leagueId)}/history/totals`, token);

export const fetchTeamReport = (token: string, leagueId: string, seasonNumber: number, slotId: string) =>
    request<LeagueTeamReport>(`${seasonPath(leagueId, seasonNumber)}/reports/${slotId}`, token);

export const fetchLeaguePlayer = (token: string, leagueId: string, cardId: string) =>
    request<LeaguePlayer>(`${leaguePath(leagueId)}/players/${encodeURIComponent(cardId)}`, token);

/** The card's image, for one without an `image_path` yet. The first ask renders it (a few seconds), or fails signed out. */
export const fetchLeagueCardImage = (token: string, leagueId: string, cardId: string) =>
    request<{ storage_path: string }>(`${leaguePath(leagueId)}/cards/${encodeURIComponent(cardId)}/image`, token);

export const fetchPlayerGames = (token: string, leagueId: string, cardId: string, { season_number, slot_id }: Pick<LeaguePlayerSeason, 'season_number' | 'slot_id'>) =>
    request<LeaguePlayerGame[]>(`${seasonPath(leagueId, season_number)}/player_games?${new URLSearchParams({ slot_id, card_id: cardId })}`, token);

// Draft

export const startDraft = (token: string, leagueId: string, seasonNumber: number, order?: string[]) =>
    request<DraftPayload>(`${seasonPath(leagueId, seasonNumber)}/draft/start`, token, { method: 'POST', body: { order } });

export const fetchDraft = (token: string, leagueId: string, seasonNumber: number) =>
    request<DraftPayload>(`${seasonPath(leagueId, seasonNumber)}/draft`, token);

/** Call off a draft that isn't finished, throwing away its picks. Commissioner only. */
export const cancelDraft = (token: string, leagueId: string, seasonNumber: number) =>
    request<LeagueState>(`${seasonPath(leagueId, seasonNumber)}/draft`, token, { method: 'DELETE' });

/** Realtime channel pinged on every change to a season's draft. Matches `RealtimeBroadcaster.league_draft_topic`. */
export const leagueDraftTopic = (leagueId: string, seasonNumber: number) => `league-draft:${leagueId}:${seasonNumber}`;
export const DRAFT_CHANGED_EVENT = 'draft_changed';

/** Realtime channel pinged when a message is sent or deleted in a league's chat. Matches `RealtimeBroadcaster.league_chat_topic`.
 *  The messages are comments on the league (`api/comments.ts`). */
export const leagueChatTopic = (leagueId: string) => `league-chat:${leagueId}`;
export const LEAGUE_CHAT_CHANGED_EVENT = 'chat_changed';

/** I've read the league's chat up to this message. */
export const markLeagueChatRead = (token: string, leagueId: string, messageId: string) =>
    request<{ read: boolean }>(`/leagues/${leagueId}/chat/read`, token, { method: 'POST', body: { message_id: messageId } });

/** Draft `releaseCardId` (into `rosterPosition`, or the first open spot it fits when omitted),
 *  or auto-pick when `releaseCardId` is null. */
export const makeDraftPick = (token: string, leagueId: string, seasonNumber: number, releaseCardId: string | null, rosterPosition?: string | null) =>
    request<DraftPayload>(`${seasonPath(leagueId, seasonNumber)}/draft/pick`, token, {
        method: 'POST',
        body: releaseCardId
            ? { release_card_id: releaseCardId, ...(rosterPosition ? { roster_position: rosterPosition } : {}) }
            : { auto: true },
    });

/** Restart CPU picks that stopped partway. Does nothing while a manager is on the clock. */
export const resumeDraft = (token: string, leagueId: string, seasonNumber: number) =>
    request<DraftPayload>(`${seasonPath(leagueId, seasonNumber)}/draft/resume`, token, { method: 'POST' });

/** Move one of my drafted players into an open roster position, or swap it with another of my players. */
export const moveRosterPlayer = (token: string, leagueId: string, seasonNumber: number, move: RosterMove) =>
    request<DraftPayload>(`${seasonPath(leagueId, seasonNumber)}/roster/move`, token, {
        method: 'POST',
        body: { release_card_id: move.cardId, to_position: move.toPosition, swap_with_card_id: move.swapWithCardId },
    });

// Brought teams (leagues without a draft)

/** Every team I've built, checked against the league's rules for one of my slots. */
export const fetchTeamOptions = (token: string, leagueId: string, slotId: string) =>
    request<LeagueTeamOption[]>(`${leaguePath(leagueId)}/team_options?slot_id=${slotId}`, token);

/** Enter one of my teams in one of my slots for the next season, or take it back out with null. */
export const setLeagueEntry = (token: string, leagueId: string, slotId: string, teamId: string | null) =>
    request<LeagueState>(`${leaguePath(leagueId)}/entry`, token, { method: 'PUT', body: { slot_id: slotId, team_id: teamId } });

const MAX_TEAMS_CHECKED = 100;

/** What the CPU could play, for an open seat or (`slotId`) a CPU team already in the league. Commissioner only. */
export async function checkCpuTeams(token: string, leagueId: string, teamIds: string[], slotId: string | null): Promise<LeagueTeamOption[]> {
    const chunks = Array.from({ length: Math.ceil(teamIds.length / MAX_TEAMS_CHECKED) }, (_, i) => teamIds.slice(i * MAX_TEAMS_CHECKED, (i + 1) * MAX_TEAMS_CHECKED));
    const checked = await Promise.all(chunks.map(team_ids =>
        request<LeagueTeamOption[]>(`${leaguePath(leagueId)}/cpu_teams/check`, token, { method: 'POST', body: { team_ids, slot_id: slotId } })));
    return checked.flat();
}

/** Fill open seats with CPU teams playing these rosters, before the first season. Commissioner only. */
export const addCpuTeams = (token: string, leagueId: string, teamIds: string[]) =>
    request<{ state: LeagueState; skipped: SkippedCpuTeam[] }>(`${leaguePath(leagueId)}/cpu_teams`, token, { method: 'POST', body: { team_ids: teamIds } });

/** Pick the team a CPU team plays next season, or null to have the CPU build one. Commissioner only. */
export const setCpuTeam = (token: string, leagueId: string, slotId: string, teamId: string | null) =>
    request<LeagueState>(`${leaguePath(leagueId)}/slots/${slotId}/cpu_team`, token, { method: 'PUT', body: { team_id: teamId } });

/** Check every entered team against the rules again, as the commissioner. */
export const checkLeagueEntries = (token: string, leagueId: string) =>
    request<LeagueState>(`${leaguePath(leagueId)}/entries/check`, token, { method: 'POST' });

/** Start a season with copies of the teams everyone entered. */
export const startWithEnteredTeams = (token: string, leagueId: string, seasonNumber: number) =>
    request<SeasonPayload>(`${seasonPath(leagueId, seasonNumber)}/teams/start`, token, { method: 'POST' });

// Seasons

export const fetchSeason = (token: string, leagueId: string, seasonNumber: number) =>
    request<SeasonPayload>(seasonPath(leagueId, seasonNumber), token);

export const updateSeasonConfig = (token: string, leagueId: string, seasonNumber: number, config: SeasonConfig) =>
    request<SeasonPayload>(`${seasonPath(leagueId, seasonNumber)}/config`, token, { method: 'PUT', body: config });

/** Whether my team's lineup is set for the season to start. */
export const setTeamReady = (token: string, leagueId: string, seasonNumber: number, slotId: string, ready: boolean) =>
    request<SeasonPayload>(`${seasonPath(leagueId, seasonNumber)}/teams/${slotId}/ready`, token, { method: 'PUT', body: { ready } });

/** Commissioner: name a season (null for its number) or mark it as a test, at any time. */
export const updateSeason = (token: string, leagueId: string, seasonNumber: number, payload: Partial<Pick<LeagueSeason, 'name' | 'is_test'>>) =>
    request<SeasonPayload>(seasonPath(leagueId, seasonNumber), token, { method: 'PATCH', body: payload });

/** Commissioner: when every team counts as ready (an ISO time), or null for no deadline. */
export const setReadyBy = (token: string, leagueId: string, seasonNumber: number, readyBy: string | null) =>
    request<SeasonPayload>(`${seasonPath(leagueId, seasonNumber)}/ready_by`, token, { method: 'PUT', body: { ready_by: readyBy } });

export const startSeason = (token: string, leagueId: string, seasonNumber: number) =>
    request<SeasonPayload>(`${seasonPath(leagueId, seasonNumber)}/start`, token, { method: 'POST' });

export const simSeason = (token: string, leagueId: string, seasonNumber: number, until: SimTarget) =>
    request<SeasonPayload>(`${seasonPath(leagueId, seasonNumber)}/sim`, token, { method: 'POST', body: { until } });

/** My teams with games I haven't watched the replay of. Empty when I'm caught up. */
export const fetchSeasonRecaps = (token: string, leagueId: string, seasonNumber: number) =>
    request<LeagueRecap[]>(`${seasonPath(leagueId, seasonNumber)}/recaps`, token);

export const markRecapsSeen = (token: string, leagueId: string, seasonNumber: number, throughDay: number) =>
    request<{ seen: boolean }>(`${seasonPath(leagueId, seasonNumber)}/recaps/seen`, token, { method: 'POST', body: { through_day: throughDay } });

export const fetchSeasonGames = (token: string, leagueId: string, seasonNumber: number, filters: { day?: number; team?: string } = {}) => {
    const params = new URLSearchParams();
    if (filters.day !== undefined) params.set('day', String(filters.day));
    if (filters.team) params.set('team', filters.team);
    const query = params.toString();
    return request<LeagueGame[]>(`${seasonPath(leagueId, seasonNumber)}/games${query ? `?${query}` : ''}`, token);
};

export const fetchSeasonGame = (token: string, leagueId: string, seasonNumber: number, gameIndex: number) =>
    request<LeagueGame>(`${seasonPath(leagueId, seasonNumber)}/games/${gameIndex}`, token);

export const runItBack = (token: string, leagueId: string) =>
    request<SeasonPayload>(`${leaguePath(leagueId)}/seasons/run_it_back`, token, { method: 'POST' });
