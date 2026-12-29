// Position group fallbacks: if a card lists "OF" or "IF" instead of a specific spot, map it.
const POSITION_GROUPS: Record<string, string[]> = {
    IF: ['1B', '2B', '3B', 'SS'],
    OF: ['LF', 'CF', 'RF'],
    C: ['C', 'CA'],
    CA: ['C', 'CA'],
};

export const OF_POSITIONS = ['LF', 'CF', 'RF'] as const;
export const IF_POSITIONS = ['1B', '2B', '3B', 'SS'] as const;

/**
 * Card-search `positions` values for every card that can play a field position: the position itself
 * (corner outfield is stored as 'LF/RF') plus the group listing that covers it (IF, OF).
 */
export function searchPositionsFor(position: string): string[] {
    const isIn = (group: readonly string[]) => group.includes(position);
    return [
        position === 'LF' || position === 'RF' ? 'LF/RF' : position,
        ...(isIn(IF_POSITIONS) ? ['IF'] : []),
        ...(isIn(OF_POSITIONS) ? ['OF'] : []),
    ];
}

/**
 * Returns the defensive rating for a position from a positions_and_defense map.
 * Strips "PH-" prefixes, skips DH, and falls back to combined keys (e.g. "2B/SS", "LF/RF")
 * and group keys (IF, OF).
 */
export function defenseAtPosition(
    positionsAndDefense: Record<string, number> | null | undefined,
    position: string | null | undefined,
): number | null {
    if (!positionsAndDefense || !position || position === 'DH') return null;

    const pos = position.startsWith('PH-') ? position.slice(3) : position;

    const exact = positionsAndDefense[pos];
    if (exact !== undefined) return exact;

    // Combined multi-position keys (e.g. WOTC "2B/SS", "1B/3B", "LF/RF")
    for (const [key, val] of Object.entries(positionsAndDefense)) {
        if (key.includes('/') && key.split('/').includes(pos)) return val;
    }

    for (const [group, members] of Object.entries(POSITION_GROUPS)) {
        if (members.includes(pos)) {
            const groupVal = positionsAndDefense[group];
            if (groupVal !== undefined) return groupVal;
        }
    }

    return null;
}

/** Fielding for a player in a spot his card doesn't list: -1, or -2 with no position in the field
 *  at all, as the tabletop rules play first base out of position. Mirrors `OUT_OF_POSITION_FIELDING`
 *  / `NO_POSITION_FIELDING` in mlb_showdown_bot/core/simulation/player.py. */
export const OUT_OF_POSITION_FIELDING = -1;
export const NO_POSITION_FIELDING = -2;

const FIELD_SPOTS = ['C', ...IF_POSITIONS, ...OF_POSITIONS];

/** True when a hitter is placed in a spot his card doesn't list. */
export function isOutOfPosition(positionsAndDefense: Record<string, number> | null | undefined, position: string | null | undefined): boolean {
    if (!positionsAndDefense || !position || position === 'DH') return false;
    const pos = position.startsWith('PH-') ? position.slice(3) : position;
    return FIELD_SPOTS.includes(pos) && defenseAtPosition(positionsAndDefense, pos) === null;
}

/** A player's Fielding (Arm at catcher) where he plays: his card's rating there, or the out of
 *  position penalty when it doesn't list the spot. Null for DH or an unknown card. */
export function fieldingAtPosition(positionsAndDefense: Record<string, number> | null | undefined, position: string | null | undefined): number | null {
    if (!isOutOfPosition(positionsAndDefense, position)) return defenseAtPosition(positionsAndDefense, position);
    const hasFieldPosition = FIELD_SPOTS.some((spot) => defenseAtPosition(positionsAndDefense, spot) !== null);
    return hasFieldPosition ? OUT_OF_POSITION_FIELDING : NO_POSITION_FIELDING;
}
