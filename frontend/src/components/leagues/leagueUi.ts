import type { TeamIdentity } from '../../domain/team';
import { showdownSets } from '../shared/SiteSettingsContext';
import type { LeaguePoolSource, LeagueSeasonStatus, LeagueSettings, LeagueTeam } from '../../api/leagues';

/** Whether teams are drafted, rather than brought from the Team Builder. */
export const isDraftLeague = (settings: LeagueSettings): boolean => settings.roster_mode !== 'bring';

export const leaguePoolSource = (settings: LeagueSettings): LeaguePoolSource => settings.pool_source ?? 'RELEASE';

export const POOL_SOURCE_LABEL: Record<LeaguePoolSource, string> = { RELEASE: 'Releases', BOT: 'Bot', WOTC: 'WOTC' };

/** Where a league stands before its first season starts. */
export const waitingLabel = (settings: LeagueSettings): string => (isDraftLeague(settings) ? 'Waiting for the draft' : 'Waiting for teams');

export const setName = (showdownSet: string): string => showdownSets.find(set => set.value === showdownSet)?.name ?? showdownSet;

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
