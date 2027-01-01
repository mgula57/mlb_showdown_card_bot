import { useEffect } from 'react';
import { Link } from 'react-router-dom';
import { FaPenToSquare } from 'react-icons/fa6';
import { fetchLeagueTeam, type LeagueEntry, type LeagueState, type LeagueTeam } from '../../api/leagues';
import { updateTeam, type Team } from '../../api/userTeams';
import { NEUTRAL_TEAM_COLOR } from '../../functions/colors';
import type { AccoladesFor } from '../../hooks/useLeagueAccolades';
import { usePolling } from '../../hooks/usePolling';
import BackButton from '../shared/BackButton';
import { buttonClass } from '../shared/buttonStyles';
import CustomSelect from '../shared/CustomSelect';
import { ManagerName } from '../shared/ManagerName';
import { Plate } from '../shared/Plate';
import { RetryableError } from '../shared/RetryableError';
import { TeamDetail, TeamDetailSkeleton } from '../team_builder/TeamDetail';
import { TeamLogo } from '../team_builder/TeamLogo';
import { AccoladePlates } from './TeamAccolades';
import { canEditLeagueTeams, isBetweenSeasons, isDraftLeague } from './leagueUi';

type Props = {
    /** With the team being looked at first in `my_slot_ids`. */
    state: LeagueState;
    token: string;
    userId?: string;
    teamId: string;
    accoladesFor: AccoladesFor;
    onSelect: (teamId: string) => void;
    /** To every team in the league. */
    onShowAll: () => void;
    /** To wherever a past season's team was opened from. */
    onBack: () => void;
    /** One of my teams' name, colors or logo may have changed - the league page refetches. */
    onSaved: () => void;
};

/** One team's roster, depth chart and lineups in the Teams tab, with the rest of the league a select away. The viewer
 *  edits their own here between sims. A team entered for the next season is still its manager's in the Team Builder,
 *  so it's edited there. One from a past season has no others to switch to, and can't be edited. */
export function LeagueTeamRoster({ state, token, userId, teamId, accoladesFor, onSelect, onShowAll, onBack, onSaved }: Props) {
    const { league, season, teams, entries, slots, my_slot_ids: mySlotIds } = state;
    const team = teams.find(({ team_id }) => team_id === teamId);
    const entry = team ? undefined : entries.find(({ team_id }) => team_id === teamId);
    const current = team ?? entry;
    const isMine = ({ slot_id }: Pick<LeagueTeam, 'slot_id'>) => mySlotIds.includes(slot_id);
    const accolades = current && accoladesFor(current.slot_id);

    // Opened from a tile that can be far down the page
    useEffect(() => { window.scrollTo(0, 0); }, []);

    const managerOf = (slotId: string) => {
        const slot = slots.find(({ slot_id }) => slot_id === slotId);
        return slot && (!slot.user_id ? 'CPU' : slot.username ? `@${slot.username}` : slot.display_name);
    };
    const byName: (LeagueTeam | LeagueEntry)[] = [...(entry ? entries : teams)].sort((a, b) => a.name.localeCompare(b.name));
    const mine = byName.filter(isMine);
    const options = [...mine, ...byName.filter(other => !isMine(other))].map(option => ({
        value: option.team_id,
        label: option.name,
        group: mine.length === 0 ? undefined : isMine(option) ? (mine.length > 1 ? 'Your teams' : 'Your team') : 'Around the league',
        icon: <TeamLogo logoUrl={option.logo_url} abbreviation={option.abbreviation} primaryColor={option.primary_color ?? NEUTRAL_TEAM_COLOR} size="sm" />,
        trailing: !isMine(option) && <ManagerName manager={'manager' in option ? option.manager : managerOf(option.slot_id)} />,
    }));

    // Between seasons of brought teams, the last season's rosters and the next one's can both be opened
    const seasonLabel = !season || isDraftLeague(league.settings) || !isBetweenSeasons(state) ? null
        : team ? `Season ${season.season_number}` : entry ? `Season ${season.season_number + 1}` : null;

    return (
        <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                {current ? (
                    <>
                        <BackButton onBack={onShowAll} label="All teams" />
                        <CustomSelect size="lg" className="w-80 max-w-full" value={teamId} onChange={onSelect} options={options} />
                    </>
                ) : <BackButton onBack={onBack} />}
                {seasonLabel && <Plate variant="outline" size="sm">{seasonLabel}</Plate>}
                {accolades && (
                    <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1"><AccoladePlates accolades={accolades} leagueId={league.league_id} /></div>
                )}
                {entry && entry.owner_user_id === userId && (
                    <Link to={`/teams/${entry.team_id}`} className={buttonClass('secondary', 'sm')}><FaPenToSquare /> Edit team</Link>
                )}
                {team && isMine(team) && season?.job_status === 'running' && (
                    <p className="text-[12px] text-(--text-secondary)">You can edit your lineup again when the games finish.</p>
                )}
            </div>
            <Roster
                key={teamId}
                hasClubLook={!!team?.has_club_look}
                leagueId={league.league_id}
                teamId={teamId}
                token={token}
                readOnly={!team || !isMine(team) || !season || !canEditLeagueTeams(season)}
                onSaved={onSaved}
            />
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
