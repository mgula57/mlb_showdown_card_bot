import { fetchPublicLeagues, type LeagueListItem } from '../../api/leagues';
import { usePolling } from '../../hooks/usePolling';
import { EmptyState } from '../shared/EmptyState';
import { Heading } from '../shared/Heading';
import { RetryableError } from '../shared/RetryableError';
import { LeagueItem, LeagueItemSkeleton } from './LeagueItem';
import { LEAGUE_GRID_CLASS } from './leagueUi';

type Props = {
    /** Empty when signed out. */
    token: string;
    userId: string | undefined;
    /** Leagues already on the page as ones to join, left out here. */
    hiddenIds?: string[];
    onOpen: (leagueId: string) => void;
};

/** The leagues whose commissioners let anyone follow along, signed in or not. */
export function PublicLeagues({ token, userId, hiddenIds = [], onOpen }: Props) {
    const { data, error, refresh } = usePolling<LeagueListItem[]>(() => fetchPublicLeagues(token), null, [userId]);
    const leagues = data?.filter(league => !hiddenIds.includes(league.league_id));

    return (
        <section>
            <Heading level="section" as="h2">Public Leagues</Heading>
            <p className="mb-3 text-[13px] text-(--text-secondary)">Where anyone can follow along.</p>
            {error ? (
                <RetryableError onRetry={refresh}>{error}</RetryableError>
            ) : !leagues ? (
                <div className={LEAGUE_GRID_CLASS}>
                    {Array.from({ length: 3 }, (_, i) => <LeagueItemSkeleton key={i} />)}
                </div>
            ) : leagues.length === 0 ? (
                <EmptyState size="inline">No leagues to follow right now.</EmptyState>
            ) : (
                <div className={LEAGUE_GRID_CLASS}>
                    {leagues.map(league => (
                        <LeagueItem key={league.league_id} league={league} userId={userId} onClick={() => onOpen(league.league_id)} />
                    ))}
                </div>
            )}
        </section>
    );
}
