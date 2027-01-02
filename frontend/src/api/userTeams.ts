import type { CardSource } from '../types/cardSource';
import type { CardDatabaseRecord } from './card_db/cardDatabase';
import { activeSources, allowedSetsForSource, hasSetRestriction } from '../domain/teamSets';
import { containsProfanity } from '../domain/profanity';
import type { TwoWayDiscountMode } from '../domain/twoWay';

const API_BASE = import.meta.env.PROD ? "/api" : "http://127.0.0.1:5000/api";

// =============================================================================
// MARK: - TYPES
// =============================================================================

export type PickSource = 'MANUAL' | 'AUTOFILL' | 'IMPORTED' | 'GUIDED' | 'DRAFT';

export type TeamRosterSlot = {
    card_id: string;
    card_source: CardSource;
    roster_position: string;
    draft_order: number | null;
    pick_source: PickSource;
};

/** The fields that place a roster slot - all a read-only view (e.g. a sim's roster snapshot) needs. */
export type RosterSlotRef = Pick<TeamRosterSlot, 'card_id' | 'card_source' | 'roster_position'>;

export type LineupSlot = {
    card_id: string;
    card_source: CardSource;
    /** Server-derived from roster_position — read-only, never sent to the backend. */
    field_position: string;
    batting_order: number; // 1–9
};

export type Lineup = {
    name: string;
    /** 0 = computed Default (read-only). >0 = user-created, persisted. */
    index: number;
    slots: LineupSlot[];
};

export type PitcherAssignment = {
    card_id: string;
    card_source: CardSource;
    role: string;
};

export type TeamSource = 'user' | 'official' | 'asg' | 'mlb' | 'league';

/** How a team was first created — stored on the row so it can be filtered later.
 *  `challenge` is the "New Team" button on a ChallengeCard. */
export type TeamCreationSource =
    | 'new_team'
    | 'challenge'
    | 'fork'
    /** A commissioner's copy of someone's public team, for a CPU team in their league. Left out of My Teams. */
    | 'league_cpu'
    /** A league season's own copy of the team someone entered. */
    | 'league_entry'
    /** A new manager's own copy of the league team they took over. Left out of My Teams. */
    | 'league_handover';

export type Team = {
    team_id: string;
    user_id: string | null;
    name: string;
    abbreviation: string;
    primary_color: string;
    secondary_color: string;
    is_public: boolean;
    /** Owner-toggled "hide this team" — archived teams drop out of My Teams and every public
     *  listing (still reachable by direct link); unarchiving restores prior visibility. */
    is_archived: boolean;
    source: TeamSource;
    logo_url: string | null;
    pts_limit: number | null;
    roster_size: number;
    min_bench: number;
    min_bullpen: number;
    num_starters: number;
    bench_pts_multiplier: number;
    /** Two-way cards' discount: 'MULTIPLIER' scales each two-way card's total by the value (1 = the
     *  plain hitting + pitching sum), 'FLAT' takes the value off each one. See `twoWayDiscountPoints`. */
    two_way_discount_mode?: TwoWayDiscountMode;
    two_way_discount_value?: number;
    /** True once the owner has ordered the bullpen by hand: roster order is then its ranking. */
    bullpen_order_custom?: boolean;
    allowed_sets: string[] | null;
    /** Per-source set restrictions — the source of truth; `allowed_sets` mirrors its union. */
    allowed_sets_by_source?: Record<string, string[]> | null;
    allowed_card_sources: string[] | null;
    /** Which challenge_template this team was built for, if any — set by the challenge
     *  "New Team" route, null for teams built outside that flow. */
    origin_template_id: string | null;
    /** How this team was first created — null for teams built before the field existed. */
    creation_source: TeamCreationSource | null;
    /** The team this was forked from, if any. Set once at creation, never changed afterward. */
    forked_from_id: string | null;
    /** Denormalized counters. Only meaningful — and only ever shown — for teams reachable from
     *  Browse (is_public || source === 'official'). */
    view_count: number;
    like_count: number;
    fork_count: number;
    /** Whether the current viewer has liked this team. Always false when signed out. */
    liked_by_me: boolean;
    /** Live comments and replies. Single-team fetches only (`GET /user/teams/:id`). */
    comment_count?: number;
    /** Curation fields — set only on admin-published (`source: 'official'`) teams. */
    collection_slug?: string | null;
    subtitle?: string | null;
    credit?: string | null;
    collection_sort_index?: number | null;
    strategy_deck?: Record<string, number> | null;
    /** Admin-applied tags, uppercase (e.g. "30 FOR 30"). Read-only here. */
    tags?: string[];
    /** The visible Community section for each tag that has one. Single-team fetches only. */
    tag_sections?: { tag: string; slug: string; title: string }[];
    player_filters: Record<string, unknown> | null;
    roster: TeamRosterSlot[];
    lineups: Lineup[];
    rotation: PitcherAssignment[];
    created_at: string | null;
    updated_at: string | null;
    total_points: number;
    /** `total_points` without the team's two-way discount: what challenges check their points limit
     *  against. Missing on synthetic (historical / All-Star / era) teams, which never discount. */
    full_price_points?: number;
};

