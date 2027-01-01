/**
 * @fileoverview The player restrictions a team (`player_filters`) and a league's card pool share. The keys
 * match the card search's own filters, so they can be passed straight to it.
 */

export type PlayerFilters = {
    min_year?: number;
    max_year?: number;
    organization?: string[];
    league?: string[];
    team?: string[];
    hand?: string[];
    /** `['false']` leaves out small sample sizes. */
    include_small_sample_size?: string[];
};

export const HAND_OPTIONS: { value: string; label: string }[] = [
    { value: 'L', label: 'Left' },
    { value: 'R', label: 'Right' },
    { value: 'S', label: 'Switch' },
];

/** Drops unset and empty restrictions. An empty list would match nothing as a search filter. */
export function cleanPlayerFilters(filters: Record<string, unknown> | null | undefined): PlayerFilters {
    return Object.fromEntries(
        Object.entries(filters ?? {}).filter(([, value]) => value !== undefined && value !== null && !(Array.isArray(value) && value.length === 0)),
    );
}
