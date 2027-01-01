/**
 * @fileoverview API client and TypeScript definitions for MLB Stats API integration
 * 
 * This module provides a comprehensive client for interacting with the MLB Stats API,
 * including fetching season data, player statistics, and game information.
 * 
 * 
 * @author Matt Gula
 * @version 4.0
 */

import { type ShowdownBotCard, type ShowdownBotCardAPIResponse, type ShowdownBotCardCompact } from "./showdownBotCard";
import { type Team as TeamBuilderTeam } from "./userTeams";
import { type CardDatabaseRecord } from "./card_db/cardDatabase";

const API_BASE = import.meta.env.PROD ? "/api" : "http://127.0.0.1:5000/api";

// ***************************
// API Client Functions
// ***************************

// Splits Cache (browser memory, lives for the page session)
const _splitsCache = new Map<string, SituationCode[]>();

export const fetchSplits = async (season: string): Promise<SituationCode[]> => {
    const cached = _splitsCache.get(season);
    if (cached) return cached;

    const response = await fetch(`${API_BASE}/metadata/splits?season=${encodeURIComponent(season)}`);
    if (!response.ok) {
        throw new Error(`Failed to fetch splits for season ${season}: ${response.statusText}`);
    }
    const data = await response.json();
    const splits = data.splits as SituationCode[];
    _splitsCache.set(season, splits);
    console.log(`Fetched splits for season ${season}:`, splits);
    return splits;
};

// Season Clubs Cache (browser memory, lives for the page session)
const _seasonClubsCache = new Map<string, Team[]>();

/** A season's MLB clubs, each with the Baseball Reference code it used that year (`bref_team_id`),
 *  which is what a card's team override takes. */
export const fetchSeasonClubs = async (season: string): Promise<Team[]> => {
    const cached = _seasonClubsCache.get(season);
    if (cached) return cached;

    const response = await fetch(`${API_BASE}/seasons/${encodeURIComponent(season)}/teams?sport_id=1`);
    if (!response.ok) {
        throw new Error(`Failed to fetch clubs for season ${season}: ${response.statusText}`);
    }
    const data = await response.json();
    const clubs = (data.teams as Team[]).filter(team => !!team.bref_team_id);
    _seasonClubsCache.set(season, clubs);
    return clubs;
};

/** A club a player appeared for in one season, from the stats archive */
export type PlayerSeasonClub = { team: string; games: number };

const _playerSeasonClubsCache = new Map<string, PlayerSeasonClub[] | null>();

/** The clubs a player appeared for in one season, in the order he played for them. Looks him up by
 *  `playerId` (Baseball Reference or MLB id) when known, otherwise by name. Null when the archive
 *  doesn't have him that season or the name matches more than one player. */
export const fetchPlayerSeasonClubs = async (
    { season, playerId, name }: { season: string; playerId?: string | null; name: string },
    signal?: AbortSignal,
): Promise<PlayerSeasonClub[] | null> => {
    const params = new URLSearchParams({ year: season, ...(playerId ? { player_id: playerId } : { name: name.trim() }) });
    const key = params.toString().toLowerCase();
    if (_playerSeasonClubsCache.has(key)) return _playerSeasonClubsCache.get(key)!;

    const response = await fetch(`${API_BASE}/players/clubs?${params}`, { signal });
    if (!response.ok) {
        throw new Error(`Failed to fetch clubs for player in ${season}: ${response.statusText}`);
    }
    const clubs = ((await response.json()).clubs ?? null) as PlayerSeasonClub[] | null;
    _playerSeasonClubsCache.set(key, clubs);
    return clubs;
};

export const fetchSeasons = async (): Promise<Season[]> => {
    const response = await fetch(`${API_BASE}/seasons/list`);
    if (!response.ok) {
        throw new Error(`Failed to fetch seasons: ${response.statusText}`);
    }
    const data = await response.json();
    return data.seasons as Season[];
};

export const fetchSeasonSports = async (season: Season): Promise<Sport[]> => {
    const response = await fetch(`${API_BASE}/seasons/${season.season_id}/sports`);
    if (!response.ok) {
        throw new Error(`Failed to fetch sports for season ${season.season_id}: ${response.statusText}`);
    }
    const data = await response.json();
    return data.sports as Sport[];
}

export const fetchSeasonLeagues = async (season: Season, sport: Sport): Promise<League[]> => {
    const response = await fetch(`${API_BASE}/seasons/${season.season_id}/leagues?sport_id=${sport.id}`);
    if (!response.ok) {
        throw new Error(`Failed to fetch leagues for season ${season.season_id} and sport ${sport.id}: ${response.statusText}`);
    }
    const data = await response.json();
    return data.leagues as League[];
}