/**
 * Lightweight team shape returned by the list endpoints (user + public teams).
 * Excludes the full roster/lineups/rotation — carries only what the team list and
 * Recent carousel render: counts, total points, a precomputed drafting flag, and the
 * top-3 player cards (already hydrated server-side, so the carousel needs no extra fetches).
 */
export type TeamSummary = {
    team_id: string;
    user_id: string | null;
    name: string;
    abbreviation: string;
    primary_color: string;
    secondary_color: string;
    is_public: boolean;
    is_archived: boolean;
    source: TeamSource;
    logo_url: string | null;
    pts_limit: number | null;
    roster_size: number;
    min_bench: number;
    min_bullpen: number;
    num_starters: number;
    bench_pts_multiplier: number;
    allowed_sets: string[] | null;
    allowed_sets_by_source?: Record<string, string[]> | null;
    allowed_card_sources: string[] | null;
    origin_template_id: string | null;
    creation_source: TeamCreationSource | null;
    forked_from_id: string | null;
    view_count: number;
    like_count: number;
    fork_count: number;
    liked_by_me: boolean;
    collection_slug?: string | null;
    tags?: string[];
    subtitle?: string | null;
    credit?: string | null;
    collection_sort_index?: number | null;
    created_at: string | null;
    updated_at: string | null;
    total_points: number;
    /** `total_points` without the team's two-way discount: what challenges check their points limit against */
    full_price_points?: number;
    roster_count: number;
    is_drafting: boolean;
    top_players: CardDatabaseRecord[];
    /** Username of the team's owner, from the Supabase `profiles` table. Null for teams with
     *  no owner (synthetic/historical) or an owner who never set a username. */
    creator_username: string | null;
};

/** A browseable grouping of admin-published teams (internal.team_collection). */
export type TeamCollection = {
    slug: string;
    title: string;
    description: string | null;
    cover_emoji: string | null;
    sort_index: number;
    is_visible: boolean;
    /** Set on a Community section: it lists users' public teams carrying this tag, rather than published ones. */
    tag: string | null;
    team_count: number;
    /** Present on the public /teams/collections payload, absent on the admin list. */
    teams?: TeamSummary[];
};

