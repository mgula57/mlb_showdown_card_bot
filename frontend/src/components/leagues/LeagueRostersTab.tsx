import { fetchLeagueTeam, type LeagueSeason, type LeagueState, type LeagueTeam } from '../../api/leagues';
import { updateTeam, type Team } from '../../api/userTeams';
import { NEUTRAL_TEAM_COLOR } from '../../functions/colors';
import type { AccoladesFor } from '../../hooks/useLeagueAccolades';
import { usePolling } from '../../hooks/usePolling';
import CustomSelect from '../shared/CustomSelect';
import { RetryableError } from '../shared/RetryableError';
import { TeamDetail, TeamDetailSkeleton } from '../team_builder/TeamDetail';
import { TeamLogo } from '../team_builder/TeamLogo';
import { ManagerName } from '../shared/ManagerName';
import { AccoladePlates } from './TeamAccolades';
import { canEditLeagueTeams } from './leagueUi';

type Props = {
    /** With the team being looked at first in `my_slot_ids`. */
    state: LeagueState;
    season: LeagueSeason;
    token: string;
    /** From the URL. Left out for my own team. */
    slotId?: string;
    accoladesFor: AccoladesFor;
    onSelect: (slotId: string) => void;
    /** One of my teams' name, colors or logo may have changed - the league page refetches. */
    onSaved: () => void;
};

/** Every team's roster, depth chart and lineups, one at a time, starting on the viewer's own, which they can edit
 *  between sims. */
export function LeagueRostersTab({ state, season, token, slotId, accoladesFor, onSelect, onSaved }: Props) {
    const { league, teams, my_slot_ids: mySlotIds } = state;
    const isMine = (team: LeagueTeam) => mySlotIds.includes(team.slot_id);
    const team = teams.find(({ slot_id }) => slot_id === slotId) ?? teams.find(({ slot_id }) => slot_id === mySlotIds[0]) ?? teams[0];
    if (!team) return null;

    const accolades = accoladesFor(team.slot_id);
    const byName = [...teams].sort((a, b) => a.name.localeCompare(b.name));
    const mine = byName.filter(isMine);
    const options = [...mine, ...byName.filter(other => !isMine(other))].map(option => ({
        value: option.slot_id,
        label: option.name,
        group: mine.length === 0 ? undefined : isMine(option) ? (mine.length > 1 ? 'Your teams' : 'Your team') : 'Around the league',
        icon: <TeamLogo logoUrl={option.logo_url} abbreviation={option.abbreviation} primaryColor={option.primary_color ?? NEUTRAL_TEAM_COLOR} size="sm" />,
        trailing: !isMine(option) && <ManagerName manager={option.manager} />,
    }));

    return (
        <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                <CustomSelect size="lg" className="w-80 max-w-full" value={team.slot_id} onChange={onSelect} options={options} />
                {accolades && (
                    <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1"><AccoladePlates accolades={accolades} leagueId={league.league_id} /></div>
                )}
                {isMine(team) && season.job_status === 'running' && (
                    <p className="text-[12px] text-(--text-secondary)">You can edit your lineup again when the games finish.</p>
                )}
            </div>
            <Roster key={team.team_id} hasClubLook={team.has_club_look} leagueId={league.league_id} teamId={team.team_id} token={token} readOnly={!isMine(team) || !canEditLeagueTeams(season)} onSaved={onSaved} />
        </div>
    );
}

type RosterProps = { hasClubLook: boolean; leagueId: string; teamId: string; token: string; readOnly: boolean; onSaved: () => void };

function Roster({ hasClubLook, leagueId, teamId, token, readOnly, onSaved }: RosterProps) {
    const { data: team, setData, error, refresh } = usePolling<Team>(() => fetchLeagueTeam(token, leagueId, teamId), null, [leagueId, teamId]);

    if (!team) return error ? <RetryableError onRetry={refresh}>{error}</RetryableError> : <TeamDetailSkeleton />;
    return (
        <div className="rounded-card border border-(--divider) overflow-hidden">
            <TeamDetail
                team={team}
                token={token}
                embedded
                readOnly={readOnly}
                lookLockedNote={hasClubLook ? "This league shows teams as their MLB clubs, so the abbreviation and colors are the club's." : undefined}
                onReload={refresh}
                onSave={async updates => {
                    setData(await updateTeam(teamId, updates, token));
                    onSaved();
                }}
            />
        </div>
    );
}