export const fetchSeasonStandings = async (season: Season, leagues: League[], showdownSet?: string): Promise<{ [leagueAbbreviation: string]: Standings[] }> => {
    const standingsEntries = await Promise.all(
        leagues.map(async (league) => {
            const response = await fetch(`${API_BASE}/seasons/${season.season_id}/leagues/${league.id}/standings${showdownSet ? `?showdown_set=${showdownSet}` : ''}`);
            if (!response.ok) {
                throw new Error(`Failed to fetch standings for season ${season.season_id} and league ${league.id}: ${response.statusText}`);
            }

            const data = await response.json();
            const leagueKey = league.abbreviation ?? league.name;
            return [leagueKey, data.standings as Standings[]] as const;
        })
    );

    return Object.fromEntries(standingsEntries);
}

export const fetchSeasonTeams = async (season: Season, league: League, sportId: number): Promise<Team[]> => {
    const response = await fetch(`${API_BASE}/seasons/${season.season_id}/teams?league_id=${league.id}&sport_id=${sportId}`);
    if (!response.ok) {
        throw new Error(`Failed to fetch teams for season ${season.season_id} and league ${league.id}: ${response.statusText}`);
    }
    const data = await response.json();
    return data.teams as Team[];
}

export interface LeadersResponse {
    leaders: LeadersGroup[];
    cardData?: { [playerId: string]: ShowdownBotCard };
}

export const fetchSeasonLeaders = async (
    seasonId: string,
    categories?: string[],
    statGroups?: string[],
    limit: number = 5,
    showdownSet?: string
): Promise<LeadersResponse> => {
    let url = `${API_BASE}/seasons/${seasonId}/leaders?limit=${limit}`;
    if (categories && categories.length > 0) {
        url += `&categories=${encodeURIComponent(categories.join(','))}`;
    }
    if (statGroups && statGroups.length > 0) {
        url += `&stat_groups=${encodeURIComponent(statGroups.join(','))}`;
    }
    if (showdownSet) {
        url += `&showdown_set=${encodeURIComponent(showdownSet)}`;
    }
    const response = await fetch(url);
    if (!response.ok) {
        throw new Error(`Failed to fetch leaders for season ${seasonId}: ${response.statusText}`);
    }
    return response.json() as Promise<LeadersResponse>;
};

export interface AwardRecipientPosition {
    code?: string;
    name?: string;
    abbreviation?: string;
}

export interface AwardRecipientPlayer {
    id: number;
    name_first_last?: string;
    primary_position?: AwardRecipientPosition;
}

export interface AwardRecipient {
    id: string;
    name: string;
    date?: string;
    season?: string;
    player: AwardRecipientPlayer;
}

export type SeasonAwardsByLeague<T> = { AL: T | null; NL: T | null };

export interface SeasonAwards {
    MVP: SeasonAwardsByLeague<AwardRecipient>;
    CY: SeasonAwardsByLeague<AwardRecipient>;
    ROY: SeasonAwardsByLeague<AwardRecipient>;
    GG: SeasonAwardsByLeague<AwardRecipient[]>;
    SS: SeasonAwardsByLeague<AwardRecipient[]>;
}

export const fetchSeasonAwards = async (seasonId: string): Promise<SeasonAwards> => {
    const response = await fetch(`${API_BASE}/seasons/${seasonId}/awards`);
    if (!response.ok) {
        throw new Error(`Failed to fetch awards for season ${seasonId}: ${response.statusText}`);
    }
    const data = await response.json();
    return data.awards as SeasonAwards;
};

// Transactions cache (browser memory, lives for the page session). The backend refreshes every
// 30 minutes, so a session reusing one response loses nothing.
const _transactionsCache = new Map<string, TransactionFeed>();

export type TransactionFeedOptions = {
    showdownSet?: string;
    teamId?: number;
    /** YYYY-MM-DD: only moves on or after this date. Team net changes still cover the whole window. */
    since?: string;
    sort?: 'date' | 'points';
    limit?: number;
};

/** Trades and free-agent moves in the offseason leading into `seasonId`, each player with his card
 *  from the year before. `window_start` is null until the prior World Series is over. */