const FIELD_POSITIONS = ['C', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF', 'DH'] as const;

/**
 * Rotation role slots, SP1..SP10. The builder supports up to `MAX_STARTERS` starters
 * (`num_starters`); a team's active rotation is `ROTATION_ROLES.slice(0, num_starters)`.
 * Keep in sync with ROTATION_ROLES / MAX_STARTERS in
 * mlb_showdown_bot/core/card/team_builder/team.py.
 */
export const MAX_STARTERS = 10;
export const ROTATION_ROLES: string[] = Array.from({ length: MAX_STARTERS }, (_, i) => `SP${i + 1}`);
export const BULLPEN_ROLES: string[] = ['RP', 'CL'];

export const DEFAULT_LINEUP_NAME = 'Default';

/** The lineup a sim plays: the first user-created lineup with all 9 spots filled, else the
 *  computed Default. Mirrors `Team.sim_lineup` in mlb_showdown_bot/core/card/team_builder/team.py. */
export function simLineup(lineups: Lineup[]): Lineup | null {
    return lineups.find(ln => ln.name !== DEFAULT_LINEUP_NAME && ln.slots.length === 9)
        ?? lineups.find(ln => ln.name === DEFAULT_LINEUP_NAME)
        ?? null;
}

export function isTeamDrafting(team: Team): boolean {
    // Synthesized (mlb) and admin-curated (official) rosters are always shown as finished.
    if (team.source === 'mlb' || team.source === 'official') return false;

    const slots = team.lineups[0]?.slots ?? [];
    const filledLineup = FIELD_POSITIONS.filter(pos => slots.some(s => s.field_position === pos)).length;
    if (filledLineup < 9) return true;

    const starterRoles = ROTATION_ROLES.slice(0, team.num_starters);
    const filledStarters = team.rotation.filter(r => starterRoles.includes(r.role)).length;
    if (filledStarters < team.num_starters) return true;

    const filledBench = team.roster.filter(s => s.roster_position === 'BE').length;
    if (filledBench < team.min_bench) return true;

    const filledBullpen = team.rotation.filter(r => !ROTATION_ROLES.includes(r.role)).length;
    if (filledBullpen < team.min_bullpen) return true;

    // Past the hard minimums, roster_size slack can land in bench or bullpen (drafter's call),
    // so the team isn't done until every roster slot is filled — not until each bucket hits
    // its `effectiveBenchBullpenMinimums` split.
    if (team.roster.length < team.roster_size) return true;

    return false;
}

/**
 * Whether a team's settings are internally consistent enough to move on from the setup step
 * into drafting: it has an identity, the required roster buckets fit inside the roster size,
 * the points budget can cover a minimal roster, and every drafted-from source has ≥1 set (release cards go by edition instead).
 */
export function isTeamSetupValid(team: Partial<Team>): boolean {
    const name = (team.name ?? '').trim();
    const abbreviation = (team.abbreviation ?? '').trim();
    const rosterSize = team.roster_size ?? 20;
    const numStarters = team.num_starters ?? 4;
    const minBullpen = team.min_bullpen ?? 5;
    const minBench = team.min_bench ?? 2;

    const rosterUsed = 9 + numStarters + minBullpen + minBench;
    const rosterValid = rosterUsed <= rosterSize;
    const ptsValid = team.pts_limit == null || team.pts_limit >= rosterSize * 10;
    const setsValid = activeSources(team).filter(hasSetRestriction).every(source => allowedSetsForSource(team, source).length > 0);
    const languageValid = !containsProfanity(name) && !containsProfanity(abbreviation);

    return name.length > 0 && abbreviation.length > 0 && rosterValid && ptsValid && setsValid && languageValid;
}

// Denormalized stat counters are server-only — never accepted on create or update.
type TeamStatFields = 'view_count' | 'like_count' | 'fork_count' | 'liked_by_me' | 'comment_count';

export type TeamCreatePayload = Partial<Omit<Team, 'team_id' | 'user_id' | 'created_at' | 'updated_at' | TeamStatFields>> & {
    name: string;
    abbreviation: string;
};

// `forked_from_id` is set once at creation (via TeamCreatePayload) and never changed afterward.
export type TeamUpdatePayload = Partial<Omit<Team, 'team_id' | 'user_id' | 'created_at' | 'updated_at' | TeamStatFields | 'forked_from_id'>>;

// =============================================================================
// MARK: - API CALLS
// =============================================================================

export async function fetchUserTeams(token: string): Promise<TeamSummary[]> {
    const res = await fetch(`${API_BASE}/user/teams`, {
        headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) throw new Error(`Failed to fetch teams: ${res.status}`);
    return res.json();
}

export async function fetchPublicTeams(
    source?: TeamSource | TeamSource[],
    limit = 50,
    offset = 0,
    q?: string,
    collection?: string,
): Promise<TeamSummary[]> {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (source) params.set('source', Array.isArray(source) ? source.join(',') : source);
    if (q) params.set('q', q);
    if (collection) params.set('collection', collection);
    const res = await fetch(`${API_BASE}/teams/public?${params}`);
    if (!res.ok) throw new Error(`Failed to fetch public teams: ${res.status}`);
    return res.json();
}

let collectionsRequest: Promise<TeamCollection[]> | null = null;

/** Public: visible collections, each with its teams. Simultaneous callers (the Featured and
 *  Community bands) share one request. */
export function fetchTeamCollections(): Promise<TeamCollection[]> {
    collectionsRequest ??= (async () => {
        const res = await fetch(`${API_BASE}/teams/collections`);
        if (!res.ok) throw new Error(`Failed to fetch collections: ${res.status}`);
        return res.json();
    })().finally(() => { collectionsRequest = null; });
    return collectionsRequest;
}

// ---------------------------------------------------------------------------
// Admin — curated team publishing (gated server-side by the admin allowlist)
// ---------------------------------------------------------------------------

function adminHeaders(token: string) {
    return { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` };
}

export async function fetchAdminCollections(token: string): Promise<TeamCollection[]> {
    const res = await fetch(`${API_BASE}/admin/collections`, { headers: { Authorization: `Bearer ${token}` } });
    if (!res.ok) throw new Error(`Failed to fetch collections: ${res.status}`);
    return res.json();
}

export async function upsertAdminCollection(
    token: string,
    collection: Pick<TeamCollection, 'slug' | 'title'> & Partial<Pick<TeamCollection, 'description' | 'cover_emoji' | 'sort_index' | 'is_visible'>> & {
        /** Fail if the slug is taken, instead of updating that collection */
        create_only?: boolean;
    },
): Promise<TeamCollection> {
    const res = await fetch(`${API_BASE}/admin/collections`, {
        method: 'POST', headers: adminHeaders(token), body: JSON.stringify(collection),
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `Failed: ${res.status}`);
    return res.json();
}

export async function deleteAdminCollection(token: string, slug: string): Promise<void> {
    const res = await fetch(`${API_BASE}/admin/collections/${slug}`, {
        method: 'DELETE', headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `Failed: ${res.status}`);
}

export type PublishTeamPayload = {
    source_team_id: string;
    collection_slug: string | null;
    subtitle?: string | null;
    credit?: string | null;
    collection_sort_index?: number | null;
    strategy_deck?: Record<string, number> | null;
};

export async function publishTeam(token: string, payload: PublishTeamPayload): Promise<Team> {
    const res = await fetch(`${API_BASE}/admin/teams/publish`, {
        method: 'POST', headers: adminHeaders(token), body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `Failed to publish: ${res.status}`);
    return res.json();
}

export async function adminUpdateTeam(
    token: string,
    teamId: string,
    updates: Partial<Pick<Team, 'collection_slug' | 'subtitle' | 'credit' | 'collection_sort_index' | 'strategy_deck' | 'name' | 'primary_color' | 'secondary_color'>>,
): Promise<Team> {
    const res = await fetch(`${API_BASE}/admin/teams/${teamId}`, {
        method: 'PUT', headers: adminHeaders(token), body: JSON.stringify(updates),
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `Failed: ${res.status}`);
    return res.json();
}

export async function adminDeleteTeam(token: string, teamId: string): Promise<void> {
    const res = await fetch(`${API_BASE}/admin/teams/${teamId}`, {
        method: 'DELETE', headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `Failed: ${res.status}`);
}

export async function fetchTeam(teamId: string, token?: string): Promise<Team> {
    const headers: Record<string, string> = {};
    if (token) headers['Authorization'] = `Bearer ${token}`;
    const res = await fetch(`${API_BASE}/user/teams/${teamId}`, { headers });
    if (!res.ok) throw new Error(`Failed to fetch team: ${res.status}`);
    return res.json();
}

export async function createTeam(payload: TeamCreatePayload, token: string): Promise<Team> {
    const res = await fetch(`${API_BASE}/user/teams`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(payload),
    });
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `Failed to create team: ${res.status}`);
    }
    return res.json();
}

/**
 * Build the create-payload for a fork of `source`: copies the roster, settings, and any
 * user-created lineups. Roster slots are marked IMPORTED and the copy is always private.
 */
export function buildForkPayload(source: Team): TeamCreatePayload {
    return {
        name: `${source.name} (Copy)`,
        abbreviation: source.abbreviation,
        primary_color: source.primary_color,
        secondary_color: source.secondary_color,
        is_public: false,
        creation_source: 'fork',
        // `mlb`/`asg` teams are synthesized on-the-fly and never persisted (see TeamSource), so
        // their team_id isn't a real user_teams row — only user/official/league sources have one to link. The copy may keep the release cards that team has.
        forked_from_id: source.source === 'user' || source.source === 'official' || source.source === 'league' ? source.team_id : null,
        pts_limit: source.pts_limit,
        roster_size: source.roster_size,
        min_bench: source.min_bench,
        min_bullpen: source.min_bullpen,
        num_starters: source.num_starters,
        bench_pts_multiplier: source.bench_pts_multiplier,
        two_way_discount_mode: source.two_way_discount_mode,
        two_way_discount_value: source.two_way_discount_value,
        bullpen_order_custom: source.bullpen_order_custom,
        allowed_sets: source.allowed_sets,
        allowed_sets_by_source: source.allowed_sets_by_source,
        allowed_card_sources: source.allowed_card_sources,
        player_filters: source.player_filters,
        // roster_position encodes rotation roles (SP1..CL) and bench (BE), so the rotation is
        // rederived server-side — only the roster slots need to be copied.
        roster: source.roster.map(slot => ({ ...slot, pick_source: 'IMPORTED', draft_order: null })),
        // Only user-created lineups (index > 0) are persisted; the Default (index 0) is computed.
        lineups: source.lineups.filter(l => l.index > 0),
    };
}

/**
 * Fork an already-loaded team into a new team owned by the current user. Works for any
 * read-only team the builder can open — a public community team as well as a synthetic
 * historical MLB / All-Star roster, which have no `/user/teams` record to re-fetch.
 */
export async function forkTeam(source: Team, token: string): Promise<Team> {
    return createTeam(buildForkPayload(source), token);
}

export async function updateTeam(teamId: string, payload: TeamUpdatePayload, token: string): Promise<Team> {
    const res = await fetch(`${API_BASE}/user/teams/${teamId}`, {
        method: 'PUT',
        headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(payload),
    });
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `Failed to update team: ${res.status}`);
    }
    return res.json();
}

/**
 * Archive (hide) or unarchive a team. Archiving drops it from the owner's My Teams list and
 * from every public listing; unarchiving restores its prior visibility. Thin wrapper over
 * updateTeam so callers read as an intent rather than a field poke.
 */
export async function setTeamArchived(teamId: string, archived: boolean, token: string): Promise<Team> {
    return updateTeam(teamId, { is_archived: archived }, token);
}

/** Toggle the current user's like on a team. Requires sign-in. */
export async function toggleTeamLike(teamId: string, token: string): Promise<{ liked: boolean; like_count: number }> {
    const res = await fetch(`${API_BASE}/user/teams/${teamId}/like`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `Failed to toggle like: ${res.status}`);
    }
    return res.json();
}

/**
 * Records a view of `teamId`. Fire-and-forget — callers should never await this for its
 * result (`.catch(() => {})` it) since a failure here must never block rendering the team.
 */
export async function recordTeamView(teamId: string, token?: string): Promise<void> {
    const headers: Record<string, string> = {};
    if (token) headers['Authorization'] = `Bearer ${token}`;
    await fetch(`${API_BASE}/user/teams/${teamId}/view`, { method: 'POST', headers });
}

/** Accepted logo formats — the backend's `ProfileImage` reads the same ones and shrinks them. */
export const TEAM_LOGO_ACCEPT = 'image/png,image/jpeg';
const TEAM_LOGO_MIME = new Set(['image/png', 'image/jpeg']);

/** Returns an error message if the file isn't an accepted logo format, else null. */
export function validateTeamLogoFile(file: File): string | null {
    return TEAM_LOGO_MIME.has(file.type) ? null : 'Logo must be a JPG or PNG image';
}

export async function uploadTeamLogo(teamId: string, file: File, token: string): Promise<Team> {
    const formData = new FormData();
    formData.append('logo', file);
    const res = await fetch(`${API_BASE}/user/teams/${teamId}/logo`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        body: formData,
    });
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `Failed to upload logo: ${res.status}`);
    }
    return res.json();
}

export async function deleteTeamLogo(teamId: string, token: string): Promise<Team> {
    const res = await fetch(`${API_BASE}/user/teams/${teamId}/logo`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `Failed to delete logo: ${res.status}`);
    }
    return res.json();
}

export async function deleteTeam(teamId: string, token: string): Promise<void> {
    const res = await fetch(`${API_BASE}/user/teams/${teamId}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `Failed to delete team: ${res.status}`);
    }
}

// ---------------------------------------------------------------------------
// Autofill
// ---------------------------------------------------------------------------

export type PtsDistribution = {
    offense: number;   // fractions summing to 1.0
    rotation: number;
    bullpen: number;
    bench: number;
};

export type AutofillStrategy = {
    pts_distribution: PtsDistribution;
    pitching_strategy: string | null;
    hitting_strategy: string | null;
    defense_strategy: string | null;
    catcher_defense_strategy: string | null;
    /** Only sent when the team has no pts_limit — the one-off target the user picked in the modal. */
    pts_target?: number;
    /** When true, the server wipes the current roster before filling so autofill drafts a clean
     *  team against the full budget instead of topping up around existing picks. */
    replace_existing?: boolean;
    /** One-off bounds on the lineup's summed IF (1B/2B/3B/SS) / OF (LF/CF/RF) defense. A
     *  challenge's own minimums still apply on top; the server keeps whichever is stricter. */
    team_defense?: TeamDefenseBounds;
};

export type TeamDefenseBounds = Partial<Record<
    'min_team_defense_if' | 'max_team_defense_if' | 'min_team_defense_of' | 'max_team_defense_of',
    number
>>;

export type AutofillResult = {
    roster: TeamRosterSlot[];
    lineups: Lineup[];
    rotation: PitcherAssignment[];
};

export const DEFAULT_PTS_DISTRIBUTION: PtsDistribution = {
    offense: 0.52,
    rotation: 0.28,
    bullpen: 0.19,
    bench: 0.01,
};

export const AUTOFILL_PRESETS: { label: string; distribution: PtsDistribution }[] = [
    { label: 'Balanced',        distribution: { offense: 0.52, rotation: 0.28, bullpen: 0.19, bench: 0.01 } },
    { label: 'Ace-Heavy',       distribution: { offense: 0.42, rotation: 0.38, bullpen: 0.18, bench: 0.02 } },
    { label: 'Power Lineup',    distribution: { offense: 0.57, rotation: 0.25, bullpen: 0.17, bench: 0.01 } },
    { label: 'Lights-Out Pen',  distribution: { offense: 0.47, rotation: 0.25, bullpen: 0.27, bench: 0.01 } },
];

export const PITCHING_STRATEGY_OPTIONS: { value: string | null; label: string }[] = [
    { value: null, label: 'Balanced' },
    { value: 'high_control', label: 'High Control' },
    { value: 'groundball', label: 'Groundball' },
    { value: 'no_doubles', label: 'No Doubles' },
    { value: 'strikeout', label: 'Strikeout Stuff' },
];

export const HITTING_STRATEGY_OPTIONS: { value: string | null; label: string }[] = [
    { value: null, label: 'Balanced' },
    { value: 'high_ob', label: 'High OB' },
    { value: 'speed', label: 'Speed' },
    { value: 'slug', label: 'Slug' },
    { value: 'contact', label: 'Contact' },
];

export const DEFENSE_STRATEGY_OPTIONS: { value: string | null; label: string }[] = [
    { value: null, label: 'Balanced' },
    { value: 'low_defense', label: 'Low' },
    { value: 'high_defense', label: 'High' },
    { value: 'elite_defense', label: 'Elite' },
];

export const CATCHER_DEFENSE_STRATEGY_OPTIONS: { value: string | null; label: string }[] = [
    { value: null, label: 'Balanced' },
    { value: 'low_catcher_defense', label: 'Low' },
    { value: 'high_catcher_defense', label: 'High' },
    { value: 'elite_catcher_defense', label: 'Elite' },
];

export async function autofillTeam(
    teamId: string,
    strategy: AutofillStrategy,
    token: string,
    activeFilters?: Record<string, unknown>,
): Promise<AutofillResult> {
    const res = await fetch(`${API_BASE}/user/teams/${teamId}/autofill`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
            pts_distribution: strategy.pts_distribution,
            pitching_strategy: strategy.pitching_strategy,
            hitting_strategy: strategy.hitting_strategy,
            defense_strategy: strategy.defense_strategy,
            catcher_defense_strategy: strategy.catcher_defense_strategy,
            pts_target: strategy.pts_target,
            replace_existing: strategy.replace_existing ?? false,
            team_defense: strategy.team_defense ?? {},
            active_filters: activeFilters ?? {},
        }),
    });
    if (res.status === 422) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.message || body.error || 'Autofill failed');
    }
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `Autofill request failed: ${res.status}`);
    }
    return res.json();
}

