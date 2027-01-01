import type { TeamIdentity } from '../../domain/team';
import { showdownSets } from '../../functions/showdownSets';
import type { LeagueCardTeamLimit, LeagueLook, LeaguePoolSource, LeagueSeasonStatus, LeagueSettings, LeagueSlot, LeagueTeam, LeagueTeamOverlap, MlbClub } from '../../api/leagues';

/** The container of a page about one league. Detail pages run the full width of the content area. */
export const LEAGUE_PAGE_CLASS = 'flex flex-col gap-4 py-4 px-4 sm:px-8 w-full';

/** Whether teams are drafted, rather than brought from the Team Builder. */
export const isDraftLeague = (settings: LeagueSettings): boolean => settings.roster_mode !== 'bring';

export const leaguePoolSource = (settings: LeagueSettings): LeaguePoolSource => settings.pool_source ?? 'RELEASE';

export const POOL_SOURCE_LABEL: Record<LeaguePoolSource, string> = { RELEASE: 'Releases', BOT: 'Bot', WOTC: 'WOTC' };

export const TEAM_OVERLAP_LABEL: Record<LeagueTeamOverlap, string> = { allowed: 'Any card', card: 'No repeat cards', player: 'No repeat players' };

/** Whether teams play a real MLB season's schedule as its clubs, rather than a round robin. */
export const isMlbScheduleLeague = (settings: LeagueSettings): boolean => settings.schedule_source === 'mlb';

export const CARD_TEAM_LIMIT_LABEL: Record<LeagueCardTeamLimit, string> = { none: 'Any club', club: 'Own franchise', custom: 'Set per team' };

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

/** Who runs a team. A CPU team's own name already is its club's, so it just reads "CPU". */
export const managerLabel = (team: Pick<LeagueTeam, 'user_id' | 'display_name'>): string => (team.user_id ? team.display_name : 'CPU');

export const SEASON_STATUS_LABEL: Record<LeagueSeasonStatus, string> = {
    drafting: 'Drafting',
    setup: 'Setting lineups',
    regular: 'Regular season',
    postseason: 'Postseason',
    complete: 'Complete',
};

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
