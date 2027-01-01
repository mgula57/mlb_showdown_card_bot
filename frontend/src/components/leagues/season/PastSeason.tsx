import { fetchSeason, type League, type SeasonPayload } from '../../../api/leagues';
import { usePolling } from '../../../hooks/usePolling';
import BackButton from '../../shared/BackButton';
import { InlineError } from '../../shared/InlineError';
import { LeagueSeasonTab } from './LeagueSeasonTab';
import { SeasonResultsSkeleton } from './SeasonResultsSkeleton';

type Props = {
    league: League;
    seasonNumber: number;
    token: string;
    mySlotIds: string[];
    isCommissioner: boolean;
    /** Refetches the league, whose history this season is part of. */
    onChange: () => Promise<void>;
    onBack: () => void;
};

/** A season before the league's latest, opened from History. Mount with a `key` per season. */
export function PastSeason({ league, seasonNumber, token, mySlotIds, isCommissioner, onChange, onBack }: Props) {
    const { data, error, refresh } = usePolling<SeasonPayload>(() => fetchSeason(token, league.league_id, seasonNumber), null, [league.league_id, seasonNumber]);
    if (!data) {
        return (
            <div className="flex flex-col items-start gap-5">
                <BackButton onBack={onBack} label="History" className="border border-(--divider) px-3! py-1.5!" />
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
            canManage={isCommissioner}
            onChange={async () => { await Promise.all([refresh(), onChange()]); }}
            isPast
            onBack={onBack}
        />
    );
}