// ---------------------------------------------------------------------------
// Guided Draft
// ---------------------------------------------------------------------------

export type GuidedCornerstoneRole = 'ace' | 'star' | 'closer';
export type GuidedRoundRole = GuidedCornerstoneRole | 'field' | 'rotation' | 'bullpen' | 'bench';

export const GUIDED_CORNERSTONES: { role: GuidedCornerstoneRole; label: string }[] = [
    { role: 'ace', label: 'Ace' },
    { role: 'star', label: 'Star' },
    { role: 'closer', label: 'Closer' },
];

export type GuidedOption = {
    card: CardDatabaseRecord;
    /** Roster slot the card is drafted into if picked (e.g. 'SS', 'SP1', 'RP', 'BE'). */
    roster_position: string;
};

export type GuidedRound = {
    complete: false;
    round: {
        /** 1-based round number — picks on the roster so far + 1. */
        index: number;
        /** Total rounds — the team's roster size. */
        total: number;
        phase: 'cornerstone' | 'fill';
        role: GuidedRoundRole;
        label: string;
        /** Roster slot this round fills, or null for the star round (varies per option). */
        position: string | null;
    };
    target_points: number;
    /** ± points window the options were actually drawn from (widens when supply is thin). */
    window: number;
    options: GuidedOption[];
    /** Which cornerstone roles the roster already covers. */
    cornerstones: Record<GuidedCornerstoneRole, boolean>;
};

export type GuidedRoundResponse = GuidedRound | { complete: true };

/** How Fill rounds pick the next roster need — walk the roster in order, or draw any open slot. */
export type GuidedFillOrder = 'linear' | 'random';

export const GUIDED_FILL_ORDER_OPTIONS: { value: GuidedFillOrder; label: string }[] = [
    { value: 'linear', label: 'In order' },
    { value: 'random', label: 'Random' },
];

/** The team's next Guided Draft round, derived server-side from the *saved* roster — call it
 *  again once each pick has been saved. `ptsTarget` is only needed for a team with no pts_limit. */
export async function fetchGuidedRound(
    teamId: string,
    token: string,
    { ptsTarget, order }: { ptsTarget?: number; order: GuidedFillOrder },
    signal?: AbortSignal,
): Promise<GuidedRoundResponse> {
    const res = await fetch(`${API_BASE}/user/teams/${teamId}/guided/round`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ pts_target: ptsTarget, order }),
        signal,
    });
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `Guided draft request failed: ${res.status}`);
    }
    return res.json();
}
