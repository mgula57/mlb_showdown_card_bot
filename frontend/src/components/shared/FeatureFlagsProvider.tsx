import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { fetchFeatures, type FeatureKey } from '../../api/featureFlags';
import { FeatureFlagsContext } from '../../hooks/useFeature';
import { useAuth } from '../auth/AuthContext';

/** Loads the features the viewer can use, again whenever they sign in or out. Goes inside `AuthProvider`. */
export function FeatureFlagsProvider({ children }: { children: ReactNode }) {
    const { session, loading: isAuthLoading } = useAuth();
    const token = session?.access_token;
    const viewer = session?.user.id ?? 'signed-out';
    const [loaded, setLoaded] = useState<{ viewer: string; features: FeatureKey[] } | null>(null);
    const [reloadKey, setReloadKey] = useState(0);

    useEffect(() => {
        if (isAuthLoading) return;
        let cancelled = false;
        fetchFeatures(token)
            .then(features => { if (!cancelled) setLoaded({ viewer, features }); })
            .catch(err => {
                console.error('Error fetching features:', err);
                // A failed refresh keeps what this viewer already had
                if (!cancelled) setLoaded(prev => prev?.viewer === viewer ? prev : { viewer, features: [] });
            });
        return () => { cancelled = true; };
    }, [isAuthLoading, token, viewer, reloadKey]);

    const refresh = useCallback(() => setReloadKey(key => key + 1), []);
    // What another viewer could use doesn't count
    const current = !isAuthLoading && loaded?.viewer === viewer ? loaded : null;
    const value = useMemo(
        () => ({ features: new Set(current?.features), isLoading: !current, refresh }),
        [current, refresh],
    );
    return <FeatureFlagsContext.Provider value={value}>{children}</FeatureFlagsContext.Provider>;
}
