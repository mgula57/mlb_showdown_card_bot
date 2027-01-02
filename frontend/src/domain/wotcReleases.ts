/**
 * @fileoverview What WOTC released in each set: expansions (Base Set, Trading Deadline...) and the special
 * editions within them (Super Season...). The values match `card_wotc`'s columns and the card search's filters.
 */
import type { PlayerFilters } from './playerFilters';

export type WotcExpansion = 'BS' | 'TD' | 'PR' | 'ASG' | 'PM';
/** An expansion of one set, like "2003-BS". */
export type WotcSetExpansion = `${string}-${WotcExpansion}`;
export type WotcEdition = 'NONE' | 'CC' | 'SS' | 'RS' | 'ASG';

export const WOTC_EXPANSION_LABEL: Record<WotcExpansion, string> = {
    BS: 'Base Set', TD: 'Trading Deadline', PR: 'Pennant Run', ASG: 'All-Star Game', PM: 'Promos',
};
export const WOTC_EDITION_LABEL: Record<WotcEdition, string> = {
    NONE: 'Regular', CC: 'Cooperstown Collection', SS: 'Super Season', RS: 'Rookie Season', ASG: 'All-Star Game',
};

const RELEASES_BY_SET: Record<string, { expansions: WotcExpansion[]; editions: WotcEdition[] }> = {
    '2000': { expansions: ['BS', 'PR'], editions: ['NONE'] },
    '2001': { expansions: ['BS', 'PR'], editions: ['NONE'] },
    '2002': { expansions: ['BS', 'TD', 'PR', 'ASG'], editions: ['NONE', 'SS', 'ASG'] },
    '2003': { expansions: ['BS', 'TD', 'PR', 'PM'], editions: ['NONE', 'CC', 'SS', 'RS'] },
    '2004': { expansions: ['BS', 'TD', 'PR', 'PM'], editions: ['NONE', 'CC', 'SS', 'ASG'] },
    '2005': { expansions: ['BS', 'TD', 'PM'], editions: ['NONE', 'CC'] },
};

/** The expansions a set came out in. */
export const wotcExpansionsOf = (set: string): WotcExpansion[] => RELEASES_BY_SET[set]?.expansions ?? [];

/** Every special edition that any of these sets has. */
export const wotcEditionsIn = (sets: string[]): WotcEdition[] =>
    (Object.keys(WOTC_EDITION_LABEL) as WotcEdition[]).filter(id => sets.some(set => RELEASES_BY_SET[set]?.editions.includes(id)));

/** The expansions of a set that are allowed: the ones picked, or all of them. */
export function allowedExpansions(set: string, { set_expansion: picked = [] }: PlayerFilters): WotcExpansion[] {
    const all = wotcExpansionsOf(set);
    const ofSet = all.filter(expansion => picked.includes(`${set}-${expansion}`));
    return ofSet.length > 0 ? ofSet : all;
}

/** `set_expansion` with one set's allowed expansions changed. Allowing all of them leaves the set out of it. */
export function withAllowedExpansions(set: string, allowed: WotcExpansion[], { set_expansion: picked = [] }: PlayerFilters): WotcSetExpansion[] {
    const others = picked.filter(entry => !entry.startsWith(`${set}-`));
    return allowed.length === wotcExpansionsOf(set).length ? others
        : [...others, ...allowed.map((expansion): WotcSetExpansion => `${set}-${expansion}`)].sort();
}

/** The restrictions without any expansion or edition these sets don't have. No sets takes them all off. */
export function keepWotcReleasesIn(sets: string[], filters: PlayerFilters): PlayerFilters {
    const editions = wotcEditionsIn(sets);
    return {
        ...filters,
        set_expansion: filters.set_expansion?.filter(entry => sets.includes(entry.split('-')[0])),
        edition: filters.edition?.filter(id => editions.includes(id)),
    };
}

/** What's allowed of each set that isn't allowed whole, like "2003 Base Set/Promos", then the picked editions. */
export function wotcReleaseLabels(filters: PlayerFilters): string[] {
    const limitedSets = [...new Set((filters.set_expansion ?? []).map(entry => entry.split('-')[0]))];
    return [
        ...limitedSets.map(set => `${set} ${allowedExpansions(set, filters).map(id => WOTC_EXPANSION_LABEL[id]).join('/')}`),
        ...(filters.edition ?? []).map(id => (id === 'NONE' ? 'Regular cards' : WOTC_EDITION_LABEL[id])),
    ];
}
