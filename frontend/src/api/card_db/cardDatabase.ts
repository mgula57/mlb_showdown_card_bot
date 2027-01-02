/**
 * @fileoverview API client for MLB Showdown card database operations
 * Handles fetching card data
 */

import { clientIdHeaders } from '../../analytics/clientIds';
import { type ShowdownBotCard } from '../showdownBotCard';
import { type ShowdownBotCardCompact } from '../showdownBotCard';
import { type CardSource } from '../../types/cardSource';
import { type CustomCardFormState } from "../../components/customs/CustomCardBuilder";

const API_BASE = import.meta.env.PROD ? "/api" : "http://127.0.0.1:5000/api";

// =============================================================================
// MARK: - TYPES & INTERFACES
// =============================================================================

export type ImageMatchType = 'exact' | 'team match' | 'year match' | 'no match';

/** Auto image classifications, best match first. */
export const IMAGE_MATCH_TYPE_OPTIONS: { value: ImageMatchType; label: string }[] = [
    { value: 'exact', label: 'Exact Match (Year + Team)' },
    { value: 'team match', label: 'Team Match (Different Year)' },
    { value: 'year match', label: 'Year Match (Different Team)' },
    { value: 'no match', label: 'No Match' },
];

/** `card_bot.two_way`: a summary of a two-way card's other side (built in `build_card_bot_view`) */
export type CardDatabaseTwoWaySide = {
    points?: number;
    command?: number;
    outs?: number;
    is_pitcher?: boolean;
    ip?: number;
    speed?: number;
    hand?: string;
    positions_and_defense_string?: string;
    positions_list?: string[];
    icons_list?: string[];
    chart_ranges?: Record<string, string>;
    stat_highlights_list?: string[];
};

/**
 * Represents a card record from the database with both stats and card data
 */
export type CardDatabaseRecord = {

    // Source
    source: CardSource;

    // From Stats Archive
    id: string;  // Composite key: {year}-{bref_id}-{(player_type_override)},
    year: number | string;
    bref_id?: string;
    mlb_id?: string;
    name: string;
    player_type: string;
    player_type_override: string;
    /** Stats archive tag for a known two-way player. Not a two-way card - see `is_two_way_card`. */
    is_two_way: boolean;
    /** Two-way card (both roles on one card). It has a row per side sharing `card_id`: this row's
     *  columns describe `two_way_side`, `points` is the total, and `two_way` summarizes the other side. */
    is_two_way_card?: boolean;
    two_way_side?: 'HITTER' | 'PITCHER' | null;
    two_way?: CardDatabaseTwoWaySide | null;
    /** What this row's own side is worth (a two-way roster slot's cost before discounts). Same as `points` for other rows. */
    side_points?: number | null;
    primary_positions: string[];
    secondary_positions: string[];
    g: number;
    gs?: number | null;
    pa?: number | null;
    real_ip?: number | null;
    lg_id?: string | null;
    team_id: string;
    team_id_list?: string[] | null;
    team_games_played_dict?: Record<string, number> | null;
    team_override?: string | null;

    // Only exists in WOTC records
    card_data?: ShowdownBotCard | null;

    // Set on rows returned with variable speed (2000/2001 hitters from a `variable_speed` search)
    is_variable_speed_00_01?: boolean;

    // Identifiers
    card_id: string;
    card_year: string;
    showdown_set: string;
    showdown_bot_version: string;

    // Set
    expansion?: string | null;
    edition?: string | null;
    set_number?: string | null;

    // Release Builder edition (RELEASE source only)
    card_number?: string | null;
    release_edition_id?: string;
    release_edition_name?: string;
    release_edition_slug?: string;
    release_id?: string;
    release_name?: string;
    /** `card_images` storage path of the card's rendered edition image, if one exists */
    release_image_path?: string | null;
    /** `card_images` storage path of that image's thumbnail (200px wide) */
    release_thumbnail_path?: string | null;
    /** It has since left its release, so it only stays on teams that already had it */
    release_is_retired?: boolean;

    // Points
    points: number;
    points_estimated: number;
    points_diff_estimated_vs_actual: number;
    points_change?: number | null;
    points_change_yoy?: number | null;

    // Team
    nationality: string;
    organization: string;
    league: string;
    team: string;
    color_primary?: string | null;
    color_secondary?: string | null;

    // Metadata
    positions_and_defense: Record<string, number>; // JSON object
    positions_and_defense_string: string;
    positions_list: string[];
    ip?: number | null;
    speed?: number | null;
    hand?: string | null;
    speed_letter?: string | null;
    speed_full?: string | null;
    speed_or_ip?: number | null;
    icons_list: string[];

    // Real stats (player's actual season stats — used as projected targets by the card algorithm)
    real_batting_avg?: number | null;
    real_onbase_perc?: number | null;
    real_slugging_perc?: number | null;
    real_onbase_plus_slugging?: number | null;
    real_onbase_plus_slugging_plus?: number | null;
    real_earned_run_avg?: number | null;
    real_whip?: number | null;
    real_bwar?: number | null;
    real_h?: number | null;
    real_hr?: number | null;
    real_sb?: number | null;
    real_so?: number | null;
    real_bb?: number | null;
    real_w?: number | null;
    real_sv?: number | null;

    // Stats
    awards_list: string[];
    is_hof: boolean;
    is_small_sample_size: boolean;
    stat_highlights_list: string[]; // JSON array
    stat_source?: string | null;

    // Chart
    command: number;
    outs: number;
    is_pitcher: boolean;
    is_chart_outlier: boolean;
    chart_ranges: Record<string, string>; // JSON object
    chart_values: Record<string, number>; // JSON object

    // Card Misc
    is_errata: boolean;
    notes?: string | null;

    // WBC
    wbc_season?: number | null;
    wbc_team?: string | null;

    // Auto Images
    image_match_type: ImageMatchType;
    image_ids?: string[] | null;

    // Updated
    updated_at: string;

    // Status
    status?: 'live' | 'final' | null;

    // Error Message
    error?: string | null;

};

