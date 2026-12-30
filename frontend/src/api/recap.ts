const API_BASE = import.meta.env.PROD ? "/api" : "http://127.0.0.1:5000/api";

// Written by `showdown_bot database build_yearly_recap` (mlb_showdown_bot/core/database/recap.py)

export type RecapMonth = { month: number; builds: number };
export type RecapSet = { set: string; builds: number };

/** Every build of one player + season + set. `build_id` is the newest one with an image, if any. */
export type RecapCard = {
    name: string;
    season: string;
    set: string;
    team: string | null;
    points: number | null;
    builds: number;
    build_id: number | null;
};

export type RecapPlayer = { name: string; builds: number; cards: number; other_builders: number; build_id: number | null };

export type BuilderTypeKey =
    'superfan' | 'homer' | 'time_traveler' | 'perfectionist' | 'completionist' | 'season_ticket_holder' | 'set_purist' | 'all_rounder';

export type UserRecap = {
    /** `short` when there are too few cards for favorites and a builder type */
    tier: 'full' | 'short';
    first_build_on: string;
    totals: { cards: number; builds: number; players: number; active_days: number; longest_streak: number };
    /** Percent of other builders this user made more cards than */
    percentile: number | null;
    months: RecapMonth[];
    busiest_month: number;
    top_players: RecapPlayer[];
    sets: RecapSet[];
    teams: { team: string; cards: number }[];
    decades: { decade: number; cards: number }[];
    best_card: RecapCard | null;
    average_points: number | null;
    builder_type: { key: BuilderTypeKey; value: number } | null;
    featured_cards: RecapCard[];
};

type GmAverages = { wins: number; losses: number; playoff_pct: number; champion_pct: number };

/** Teams built, and seasons simulated with them */
export type GmRecap = {
    teams: number;
    seasons: number;
    championships: number;
    /** Null when there are no seasons */
    averages: GmAverages | null;
    best_season: { team: string; year: number; wins: number; losses: number; is_champion: boolean } | null;
};

export type CommunityRecap = {
    builds: number;
    /** Last day the numbers cover (YYYY-MM-DD) */
    through: string;
    /** First day builds were tied to accounts, so personal stats start here (YYYY-MM-DD) */
    signed_in_since: string | null;
    /** `sets` splits the month's builds by set */
    months: (RecapMonth & { sets: Record<string, number> })[];
    sets: RecapSet[];
    teams: { team: string; builds: number }[];
    eras: { era: string; builds: number }[];
    /** Most built, by everyone, signed in or not */
    top_players: {
        name: string;
        builds: number;
        /** Set when one (unnamed) user made most of these builds: how many were theirs */
        superfan_builds: number | null;
    }[];
    /** Signed-in users of each builder type; types nobody got are missing */
    builder_types: Partial<Record<BuilderTypeKey, number>>;
    /** Null when nobody built a team. `averages` count each user once, however many seasons they played */
    gm: { gms: number; teams: number; seasons: number; championships: number; averages: GmAverages | null } | null;
};

/** Image URLs by build id */
export type RecapImages = Record<string, { url: string; thumbnail_url: string }>;

/** Site-wide trends, or null when the year's recap hasn't been built. */
export async function fetchCommunityRecap(year: number): Promise<CommunityRecap | null> {
    const response = await fetch(`${API_BASE}/recap/${year}/community`);
    if (response.status === 404) return null;
    if (!response.ok) throw new Error(`Recap fetch failed: ${response.status}`);
    return (await response.json()).community;
}

export type MyRecap = { recap: UserRecap | null; gm: GmRecap | null; images: RecapImages };

/** The signed-in user's year. `recap` is null if they didn't build a card, `gm` if they didn't use teams or sims. */
export async function fetchMyRecap(year: number, token: string): Promise<MyRecap> {
    const response = await fetch(`${API_BASE}/recap/${year}/me`, { headers: { Authorization: `Bearer ${token}` } });
    if (!response.ok) throw new Error(`Recap fetch failed: ${response.status}`);
    return response.json();
}