export const fetchSeasonTransactions = async (seasonId: string, options: TransactionFeedOptions = {}, signal?: AbortSignal): Promise<TransactionFeed> => {
    const params = new URLSearchParams();
    if (options.showdownSet) params.set('showdown_set', options.showdownSet);
    if (options.teamId !== undefined) params.set('team_id', String(options.teamId));
    if (options.since) params.set('since', options.since);
    if (options.sort) params.set('sort', options.sort);
    if (options.limit !== undefined) params.set('limit', String(options.limit));
    const url = `${API_BASE}/seasons/${seasonId}/transactions?${params}`;

    const cached = _transactionsCache.get(url);
    if (cached) return cached;

    const response = await fetch(url, { signal });
    if (!response.ok) {
        throw new Error(`Failed to fetch transactions for season ${seasonId}: ${response.statusText}`);
    }
    const data = await response.json();
    const feed = data.feed as TransactionFeed;
    _transactionsCache.set(url, feed);
    return feed;
};

export const fetchShowdownTeam = async (season: Season, teamId: number, sportId: number, teamAbbr: string, teamName?: string, showdownSet?: string): Promise<TeamBuilderTeam> => {
    const params = new URLSearchParams({ sport_id: String(sportId), team_abbr: teamAbbr });
    if (teamName) params.set('team_name', teamName);
    if (showdownSet) params.set('showdown_set', showdownSet);
    const response = await fetch(`${API_BASE}/seasons/${season.season_id}/teams/${teamId}/showdown_team?${params}`);
    if (!response.ok) {
        throw new Error(`Failed to fetch showdown team for season ${season.season_id} and team ${teamId}: ${response.statusText}`);
    }
    const data = await response.json();
    return data.team as TeamBuilderTeam;
}

/** A pre-processed historical team from internal.dim_historical_team.
 *  Identity is stored; `total_points` and `top_players` are computed per Showdown set. */
export type HistoricalTeam = {
    season: number;
    sport_id: number;
    team_id: number;
    name: string;
    abbreviation: string;
    bref_team_id?: string | null;
    league_id?: number | null;
    league_name?: string | null;
    division_name?: string | null;
    primary_color?: string | null;
    secondary_color?: string | null;
    roster_count: number;
    total_points: number;
    top_players?: CardDatabaseRecord[];
};

export type HistoricalSeasonRef = { season: number; team_count: number };

export const fetchHistoricalTeams = async (options: {
    showdownSet?: string;
    season?: number;
    q?: string;
    sportId?: number;
    limit?: number;
    offset?: number;
    /** 'season' (default) shelves newest-first; 'points' flattens every season into one
     *  points-descending list, for the "See all" grid. */
    sort?: 'season' | 'points';
} = {}): Promise<{ teams: HistoricalTeam[]; seasons: HistoricalSeasonRef[] }> => {
    const params = new URLSearchParams({ sport_id: String(options.sportId ?? 1) });
    if (options.showdownSet) params.set('showdown_set', options.showdownSet);
    if (options.season != null) params.set('season', String(options.season));
    if (options.q) params.set('q', options.q);
    if (options.limit != null) params.set('limit', String(options.limit));
    if (options.offset != null) params.set('offset', String(options.offset));
    if (options.sort) params.set('sort', options.sort);
    const response = await fetch(`${API_BASE}/seasons/historical/teams?${params}`);
    if (!response.ok) {
        throw new Error(`Failed to fetch historical teams: ${response.statusText}`);
    }
    const data = await response.json();
    return { teams: (data.teams ?? []) as HistoricalTeam[], seasons: (data.seasons ?? []) as HistoricalSeasonRef[] };
};

/** An All-Star team available in the asg_roster lookup table. */
export type AsgTeamRef = { season: number; league: string };

export const fetchAsgSeasons = async (): Promise<AsgTeamRef[]> => {
    const response = await fetch(`${API_BASE}/seasons/asg`);
    if (!response.ok) {
        throw new Error(`Failed to fetch All-Star teams: ${response.statusText}`);
    }
    const data = await response.json();
    return (data.asg_teams ?? []) as AsgTeamRef[];
};

export const fetchAsgShowdownTeam = async (seasonId: string | number, league: string, sportId: number, showdownSet?: string): Promise<TeamBuilderTeam> => {
    const params = new URLSearchParams({ sport_id: String(sportId) });
    if (showdownSet) params.set('showdown_set', showdownSet);
    const response = await fetch(`${API_BASE}/seasons/${seasonId}/asg/${league}/showdown_team?${params}`);
    if (!response.ok) {
        throw new Error(`Failed to fetch ${league} All-Star team for ${seasonId}: ${response.statusText}`);
    }
    const data = await response.json();
    return data.team as TeamBuilderTeam;
};

/** One of the fixed set of eras Era Rosters can be browsed for — ALL_TIME (a franchise's full
 *  history) plus each decade. See RosterEraRegistry (backend) for the canonical list. */