export type TrendingCardRecord = {
    card_data: ShowdownBotCard;
    trending_score: number;
    player_id: string;
    views_last_week: number;
    views_this_week: number;
    wow_change: number;
    wow_percent: number;
};

export type PopularCardRecord = {
    card_data: ShowdownBotCard;
    num_creations: number;
    showdown_set: string;
};

export interface SpotlightCardRecord {
    card_data: ShowdownBotCard;
    spotlight_reason: string;
}

export type CardOfTheDayRecord = {
    card_data: ShowdownBotCard;
    date: string;
};

/**
 * Team hierarchy data structure for organizational filtering.
 * Comes from materialized view in database, helps show only relevant values depending on prior selections.
 */
export interface TeamHierarchyRecord {
    organization: string;
    league: string;
    team: string;
    min_year: number;
    max_year: number;
    cards: number;
}

// =============================================================================
// MARK: - CARD DATA API
// =============================================================================

/**
 * Fetches card database records based on filter criteria
 * 
 * @param source - Source of the card data (CardSource enum)
 * @param payload - Filter parameters (year, team, player name, etc.)
 * @param token - Supabase access token. Required for `CardSource.CUSTOM`, whose results are
 *   scoped to the requesting user; ignored (but harmless to pass) for other sources.
 * @param signal - Optional AbortSignal so callers can cancel a stale in-flight request
 *   (e.g. when filters/search change before the previous load finishes).
 * @returns Promise resolving to array of card records
 * @throws Error if API request fails
 *
 * @example
 * ```typescript
 * const cards = await fetchCardData(CardSource.BOT, {
 *   name: 'Aaron Judge',
 *   year: 2023,
 *   team: 'NYY',
 *   showdown_set: '2005'
 * });
 * ```
 */
export async function fetchCardData(source: CardSource, payload: Record<string, unknown>, token?: string | null, signal?: AbortSignal) : Promise<CardDatabaseRecord[]> {

    const res = await fetch(`${API_BASE}/cards/search`, {
        method: "POST",
        headers: {
            'Content-Type': 'application/json',
            ...(token ? { 'Authorization': `Bearer ${token}` } : {}),
            ...clientIdHeaders(),
        },
        body: JSON.stringify({ source, ...payload }),
        signal,
    });

    // Handle errors
    if (!res.ok) throw new Error(`Build failed: ${res.status}`);

    // Convert to CardDatabaseRecords
    return res.json();
}

/**
 * Fetches compact card data for a batch of MLB player IDs.
 * Returns a map of mlb_id → ShowdownBotCardCompact.
 */
