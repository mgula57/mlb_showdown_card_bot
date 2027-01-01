import { useEffect, useState } from 'react';
import { fetchRuleCatalog, leagueRuleCatalog, type RuleDescriptor } from '../api/gameRules';

export type LeagueGameRulesState = {
    /** The simulation settings a league chooses. `null` while loading, or if they didn't. */
    catalog: RuleDescriptor[] | null;
    error: string | null;
};

/** The simulation settings a commissioner picks for a league, with their labels and defaults. */
export function useLeagueGameRules(): LeagueGameRulesState {
    const [state, setState] = useState<LeagueGameRulesState>({ catalog: null, error: null });
    useEffect(() => {
        let cancelled = false;
        fetchRuleCatalog()
            .then(catalog => { if (!cancelled) setState({ catalog: leagueRuleCatalog(catalog), error: null }); })
            .catch(err => { if (!cancelled) setState({ catalog: null, error: err instanceof Error ? err.message : 'Failed to load the simulation settings' }); });
        return () => { cancelled = true; };
    }, []);
    return state;
}