export type RosterEra = {
    key: string;
    label: string;
    start_year: number;
    end_year: number;
};

export const ALL_TIME_ERA_KEY = 'ALL_TIME';
/** Sentinel `era` value meaning "every era combined" — the Era Teams "See all" grid, which
 *  ignores whatever single era the shelf was scoped to. */
export const ALL_ERAS_KEY = 'ALL';

export const fetchRosterEras = async (): Promise<RosterEra[]> => {
    const response = await fetch(`${API_BASE}/seasons/eras`);
    if (!response.ok) {
        throw new Error(`Failed to fetch roster eras: ${response.statusText}`);
    }
    const data = await response.json();
    return (data.eras ?? []) as RosterEra[];
};

/** A pre-processed Era Team from internal.dim_era_team — the best individual season any player
 *  had for a current MLB franchise within the given era (all-time, or a single decade), drafted
 *  into a full roster. Selection itself (not just the card lookup) is scoped to a Showdown set. */
export type EraTeam = {
    era: string;
    showdown_set: string;
    sport_id: number;
    team_id: number;
    name: string;
    abbreviation: string;
    bref_team_id?: string | null;
    league_id?: number | null;
    league_name?: string | null;
    division_name?: string | null;
    primary_color?: string | null;
    secondary_color?: string | null;
    roster_count: number;
    total_points: number;
    top_players?: CardDatabaseRecord[];
};

export const fetchEraTeams = async (options: {
    era?: string;
    showdownSet?: string;
    q?: string;
    sportId?: number;
    limit?: number;
    offset?: number;
} = {}): Promise<{ teams: EraTeam[] }> => {
    const params = new URLSearchParams({ sport_id: String(options.sportId ?? 1), era: options.era ?? ALL_TIME_ERA_KEY });
    if (options.showdownSet) params.set('showdown_set', options.showdownSet);
    if (options.q) params.set('q', options.q);
    if (options.limit != null) params.set('limit', String(options.limit));
    if (options.offset != null) params.set('offset', String(options.offset));
    const response = await fetch(`${API_BASE}/seasons/eras/teams?${params}`);
    if (!response.ok) {
        throw new Error(`Failed to fetch era teams: ${response.statusText}`);
    }
    const data = await response.json();
    return { teams: (data.teams ?? []) as EraTeam[] };
};

export const fetchEraShowdownTeam = async (teamId: number, sportId: number, era?: string, teamAbbr?: string, teamName?: string, showdownSet?: string): Promise<TeamBuilderTeam> => {
    const params = new URLSearchParams({ sport_id: String(sportId), era: era ?? ALL_TIME_ERA_KEY });
    if (teamAbbr) params.set('team_abbr', teamAbbr);
    if (teamName) params.set('team_name', teamName);
    if (showdownSet) params.set('showdown_set', showdownSet);
    const response = await fetch(`${API_BASE}/seasons/eras/teams/${teamId}/showdown_team?${params}`);
    if (!response.ok) {
        throw new Error(`Failed to fetch era team ${teamId}: ${response.statusText}`);
    }
    const data = await response.json();
    return data.team as TeamBuilderTeam;
};

const getUserTimeZone = (): string => Intl.DateTimeFormat().resolvedOptions().timeZone || 'America/New_York';

const getDateInTimeZone = (timeZone: string): string => {
    const formatter = new Intl.DateTimeFormat('en-US', {
        timeZone,
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
    });
    const parts = formatter.formatToParts(new Date());
    const year = parts.find((part) => part.type === 'year')?.value;
    const month = parts.find((part) => part.type === 'month')?.value;
    const day = parts.find((part) => part.type === 'day')?.value;

    if (!year || !month || !day) {
        return new Date().toISOString().split('T')[0];
    }

    return `${year}-${month}-${day}`;
};

export const fetchSchedule = async (sportId: number, season: Season, date?: string, leagues?: League[], showdownSet?: string, signal?: AbortSignal): Promise<Schedule> => {
    let url = `${API_BASE}/schedule?season=${season.season_id}&sport_id=${sportId}`;
    const userTimeZone = getUserTimeZone();
    url += `&tz_name=${encodeURIComponent(userTimeZone)}`;
    if (date) {
        url += `&date=${encodeURIComponent(date)}`;
    }
    if (leagues && leagues.length > 0) {
        const leagueIds = leagues.map(league => league.id).join(',');
        url += `&league_ids=${encodeURIComponent(leagueIds)}`;
    }
    if (showdownSet) {
        url += `&showdown_set=${encodeURIComponent(showdownSet)}`;
    }
    url += `&include_probable_pitchers=true`;
    url += `&include_linescore=true`;
    url += `&include_decisions=true`;
    const response = await fetch(url, { signal });
    if (!response.ok) {
        throw new Error(`Failed to fetch games for season ${season.season_id}: ${response.statusText}`);
    }
    const data = await response.json();
    return data.schedule as Schedule;
}