export async function fetchCompactCardsByMlbIds(
    mlbIds: number[],
    season: number,
    showdownSet: string,
    isWbc: boolean,
): Promise<Record<number, ShowdownBotCardCompact>> {
    if (mlbIds.length === 0) return {};

    const res = await fetch(`${API_BASE}/cards/compact`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
            mlb_ids: mlbIds,
            season,
            showdown_set: showdownSet,
            is_wbc: isWbc,
        }),
    });

    if (!res.ok) return {};

    // Backend returns { "mlb_id_string": card_data }
    const raw: Record<string, ShowdownBotCardCompact> = await res.json();

    // Convert string keys back to numbers
    const result: Record<number, ShowdownBotCardCompact> = {};
    for (const [key, value] of Object.entries(raw)) {
        result[Number(key)] = value;
    }
    return result;
}

export async function fetchTotalCardCount(): Promise<number> {
    const res = await fetch(`${API_BASE}/cards/total_count`, {
        method: "GET",
        headers: {
            'Content-Type': 'application/json',
        }
    });

    // Handle errors
    if (!res.ok) throw new Error(`Fetch failed: ${res.status}`);
    
    const data = await res.json();
    return data?.total_count ?? 0;
}

export async function fetchTrendingPlayers(showdownSet: string): Promise<TrendingCardRecord[]> {
    const res = await fetch(`${API_BASE}/cards/trending`, {
        method: "POST",
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({ set: showdownSet }),
    });

    // Handle errors
    if (!res.ok) throw new Error(`Fetch failed: ${res.status}`);
    
    const data = await res.json();
    console.log("Trending players data:", data);
    return data?.trending_cards ?? [];
}

export async function fetchPopularCards(showdownSet: string): Promise<PopularCardRecord[]> {
    const res = await fetch(`${API_BASE}/cards/popular`, {
        method: "POST",
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({ set: showdownSet }),
    });
    
    // Handle errors
    if (!res.ok) throw new Error(`Fetch failed: ${res.status}`);
    const data = await res.json();
    return data?.popular_cards ?? [];
}

export async function fetchSpotlightCards(showdownSet: string, limit?: number): Promise<SpotlightCardRecord[]> {
    const res = await fetch(`${API_BASE}/cards/spotlight`, {
        method: "POST",
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({ set: showdownSet, limit }),
    });
    
    // Handle errors
    if (!res.ok) throw new Error(`Fetch failed: ${res.status}`);
    const data = await res.json();
    return data?.spotlight_cards ?? [];
}

export async function fetchCardOfTheDay(showdownSet: string): Promise<CardOfTheDayRecord | null> {
    const res = await fetch(`${API_BASE}/cards/card_of_the_day`, {
        method: "POST",
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({ set: showdownSet }),
    });
    
    // Handle errors
    if (!res.ok) throw new Error(`Fetch failed: ${res.status}`);
    const data = await res.json();
    return data?.card_of_the_day ?? null;
}

// =============================================================================
// MARK: - TEAM HIERARCHY API WITH CACHING
// =============================================================================

// Cache configuration
const HIERARCHY_CACHE_KEY = 'teamHierarchy:v3';
const HIERARCHY_CACHE_DURATION = 24 * 60 * 60 * 1000; // 24 hours

/**
 * Cached hierarchy data structure
 * @private
 */
interface CachedHierarchyData {
    data: TeamHierarchyRecord[];
    timestamp: number;
}

/**
 * Loads team hierarchy from localStorage cache if valid
 * @private
 * @returns Cached data or null if not found/expired
 */
const loadCachedHierarchyData = (): TeamHierarchyRecord[] | null => {
    if (typeof window === 'undefined') return null;
    
    try {
        const cached = localStorage.getItem(HIERARCHY_CACHE_KEY);
        if (!cached) return null;
        
        const { data, timestamp }: CachedHierarchyData = JSON.parse(cached);
        if (Date.now() - timestamp > HIERARCHY_CACHE_DURATION) {
            localStorage.removeItem(HIERARCHY_CACHE_KEY);
            return null;
        }
        
        return data;
    } catch {
        localStorage.removeItem(HIERARCHY_CACHE_KEY);
        return null;
    }
};

/**
 * Saves team hierarchy data to localStorage cache
 * @private
 * @param data - Hierarchy data to cache
 */
const saveCachedHierarchyData = (data: TeamHierarchyRecord[]): void => {
    if (typeof window === 'undefined') return;
    
    try {
        const cachedData: CachedHierarchyData = {
            data,
            timestamp: Date.now()
        };
        localStorage.setItem(HIERARCHY_CACHE_KEY, JSON.stringify(cachedData));
    } catch {
        // Ignore storage errors
    }
};

