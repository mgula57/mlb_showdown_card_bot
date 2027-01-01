import { fetchLeagueTeam } from '../../api/leagues';
import type { Team } from '../../api/userTeams';
import { usePolling } from '../../hooks/usePolling';
import BackButton from '../shared/BackButton';
import { InlineError } from '../shared/InlineError';
import { TeamDetail, TeamDetailSkeleton } from '../team_builder/TeamDetail';
import { LEAGUE_PAGE_CLASS } from './leagueUi';

type Props = {
    leagueId: string;
    teamId: string;
    token: string;
    onBack: () => void;
};

/** Any league team's roster, field and lineups in the Team Builder's view, read-only. */
export function LeagueTeamPage({ leagueId, teamId, token, onBack }: Props) {
    const { data: team, error } = usePolling<Team>(() => fetchLeagueTeam(token, leagueId, teamId), null, [leagueId, teamId]);

    if (team) return <TeamDetail team={team} readOnly token={token} onSave={async () => {}} onBack={onBack} />;
    if (!error) return <TeamDetailSkeleton />;
    return (
        <div className={LEAGUE_PAGE_CLASS}>
            <BackButton onBack={onBack} label="League" className="self-start" />
            <InlineError size="md">{error}</InlineError>
        </div>
    );
}