export const fetchTodaysSchedule = async (sportId: number, season: Season, leagues?: League[], showdownSet?: string): Promise<Schedule> => {
    const userTimeZone = getUserTimeZone();
    const today = getDateInTimeZone(userTimeZone);
    return fetchSchedule(sportId, season, today, leagues, showdownSet);
}

export const fetchGameBoxscore = async (gamePk: number): Promise<GameBoxscoreDetail> => {
    const response = await fetch(`${API_BASE}/game/${gamePk}/boxscore`);
    if (!response.ok) {
        throw new Error(`Failed to fetch boxscore for game ${gamePk}: ${response.statusText}`);
    }
    return (await response.json()) as GameBoxscoreDetail;
}

// ***************************
// Models
// ***************************

export interface Sport {
    id: number;
    code?: string;
    name?: string;
    abbreviation?: string;
    link?: string;
    sort_order?: number;
    active_status?: boolean;
}

export type TransactionMoveKind = 'trade' | 'signing' | 'free_agent' | 'waiver_claim';

export interface TransactionPlayer {
    mlb_id: number;
    name?: string | null;
    from_team_id?: number | null;
    to_team_id?: number | null;
    /** Big-league card points only. A minor-league card's points stay on the card itself. */
    points?: number | null;
    card?: ShowdownBotCard | null;
    /** Id of a stored big-league card. `card` is slimmed for the feed, so the detail view fetches the full card by it. Null when `card` was built on the fly (minor-league, or a cameo regressed toward replacement level). */
    card_id?: string | null;
    /** `card` was built from minor-league stats (no big-league card that year). */
    is_minor_league?: boolean;
}

export interface TransactionMove {
    id: string;
    kind: TransactionMoveKind;
    date?: string | null;
    description?: string | null;
    team_ids: number[];
    players: TransactionPlayer[];
    /** A signing back with the club on the player's card. */
    is_re_signing: boolean;
    total_points: number;
}

/** Card points a club gained and lost over the window, by where each player started and ended. */
export interface TransactionTeamChange {
    team_id: number;
    points_in: number;
    points_out: number;
    players_in: number;
    players_out: number;
    net: number;
}

export interface TransactionFeedTeam {
    id: number;
    name?: string | null;
    abbreviation?: string | null;
    primary_color?: string | null;
    secondary_color?: string | null;
}

export interface TransactionFeed {
    season: number;
    card_year: number;
    showdown_set: string;
    window_start: string | null;
    window_end: string | null;
    /** Moves with at least one carded player, newest first (or biggest first with `sort: 'points'`). */
    moves: TransactionMove[];
    /** Major-league moves where nobody has a card. */
    other_moves: TransactionMove[];
    team_changes: TransactionTeamChange[];
    teams: { [teamId: string]: TransactionFeedTeam };
}

export interface Season {
    season_id: string;
    regular_season_start_date: string;
    season_end_date: string;
    /** World Series has a winner (set by the backend during the postseason window). */
    postseason_complete?: boolean;
}

export interface League {
    id: number;
    name: string;
    abbreviation?: string;
    active: boolean;
}

export interface Division {
    id: number;
    name: string;
    abbreviation?: string;
    name_short?: string;
}

export interface Team {
    id: number;

    name: string;
    abbreviation?: string;
    team_code?: string;

    season?: number | string;
    division?: Division;
    league?: League;

    active?: boolean;

    primary_color?: string;
    secondary_color?: string;

    /** Baseball Reference code the club used that season (1998 Tampa Bay is TBD). Only on `/seasons/<id>/teams` */
    bref_team_id?: string | null;
}

export interface Record {
    wins: number;
    losses: number;
    ties?: number;
    percentage?: string;
}

export interface TeamRecords {

    team: Team;
    /** Who manages it, in a league of users. Never set for real clubs. */
    manager?: string;
    season: number;

    league_record: Record;
    games_back?: string;

    // Optional Showdown Card Data
    showdown_points?: number;
}

export interface Standings {

