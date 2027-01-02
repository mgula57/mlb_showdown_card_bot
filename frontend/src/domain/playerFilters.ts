/**
 * @fileoverview The player restrictions a team (`player_filters`) and a league's card pool share. The keys
 * match the card search's own filters, so they can be passed straight to it.
 */

import type { CardSource } from '../types/cardSource';
import type { WotcEdition, WotcSetExpansion } from './wotcReleases';

export type PlayerFilters = {
    min_year?: number;
    max_year?: number;
    organization?: string[];
    league?: string[];
    team?: string[];
    hand?: string[];
    /** `['false']` leaves out small sample sizes. */
    include_small_sample_size?: string[];
    /** WOTC cards only, like `edition`. The expansions allowed in each set. A set with none here is allowed whole. */
    set_expansion?: WotcSetExpansion[];
    edition?: WotcEdition[];
    /** Release cards only. The editions they can come from, any the manager can open with none here. */
    release_edition_id?: string[];
};

export const HAND_OPTIONS: { value: string; label: string }[] = [
    { value: 'L', label: 'Left' },
    { value: 'R', label: 'Right' },
    { value: 'S', label: 'Switch' },
];

/** The restrictions a card source can answer: only WOTC cards came out in expansions, and they have no real stats to
 *  call a small sample. A release's two-way cards are left out, since a roster can't split one into its two slots. Matches `filters_for_source` on the server. */
export function playerFiltersFor(source: CardSource, filters: Record<string, unknown> | null | undefined): PlayerFilters & { is_two_way_card?: string[] } {
    const { set_expansion, edition, release_edition_id, include_small_sample_size, ...shared } = cleanPlayerFilters(filters);
    if (source === 'WOTC') return cleanPlayerFilters({ ...shared, set_expansion, edition });
    if (source === 'RELEASE') return { ...cleanPlayerFilters({ ...shared, include_small_sample_size, release_edition_id }), is_two_way_card: ['false'] };
    return cleanPlayerFilters({ ...shared, include_small_sample_size });
}

/** The restrictions at least one of these card sources can answer. */
export function withoutUnanswerable(sources: CardSource[], filters: PlayerFilters | undefined): PlayerFilters {
    const answerable = new Set(sources.flatMap(source => Object.keys(playerFiltersFor(source, filters))));
    return Object.fromEntries(Object.entries(cleanPlayerFilters(filters)).filter(([key]) => answerable.has(key)));
}

/** Drops unset and empty restrictions. An empty list would match nothing as a search filter. */
export function cleanPlayerFilters(filters: Record<string, unknown> | null | undefined): PlayerFilters {
    return Object.fromEntries(
        Object.entries(filters ?? {}).filter(([, value]) => value !== undefined && value !== null && !(Array.isArray(value) && value.length === 0)),
    );
}
