import type { TeamIdentity } from '../../domain/team';
import { showdownSets } from '../../functions/showdownSets';
import { DEFAULT_LEAGUE_AWARDS, type CommissionerRole, type League, type LeagueAward, type LeagueCardTeamLimit, type LeagueLook, type LeaguePoolSource, type LeagueSeason, type LeagueSeasonStatus, type LeagueSettings, type LeagueSlot, type LeagueState, type LeagueTeam, type LeagueTeamOverlap, type MlbClub } from '../../api/leagues';

/** The container of a page about one league. Detail pages run the full width of the content area. */
export const LEAGUE_PAGE_CLASS = 'flex flex-col gap-4 pt-4 pb-16 px-4 sm:px-8 w-full';

/** Whether teams are drafted, rather than brought from the Team Builder. */
export const isDraftLeague = (settings: LeagueSettings): boolean => settings.roster_mode !== 'bring';

export const leaguePoolSource = (settings: LeagueSettings): LeaguePoolSource => settings.pool_source ?? 'RELEASE';

export const POOL_SOURCE_LABEL: Record<LeaguePoolSource, string> = { RELEASE: 'Releases', BOT: 'Bot', WOTC: 'WOTC' };

export const TEAM_OVERLAP_LABEL: Record<LeagueTeamOverlap, string> = { allowed: 'Any card', card: 'No repeat cards', player: 'No repeat players' };

export const COMMISSIONER_ROLE_LABEL: Record<CommissionerRole, string> = { head: 'Commissioner', co: 'Co-commissioner' };

/** How someone runs the league, or null if they don't. */
export function commissionerRole(league: Pick<League, 'commissioner_user_id' | 'co_commissioner_user_ids'>, userId: string | null | undefined): CommissionerRole | null {
    if (!userId) return null;
    if (userId === league.commissioner_user_id) return 'head';
    return league.co_commissioner_user_ids.includes(userId) ? 'co' : null;
}

/** Everyone who manages a team in the league, by user id. */
export const managersOf = (slots: LeagueSlot[]): Map<string, LeagueSlot> =>
    new Map(slots.flatMap(slot => (slot.user_id ? [[slot.user_id, slot] as const] : [])).reverse());

/** Whether no season is under way, which is when the rules and teams can change. */
export const isBetweenSeasons = ({ season }: Pick<LeagueState, 'season'>): boolean => !season || season.status === 'complete';

/** Whether teams play a real MLB season's schedule as its clubs, rather than a round robin. */
export const isMlbScheduleLeague = (settings: LeagueSettings): boolean => settings.schedule_source === 'mlb';

export const CARD_TEAM_LIMIT_LABEL: Record<LeagueCardTeamLimit, string> = { none: 'Any club', club: 'Own franchise', custom: 'Set per team' };

export const LEAGUE_AWARD_LABEL: Record<LeagueAward, string> = {
    mvp: 'MVP',
    cy_young: 'Cy Young',
    rookie_of_year: 'Rookie of the Year',
    silver_sluggers: 'Silver Slugger',
    gold_gloves: 'Gold Glove',
    series_mvps: 'Series MVP',
};

/** The awards a league gives out, none of them if they're off. */
export const leagueAwards = (settings: LeagueSettings): LeagueAward[] => settings.awards ?? DEFAULT_LEAGUE_AWARDS;

/** Where a league stands before its first season starts. */
export const waitingLabel = (settings: LeagueSettings): string => (isDraftLeague(settings) ? 'Waiting for the draft' : 'Waiting for teams');

export const setName = (showdownSet: string): string => showdownSets.find(set => set.value === showdownSet)?.name ?? showdownSet;

/** Whether a league has its own logo or colors yet. */
export const hasLeagueLook = (look: LeagueLook): boolean => !!(look.logo_url || look.primary_color || look.secondary_color);

/** Up to three initials from a league's name, standing in for its logo. */
export const leagueInitials = (name: string): string =>
    name.split(/\s+/).map(word => word.match(/[\p{L}\p{N}]/u)?.[0] ?? '').join('').slice(0, 3).toUpperCase();

/** A league team as the shared `TeamChip` badge expects it. */
export function leagueTeamIdentity(team: Pick<LeagueTeam, 'team_id' | 'abbreviation' | 'name' | 'primary_color' | 'secondary_color'>): TeamIdentity {
    return {
        key: team.team_id,
        id: team.team_id,
        abbreviation: team.abbreviation,
        name: team.name,
        primaryColor: team.primary_color ?? undefined,
        secondaryColor: team.secondary_color ?? undefined,
    };
}