    standingsType: 'regularSeason' | 'wildCard' | 'divisionLeaders' | 'wildCardWithLeaders' | 'firstHalf' | 'secondHalf' | 'springTraining' | 'postseason' | 'byDivision' | 'byConference' | 'byLeague' | 'byOrganization' | 'currentHalf';
    division?: Division;
    league?: League;
    team_records?: TeamRecords[];

    /** Wild-card standings only: number of wild-card spots — render a cutoff divider after this row.
     *  Set by the sim standings builder; never populated by the real MLB API path. */
    wildCardCutLine?: number;
}

export type GameType =
    | 'S' // Spring Training
    | 'R' // Regular Season
    | 'F' // Wild Card
    | 'D' // Division Series
    | 'L' // League Championship Series
    | 'W' // World Series
    | 'C' // Championship
    | 'N' // Nineteenth Century Series
    | 'P' // Playoffs
    | 'A' // All-Star Game
    | 'I' // Intrasquad
    | 'E'; // Exhibition

export interface GameStatus {
    abstract_game_state?: string;
    coded_game_state?: string;
    detailed_state?: string;
    status_code?: string;
    start_time_tbd?: boolean;
    abstract_game_code?: string;
}

export interface GameLeagueRecord {
    wins?: number;
    losses?: number;
    pct?: string;
}

export interface GameTeamLine {
    team?: Team;
    league_record?: GameLeagueRecord;
    score?: number;
    is_winner?: boolean;
    split_squad?: boolean;
    series_number?: number;

    probable_pitcher?: {
        id?: number;
        full_name?: string;
        link?: string;

        card?: ShowdownBotCardCompact;
    }

    batting?: BoxscoreBatter[];
    pitching?: BoxscorePitcher[];
}

export interface GameTeams {
    away?: GameTeamLine;
    home?: GameTeamLine;
}

export interface GameVenue {
    id?: number;
    name?: string;
    link?: string;
}

export interface GameContent {
    link?: string;
}

export interface GameLinescoreStatLine {
    runs?: number;
    hits?: number;
    errors?: number;
    left_on_base?: number;
}

export interface GameLinescoreInning {
    num?: number;
    ordinal_num?: string;
    home?: GameLinescoreStatLine;
    away?: GameLinescoreStatLine;
}

export interface GameLinescoreTeams {
    home?: GameLinescoreStatLine;
    away?: GameLinescoreStatLine;
}

export interface GameLinescorePerson {
    id?: number;
    full_name?: string;
    link?: string;
    card?: ShowdownBotCardCompact;
}

export interface GameLinescoreTeamRef {
    id?: number;
    name?: string;
    abbreviation?: string;
    link?: string;
}

export interface GameLinescoreAlignment {
    pitcher?: GameLinescorePerson;
    catcher?: GameLinescorePerson;
    first?: GameLinescorePerson;
    second?: GameLinescorePerson;
    third?: GameLinescorePerson;
    shortstop?: GameLinescorePerson;
    left?: GameLinescorePerson;
    center?: GameLinescorePerson;
    right?: GameLinescorePerson;
    batter?: GameLinescorePerson;
    on_deck?: GameLinescorePerson;
    in_hole?: GameLinescorePerson;
    batting_order?: number;
    team?: GameLinescoreTeamRef;
}

export interface GameLinescore {
    current_inning?: number;
    current_inning_ordinal?: string;
    inning_state?: string;
    inning_half?: string;
    is_top_inning?: boolean;
    scheduled_innings?: number;

    innings?: GameLinescoreInning[];
    teams?: GameLinescoreTeams;
    defense?: GameLinescoreAlignment;
    offense?: GameLinescoreAlignment;

    balls?: number;
    strikes?: number;
    outs?: number;
}

export interface GameDecisionPitcher {
    id?: number;
    full_name?: string;
    link?: string;
    card?: ShowdownBotCardCompact;
}

export interface GameDecisions {
    winner?: GameDecisionPitcher;
    loser?: GameDecisionPitcher;
    save?: GameDecisionPitcher;
}

export interface GameScheduled {
    game_pk: number;
    game_guid?: string;
    link?: string;
    game_type?: GameType;
    season?: string;
    game_date?: string;
    official_date?: string;

    status?: GameStatus;
    teams?: GameTeams;
    venue?: GameVenue;
    content?: GameContent;
    linescore?: GameLinescore;
    decisions?: GameDecisions;

    is_tie?: boolean;
    game_number?: number;
    public_facing?: boolean;
    double_header?: string;
    gameday_type?: string;
    tiebreaker?: string;
    calendar_event_id?: string;
    season_display?: string;
    day_night?: string;
    description?: string;
    scheduled_innings?: number;
    reverse_home_away_status?: boolean;
    inning_break_length?: number;
    games_in_series?: number;
    series_game_number?: number;
    series_description?: string;
    record_source?: string;
    if_necessary?: string;
    if_necessary_description?: string;
}

