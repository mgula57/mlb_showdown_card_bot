/**
 * @fileoverview ReleaseCardSearch - card search over Release Builder editions. Wraps ShowdownCardSearch
 * (source RELEASE) with an edition picker in its search bar; the picked editions are fed in as a locked
 * `release_edition_id` filter so the rest of the filter/sort UI works unchanged. Only the signed-in
 * user's own releases and the ones they saved in the Release Builder are offered. Nothing is searched
 * until the user picks at least one edition; the picks are remembered in localStorage. The Team Builder searches
 * every public release instead, and narrows the editions with `canPickEdition`.
 */

import { useMemo, useState, type ComponentProps } from 'react';
import ShowdownCardSearch, { type FilterSelections } from './ShowdownCardSearch';
import SetMultiSelect from './SetMultiSelect';
import { CardSource } from '../../types/cardSource';
import { useReleaseEditionOptions, type ReleaseEditionOption, type ReleaseEditionScope } from '../../hooks/useReleaseEditionOptions';
import { useAuth } from '../auth/AuthContext';

// The Team Builder's picks are kept apart from the Card Explorer's, since each offers different releases
const STORAGE_KEYS: Record<ReleaseEditionScope, string> = { saved: 'release-card-search-editions', public: 'team-release-search-editions' };
const LOCKED_FILTERS = ['release_edition_id'];

const loadSelectedEditions = (scope: ReleaseEditionScope): string[] => {
    try {
        const parsed = JSON.parse(localStorage.getItem(STORAGE_KEYS[scope]) ?? 'null');
        return Array.isArray(parsed) ? parsed : [];
    } catch {
        return [];
    }
};

const saveSelectedEditions = (scope: ReleaseEditionScope, editionIds: string[]) => {
    try {
        localStorage.setItem(STORAGE_KEYS[scope], JSON.stringify(editionIds));
    } catch {
        // Storage unavailable — the selection just won't persist
    }
};

type ReleaseCardSearchProps = Omit<ComponentProps<typeof ShowdownCardSearch>, 'source' | 'toolbarSlot'> & {
    scope?: ReleaseEditionScope;
    /** Leaves an edition out of the picker. Keep it stable between renders. */
    canPickEdition?: (option: ReleaseEditionOption) => boolean;
};

export default function ReleaseCardSearch({ scope = 'saved', canPickEdition, defaultFilters, lockedFilters, ...searchProps }: ReleaseCardSearchProps) {
    const { session } = useAuth();
    const token = session?.access_token;

    const allOptions = useReleaseEditionOptions(token, scope);
    const options = useMemo(() => (canPickEdition && allOptions ? allOptions.filter(canPickEdition) : allOptions), [allOptions, canPickEdition]);
    const [savedEditionIds, setSavedEditionIds] = useState<string[]>(() => loadSelectedEditions(scope));

    // Saved picks that are no longer searchable (deleted, unpublished, unsaved, signed out) are left out
    const selectedEditionIds = useMemo(() => {
        if (options === null) return savedEditionIds;
        const available = new Set(options.map(o => o.value));
        return savedEditionIds.filter(id => available.has(id));
    }, [options, savedEditionIds]);

    const handleSelectionChange = (editionIds: string[]) => {
        setSavedEditionIds(editionIds);
        saveSelectedEditions(scope, editionIds);
    };

    const filters = useMemo<Partial<FilterSelections>>(
        () => ({ ...defaultFilters, release_edition_id: selectedEditionIds }),
        [defaultFilters, selectedEditionIds]
    );
    const locked = useMemo(() => [...(lockedFilters ?? []), ...LOCKED_FILTERS], [lockedFilters]);

    const editionPicker = options === null ? (
        <div className="h-11 w-28 md:w-48 shrink-0 rounded-card bg-(--background-secondary) animate-pulse" />
    ) : (
        <SetMultiSelect
            className="shrink-0"
            options={options}
            selections={selectedEditionIds}
            onChange={handleSelectionChange}
            placeholder={options.length === 0 ? (token ? 'No releases' : 'Sign in') : 'Pick editions'}
            disabled={options.length === 0}
        />
    );

    return (
        <ShowdownCardSearch
            source={CardSource.RELEASE}
            {...searchProps}
            defaultFilters={filters}
            lockedFilters={locked}
            toolbarSlot={editionPicker}
        />
    );
}
