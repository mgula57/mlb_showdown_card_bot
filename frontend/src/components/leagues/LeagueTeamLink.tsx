import { Link } from 'react-router-dom';
import type { LeagueTeam } from '../../api/leagues';
import { TeamChip } from '../shared/TeamChip';
import { buttonClass } from '../shared/buttonStyles';
import { leagueTeamIdentity } from './leagueUi';

type Props = {
    leagueId: string;
    team: Pick<LeagueTeam, 'team_id' | 'abbreviation' | 'name' | 'primary_color' | 'secondary_color'>;
    /** Leave out where the name is already beside it. */
    showName?: boolean;
};

const teamPath = (leagueId: string, teamId: string) => `/leagues/${leagueId}/teams/${teamId}`;

/** A league team's chip, and its name on wider screens, linking to its roster (`LeagueTeamPage`). */
export function LeagueTeamLink({ leagueId, team, showName = false }: Props) {
    return (
        <Link
            to={teamPath(leagueId, team.team_id)}
            title={`View ${team.name}`}
            aria-label={`View ${team.name}`}
            className="flex items-center gap-2 min-w-0 text-[12px] text-(--text-secondary) hover:text-(--text-primary) hover:underline"
        >
            <TeamChip team={leagueTeamIdentity(team)} />
            {showName && <span className="hidden sm:inline truncate">{team.name}</span>}
        </Link>
    );
}

/** The same link as a button. */
export function ViewTeamButton({ leagueId, team }: Pick<Props, 'leagueId'> & { team: Pick<LeagueTeam, 'team_id' | 'name'> }) {
    return (
        <Link to={teamPath(leagueId, team.team_id)} className={buttonClass('secondary', 'sm')} title={`View ${team.name}`} aria-label={`View ${team.name}`}>
            View team
        </Link>
    );
}