export interface Schedule {
    total_items?: number;
    total_events?: number;
    total_games?: number;
    total_games_in_progress?: number;

    date?: string;
    dates?: Schedule[];
    games?: GameScheduled[];
}

export interface Player {

    id: number;
    full_name: string;
    first_name?: string;
    last_name?: string;

    // Optional Showdown Card Data
    points?: number;
    showdown_card_data?: ShowdownBotCardAPIResponse;
}

// ***************************
// Game Boxscore Detail Types
// ***************************

export interface BoxscoreBattingStats {
    summary?: string;
    at_bats: number;
    runs: number;
    hits: number;
    doubles?: number;
    triples?: number;
    rbi: number;
    base_on_balls: number;
    strike_outs: number;
    home_runs: number;
    stolen_bases: number;
    left_on_base: number;
}

export interface BoxscoreBattingSeasonStats {
    avg: string;
    obp: string;
    ops: string;
}

export interface BoxscoreBatter {
    id: number;
    name: string;
    jersey_number: string;
    position: string;
    batting_order: string;
    is_substitute: boolean;
    is_in_lineup: boolean;
    stats: BoxscoreBattingStats;
    season_stats: BoxscoreBattingSeasonStats;
}

export interface BoxscorePitchingStats {
    summary?: string;
    note?: string;
    innings_pitched: string;
    hits: number;
    runs: number;
    earned_runs: number;
    base_on_balls: number;
    strike_outs: number;
    home_runs: number;
    pitches_thrown: number;
    strikes: number;
    batters_faced: number;
}

export interface BoxscorePitchingSeasonStats {
    era: string;
    wins: number;
    losses: number;
}

export interface BoxscorePitcher {
    id: number;
    name: string;
    jersey_number: string;
    stats: BoxscorePitchingStats;
    season_stats: BoxscorePitchingSeasonStats;
}

export interface BoxscoreBattingTotals {
    at_bats: number;
    runs: number;
    hits: number;
    rbi: number;
    base_on_balls: number;
    strike_outs: number;
    home_runs: number;
    stolen_bases: number;
    left_on_base: number;
    avg: string;
    ops: string;
}

export interface BoxscorePitchingTotals {
    innings_pitched: string;
    hits: number;
    runs: number;
    earned_runs: number;
    base_on_balls: number;
    strike_outs: number;
    home_runs: number;
    pitches_thrown: number;
    strikes: number;
    era: string;
}

export interface BoxscoreInfoField {
    label: string;
    value: string;
}

export interface BoxscoreInfoSection {
    title: string;
    fieldList: BoxscoreInfoField[];
}

export interface BoxscoreTeamRecord {
    wins?: number;
    losses?: number;
    pct?: string;
}

export interface BoxscoreTeamInfo {
    id: number;
    name: string;
    abbreviation: string;
    record?: BoxscoreTeamRecord;

    primary_color?: string;
    secondary_color?: string;
}

export interface BoxscoreTeamData {
    team: BoxscoreTeamInfo;
    batting: BoxscoreBatter[];
    pitching: BoxscorePitcher[];
    batting_totals: BoxscoreBattingTotals;
    pitching_totals: BoxscorePitchingTotals;
    info: BoxscoreInfoSection[];
    note: string;
}

export interface BoxscoreLinescoreInning {
    num: number;
    ordinal_num?: string;
    away: { runs?: number };
    home: { runs?: number };
}

export interface BoxscoreLinescoreTeamTotals {
    runs: number;
    hits: number;
    errors: number;
}

export interface BoxscoreLinescoreTeams {
    away: BoxscoreLinescoreTeamTotals;
    home: BoxscoreLinescoreTeamTotals;
}

/** A linescore offense/defense slot. Null when unoccupied — an empty base, no on-deck hitter
 * between innings, or a defense that isn't set yet before first pitch. */
export interface BoxscorePersonRef {
    id: number;
    full_name: string;
}

export interface BoxscoreLinescoreOffense {
    batter?: BoxscorePersonRef | null;
    on_deck?: BoxscorePersonRef | null;
    in_hole?: BoxscorePersonRef | null;
    first?: BoxscorePersonRef | null;
    second?: BoxscorePersonRef | null;
    third?: BoxscorePersonRef | null;
}