/**
 * Fetches team hierarchy data with automatic caching
 * 
 * Uses localStorage to cache results for 24 hours to reduce API calls.
 * Falls back to empty array on error to prevent UI breakage.
 * 
 * @returns Promise resolving to array of team hierarchy records
 * 
 * @example
 * ```typescript
 * const teams = await fetchTeamHierarchy();
 * const organizations = [...new Set(teams.map(t => t.organization))];
 * ```
 */
export const fetchTeamHierarchy = async (): Promise<TeamHierarchyRecord[]> => {
    // Try cache first
    const cachedData = loadCachedHierarchyData();
    if (cachedData) {
        console.log('Loaded team hierarchy from cache');
        return cachedData;
    }

    // Fetch from API if not cached
    try {
        const response = await fetch(`${API_BASE}/teams/data`);
        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }
        
        const data: TeamHierarchyRecord[] = await response.json();
        
        // Cache the data
        saveCachedHierarchyData(data);
        
        return data;
    } catch (error) {
        console.error('Error fetching team hierarchy:', error);
        return [];
    }
};

// =============================================================================
// MARK: - CUSTOM CARD LOGS
// =============================================================================

/**
 * Fetches historical logs of custom card creations for a user:
 * 
 * - Shows past custom cards created by the user
 * - Useful for allowing users to view past creations
 * - Returns array of card records with creation metadata
 * 
 * @param userId - Unique identifier for the user
 * @returns Promise resolving to array of card records with creation logs
 * @throws Error if API request fails
 * 
 * @example
 * ```typescript
 * const logs = await fetchCustomCardLogs('user-123');
 * logs.forEach(log => {
 *   console.log(`Created card ${log.card_id} on ${log.created_at}`);
 *  }`);
 * });
 * ```
 */

export type CustomCardLogRecord = CardDatabaseRecord & {
    id: string; // Unique identifier for the log entry
    name: string; // Name of the player
    year: string; // Year of the card
    set: string; // Showdown set
    user_id?: string; // ID of the user who created the card
    created_on: string; // Timestamp of when the custom card was created
    error_for_user?: string | null; // Error message if card creation failed
    user_inputs?: CustomCardFormState | null; // Original user inputs for the card creation, if available
    storage_path?: string | null; // Supabase storage URL for the card image
    img_url?: string | null; // Image URL (if available)
    img_name?: string | null; // Local image file name
    thumbnail_storage_path?: string | null; // Supabase storage path for thumbnail (200px wide)
};

export async function fetchCustomCardLogs(userId?: string, limit?: number): Promise<CustomCardLogRecord[]> {
    const res = await fetch(`${API_BASE}/cards/customs/history`, {
        method: "POST",
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({ user_id: userId, limit: limit ?? 20 }),
    });
    if (!res.ok) {
        throw new Error(`HTTP error! status: ${res.status}`);
    }
    const response = await res.json();
    const data: CustomCardLogRecord[] = response.custom_card_history || [];
    console.log('Fetched custom card logs:', data);
    return data;
}

// =============================================================================
// MARK: - CARD COMPS
// =============================================================================

export type WotcCompCard = {
    id: string;
    name: string;
    year: string;
    team: string;
    showdown_set: string;
    command: number;
    outs: number;
    ip: number | null;
    speed: number | null;
    speed_letter: string | null;
    hand: string | null;
    points: number;
    is_pitcher: boolean;
    positions_and_defense: Record<string, number>;
    positions_and_defense_string: string | null;
    positions_list: string[];
    player_type: string;
    points_estimated: number | null;
    points_diff_estimated_vs_actual: number | null;
    is_errata: boolean | null;
    notes: string | null;
    icons_list: string[] | null;
    awards_list: string[] | null;
    color_primary: string | null;
    color_secondary: string | null;
    edition: string | null;
    expansion: string | null;
    set_number: string | null;
    stat_highlights_list: string[] | null;
    chart_ranges: Record<string, string> | null;
    chart_values: Record<string, number>;
    similarity_score: number;
};

export async function fetchCardComps(payload: {
    showdown_set: string;
    player_type: string;
    positions_list: string[];
    command: number;
    outs: number;
    ip: number | null;
    speed: number | null;
    positions_and_defense: Record<string, number>;
    chart_values: Record<string, number>;
    exclude_id?: string;
    limit?: number;
}): Promise<WotcCompCard[]> {
    const res = await fetch(`${API_BASE}/cards/comps`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
    });
    if (!res.ok) return [];
    return (await res.json())?.comps ?? [];
}