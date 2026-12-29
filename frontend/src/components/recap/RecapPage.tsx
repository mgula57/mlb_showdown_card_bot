import { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { fetchCommunityRecap, fetchMyRecap, type CommunityRecap, type MyRecap } from '../../api/recap';
import { useAuth } from '../auth/AuthContext';
import { buttonClass } from '../shared/buttonStyles';
import { EmptyState } from '../shared/EmptyState';
import { RetryableError } from '../shared/RetryableError';
import { RECAP_UNTIL, RECAP_YEAR } from './recapContent';
import { RecapSkeleton } from './RecapSkeleton';
import { RecapStory } from './RecapStory';

type Loaded = MyRecap & { userId: string | null; community: CommunityRecap | null };

/** `/recap`: the temporary yearly recap. Signed-out visitors get the site-wide slides. */
export default function RecapPage({ isActive }: { isActive: boolean }) {
    const { user, session, username, loading: authLoading } = useAuth();
    const userId = user?.id ?? null;
    const [loaded, setLoaded] = useState<Loaded | null>(null);
    const [hasError, setHasError] = useState(false);
    const [attempt, setAttempt] = useState(0);
    const [isOver] = useState(() => new Date() >= RECAP_UNTIL);

    // The page stays mounted behind the others, so opening it from Home again would resume on the last slide
    const location = useLocation();
    const fromHome = !!(location.state as { fromHome?: boolean } | null)?.fromHome;
    const [visit, setVisit] = useState(location.key);
    if (isActive && fromHome && visit !== location.key) setVisit(location.key);

    // Kept out of the fetch's dependencies: the token refreshes hourly, which would restart the deck
    const tokenRef = useRef<string | undefined>(undefined);
    useEffect(() => { tokenRef.current = session?.access_token; }, [session?.access_token]);

    useEffect(() => {
        if (authLoading || isOver) return;
        let isCurrent = true;
        const token = tokenRef.current;
        Promise.all([
            fetchCommunityRecap(RECAP_YEAR),
            userId && token ? fetchMyRecap(RECAP_YEAR, token) : { recap: null, gm: null, images: {} },
        ])
            .then(([community, mine]) => {
                if (!isCurrent) return;
                setHasError(false);
                setLoaded({ userId, community, ...mine });
            })
            .catch(() => { if (isCurrent) setHasError(true); });
        return () => { isCurrent = false; };
    }, [authLoading, isOver, userId, attempt]);

    const buildAction = <Link to="/customs" className={buttonClass('primary')}>Build a card</Link>;
    if (isOver) return <EmptyState title="See you next year." action={buildAction}>The {RECAP_YEAR} recap has ended.</EmptyState>;
    if (hasError) {
        return (
            <RetryableError className="p-6" onRetry={() => { setHasError(false); setLoaded(null); setAttempt(previous => previous + 1); }}>
                Couldn't load the recap. Try again.
            </RetryableError>
        );
    }
    // A different user means the loaded recap isn't theirs
    if (!loaded || loaded.userId !== userId) return <RecapSkeleton />;
    if (!loaded.community) return <EmptyState title="Almost there." action={buildAction}>The {RECAP_YEAR} recap isn't ready yet.</EmptyState>;
    return (
        <RecapStory
            key={`${userId ?? 'signed-out'}-${visit}`}
            community={loaded.community}
            recap={loaded.recap}
            gm={loaded.gm}
            images={loaded.images}
            username={username}
            isSignedIn={userId !== null}
            isActive={isActive}
        />
    );
}
