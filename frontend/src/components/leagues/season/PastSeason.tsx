import type { ReactNode } from 'react';
import { fetchSeason, type League, type SeasonPayload } from '../../../api/leagues';
import { usePolling } from '../../../hooks/usePolling';
import { InlineError } from '../../shared/InlineError';
import { LeagueSeasonTab } from './LeagueSeasonTab';
import { SeasonResultsSkeleton } from './SeasonResultsSkeleton';

type Props = {
    league: League;
    seasonNumber: number;
    token: string;
    mySlotIds: string[];
    seasonSelect: ReactNode;
};

/** A season before the league's latest. Mount with a `key` per season. */
export function PastSeason({ league, seasonNumber, token, mySlotIds, seasonSelect }: Props) {
    const { data, error } = usePolling<SeasonPayload>(() => fetchSeason(token, league.league_id, seasonNumber), null, [league.league_id, seasonNumber]);
    if (!data) {
        return (
            <div className="flex flex-col items-start gap-5">
                {seasonSelect}
                {error ? <InlineError size="md">{error}</InlineError> : <div className="w-full"><SeasonResultsSkeleton /></div>}
            </div>
        );
    }
    return (
        <LeagueSeasonTab
            league={league}
            season={data.season}
            teams={data.teams}
            shown={data.season}
            hidesResults={false}
            token={token}
            mySlotIds={mySlotIds}
            canManage={false}
            isPast
            seasonSelect={seasonSelect}
        />
    );
}