export interface BoxscoreLinescoreDefense {
    pitcher?: BoxscorePersonRef | null;
    catcher?: BoxscorePersonRef | null;
    first?: BoxscorePersonRef | null;
    second?: BoxscorePersonRef | null;
    third?: BoxscorePersonRef | null;
    shortstop?: BoxscorePersonRef | null;
    left?: BoxscorePersonRef | null;
    center?: BoxscorePersonRef | null;
    right?: BoxscorePersonRef | null;
}

export interface BoxscoreLinescore {
    current_inning?: number;
    current_inning_ordinal?: string;
    inning_state?: string;
    inning_half?: string;
    is_top_inning?: boolean;
    scheduled_innings?: number;
    outs?: number;
    balls?: number;
    strikes?: number;
    offense?: BoxscoreLinescoreOffense;
    defense?: BoxscoreLinescoreDefense;
    innings: BoxscoreLinescoreInning[];
    teams: BoxscoreLinescoreTeams;
}

export interface BoxscoreDecisionPerson {
    id: number;
    full_name: string;
    link?: string;
}

export interface BoxscoreDecisions {
    winner?: BoxscoreDecisionPerson;
    loser?: BoxscoreDecisionPerson;
    save?: BoxscoreDecisionPerson;
}

// ***************************
// Stat Leaders Types
// ***************************

export interface LeaderPerson {
    id: number;
    full_name?: string;
    first_name?: string;
    last_name?: string;
}

export interface LeaderTeam {
    id?: number;
    name?: string;
    abbreviation?: string;
}

export interface PlayerLeader {
    rank?: number;
    value?: string;
    season?: string;
    person?: LeaderPerson;
    team?: LeaderTeam;
}

export interface LeadersGroup {
    leader_category?: string;
    stat_group?: string;
    season?: string;
    leaders?: PlayerLeader[];
}

// ***************************
// Play Types (allPlays / most_recent_play)
// ***************************

export interface PlayPersonRef {
    id: number;
    fullName?: string;
    link?: string;
}

export interface PlayHandedness {
    code?: string;
    description?: string;
}

export interface PlayResult {
    type?: string;
    event?: string;
    eventType?: string;
    description?: string;
    rbi?: number;
    awayScore?: number;
    homeScore?: number;
    isOut?: boolean;
}

export interface PlayAbout {
    atBatIndex?: number;
    halfInning?: 'top' | 'bottom';
    isTopInning?: boolean;
    inning?: number;
    startTime?: string;
    endTime?: string;
    isComplete?: boolean;
    isScoringPlay?: boolean;
    hasReview?: boolean;
    hasOut?: boolean;
    captivatingIndex?: number;
}

export interface PlayMatchupSplits {
    batter?: string;
    pitcher?: string;
    menOnBase?: string;
}

export interface PlayMatchup {
    batter?: PlayPersonRef;
    batSide?: PlayHandedness;
    pitcher?: PlayPersonRef;
    pitchHand?: PlayHandedness;
    postOnFirst?: PlayPersonRef;
    postOnSecond?: PlayPersonRef;
    postOnThird?: PlayPersonRef;
    splits?: PlayMatchupSplits;
}

export interface PlayCount {
    balls?: number;
    strikes?: number;
    outs?: number;
}

/** One runner movement within a play, in order. A runner can have several in one at-bat (a wild
 *  pitch, then the hit) — `start` of their LAST entry is where they stood when the plate result
 *  began. `start` is null for the batter's own entry. */
export interface PlayRunnerMovement {
    id?: number;
    event?: string;
    playIndex?: number;
    start?: "1B" | "2B" | "3B" | null;
    end?: string | null;
    isOut?: boolean;
}

export interface MostRecentPlay {
    runners?: PlayRunnerMovement[];
    result?: PlayResult;
    about?: PlayAbout;
    matchup?: PlayMatchup;
    count?: PlayCount;
}

export interface GameBoxscoreDetail {
    game_pk: number;
    game_type?: GameType | null;
    status: GameStatus;
    datetime: {
        date_time?: string;
        official_date?: string;
    };
    teams: {
        away: BoxscoreTeamData;
        home: BoxscoreTeamData;
    };
    probable_pitchers?: {
        away?: { id?: number; full_name?: string };
        home?: { id?: number; full_name?: string };
    };
    linescore: BoxscoreLinescore;
    decisions: BoxscoreDecisions;
    most_recent_play?: MostRecentPlay;
    plays?: MostRecentPlay[];
}

export interface SituationCode {
    code: string;
    description: string;
    navigation_menu?: string;
    team?: boolean;
    batting?: boolean;
    fielding?: boolean;
    pitching?: boolean;
    sort_order?: number;
}