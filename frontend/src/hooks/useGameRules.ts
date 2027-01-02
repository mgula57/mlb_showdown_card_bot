import { useCallback, useEffect, useMemo, useState } from 'react';
import {
    chosenRuleValue, defaultChoices, fetchMyRuleset, fetchRuleCatalog, resetMyRuleset, rulesForKinds, saveMyRuleset,
    type GameKind, type RuleChoices, type RuleDescriptor, type Ruleset,
} from '../api/gameRules';

export type GameRulesState = {
    /** The rules players choose. `null` while loading. */
    catalog: RuleDescriptor[] | null;
    /** The user's saved ruleset, or null when they haven't saved one (or are signed out). */
    ruleset: Ruleset | null;
    /** The rules the user's games start from: their saved ones over the defaults. `null` while loading. */
    savedChoices: RuleChoices | null;
    error: string | null;
    save: (choices: RuleChoices) => Promise<void>;
    /** Back to the stock rules. */
    reset: () => Promise<void>;
};

type Loaded = { key: string; catalog: RuleDescriptor[] | null; ruleset: Ruleset | null; error: string | null };

/** The rules catalog and the signed-in user's saved game rules. Bump `reloadKey` to fetch again. */
export function useGameRules(token?: string | null, reloadKey = 0): GameRulesState {
    const key = `${token ?? ''}:${reloadKey}`;
    const [loaded, setLoaded] = useState<Loaded | null>(null);

    useEffect(() => {
        let cancelled = false;
        Promise.all([fetchRuleCatalog(), token ? fetchMyRuleset(token) : Promise.resolve(null)])
            .then(([catalog, ruleset]) => { if (!cancelled) setLoaded({ key, catalog, ruleset, error: null }); })
            .catch((err) => {
                if (!cancelled) setLoaded({ key, catalog: null, ruleset: null, error: err instanceof Error ? err.message : 'Failed to load the game rules' });
            });
        return () => { cancelled = true; };
    }, [key, token]);

    // WHAT'S LOADED FOR ANOTHER USER OR AN EARLIER TRY DOESN'T COUNT
    const current = loaded?.key === key ? loaded : null;

    const save = useCallback(async (choices: RuleChoices) => {
        if (!token) return;
        const ruleset = await saveMyRuleset(choices, token);
        setLoaded((prev) => (prev ? { ...prev, ruleset } : prev));
    }, [token]);

    const reset = useCallback(async () => {
        if (!token) return;
        await resetMyRuleset(token);
        setLoaded((prev) => (prev ? { ...prev, ruleset: null } : prev));
    }, [token]);

    const catalog = current?.catalog ?? null;
    const ruleset = current?.ruleset ?? null;
    const savedChoices = useMemo(
        () => (catalog ? { ...defaultChoices(catalog), ...ruleset?.rules } : null),
        [catalog, ruleset],
    );
    return { catalog, ruleset, savedChoices, error: current?.error ?? null, save, reset };
}

/** The rules a game of `gameKind` being set up will use: the user's saved ones, with any changes
 *  made for this game over them. Only the rules chosen for that kind are in it. */
export function useGameRulesForGame(token: string | null | undefined, gameKind: GameKind) {
    const { catalog, savedChoices, ruleset, error } = useGameRules(token);
    // CHANGES FOR THIS GAME, OVER THE SAVED RULES. A "RUN AGAIN" PRESET CAN SET THEM BEFORE THOSE LOAD.
    const [edited, setEdited] = useState<RuleChoices>({});
    const kindCatalog = useMemo(() => (catalog ? rulesForKinds(catalog, [gameKind]) : null), [catalog, gameKind]);
    const choices = useMemo(() => {
        if (!kindCatalog || !savedChoices) return null;
        const chosen = { ...savedChoices, ...edited };
        return Object.fromEntries(kindCatalog.map((rule) => [rule.key, chosenRuleValue(rule, chosen)]));
    }, [kindCatalog, savedChoices, edited]);
    return {
        catalog: kindCatalog,
        /** `null` while loading. */
        choices,
        /** Changes for this game; a partial set (a preset's) keeps the saved value for the rest. */
        setChoices: setEdited,
        isSaved: !!ruleset,
        /** Whether the game can start: the rules have loaded, or failed to (it then plays the standard rules). */
        isReady: choices !== null || error !== null,
        error,
    };
}