/** Whether the CPU picks for a team: it has no manager, or its manager handed it over. Mirrors `LeagueDraft.is_cpu_seat`. */
export const isCpuSeat = (team: Pick<LeagueTeam, 'user_id' | 'is_cpu_controlled'>): boolean => !team.user_id || team.is_cpu_controlled;

/** Each team's manager by schedule key, which is its abbreviation, for the shared sim result views. */
export const managersByTeam = (teams: Pick<LeagueTeam, 'abbreviation' | 'manager'>[]): Record<string, string> =>
    Object.fromEntries(teams.map(team => [team.abbreviation, team.manager]));

/** The gold panel a season's champion (`SeasonChampion`) sits on. Padding is the caller's. */
export const CHAMPION_PANEL_CLASS = 'rounded-card border border-(--gold)/40 bg-[color-mix(in_srgb,var(--gold)_10%,var(--background-primary))]';

export const SEASON_STATUS_LABEL: Record<LeagueSeasonStatus, string> = {
    drafting: 'Drafting',
    setup: 'Finalizing rosters',
    regular: 'Regular season',
    postseason: 'Postseason',
    complete: 'Complete',
};

/** Whether managers can change their lineups right now. Mirrors `LeagueTeamGuard.update_error`. */
export const canEditLeagueTeams = (season: Pick<LeagueSeason, 'status' | 'job_status'>): boolean =>
    ['setup', 'regular', 'postseason'].includes(season.status) && season.job_status !== 'running';

/** Whether a season's roster deadline is behind us. */
export const isPastDeadline = ({ ready_by: readyBy }: Pick<LeagueSeason, 'ready_by'>): boolean => !!readyBy && new Date(readyBy).getTime() <= Date.now();

/** How many of a season's teams are ready for it to start, and how many there are. */
export const readyCount = (teams: Pick<LeagueTeam, 'is_ready'>[]): [number, number] => [teams.filter(team => team.is_ready).length, teams.length];

/** A team in the league page's Rosters tab. */
export const rosterPath = (leagueId: string, slotId: string): string => `/leagues/${leagueId}/rosters/${slotId}`;

/** A team's roster on a page of its own, which also opens one only entered for the next season. */
export const leagueTeamPath = (leagueId: string, teamId: string): string => `/leagues/${leagueId}/teams/${teamId}`;

/** What can be set about where a team sits in its league, whichever its settings call for. */
export const usesSlotPlacement = (settings: LeagueSettings): boolean =>
    isMlbScheduleLeague(settings) || (settings.divisions ?? []).length > 0 || settings.card_team_limit === 'custom';

/** Where a team sits in the league: its MLB club, its division, and whose cards it's limited to. */
export const slotPlacementNotes = (slot: LeagueSlot, settings: LeagueSettings): string[] => [
    isMlbScheduleLeague(settings) && slot.mlb_club,
    (settings.divisions ?? []).length > 0 && slot.division,
    settings.card_team_limit === 'custom' && slot.card_teams.length > 0 && `${slot.card_teams.join(', ')} cards only`,
].filter(note => !!note).map(String);

export function errorMessage(err: unknown): string {
    return err instanceof Error ? err.message : String(err);
}

export type DivisionSeats = { name: string; seats: LeagueSlot[]; openClubs: MlbClub[] };

/** The seats of a league playing a real MLB schedule by division, in club order, with the clubs nobody has,
 *  and the seats still without a club. No divisions when there are no clubs. */
export function seatsByDivision(clubs: MlbClub[], slots: LeagueSlot[]): { divisions: DivisionSeats[]; withoutClub: LeagueSlot[] } {
    const slotByClub = new Map(slots.map(slot => [slot.mlb_club, slot]));
    const divisions = new Map<string, DivisionSeats>();
    for (const club of clubs) {
        const division = divisions.get(club.division) ?? { name: club.division, seats: [], openClubs: [] };
        divisions.set(club.division, division);
        const slot = slotByClub.get(club.abbreviation);
        if (slot) division.seats.push(slot);
        else division.openClubs.push(club);
    }
    const codes = new Set(clubs.map(club => club.abbreviation));
    return { divisions: [...divisions.values()], withoutClub: slots.filter(slot => !slot.mlb_club || !codes.has(slot.mlb_club)) };
}

/** The team that won the league's current season, once that can be shown. */
export function leagueChampion(state: LeagueState, shown: LeagueSeason | null): LeagueTeam | undefined {
    if (state.season?.job_status === 'running' || shown?.status !== 'complete') return undefined;
    return state.teams.find(team => team.team_id === shown.champion_team_id);
}
