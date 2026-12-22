/**
 * @fileoverview Fictional players (Pablo Sanchez). The backend defines them in
 * `core/card/fictional`; they only have regular season stat lines, so the builder drops the options
 * that need real seasons, clubs or game logs. Type still applies: some are two-way players.
 */

/** Mirrors `FICTIONAL_ID_PREFIX` in the backend */
const FICTIONAL_ID_PREFIX = 'fict_';

export const isFictionalPlayerId = (playerId?: string | null): boolean => !!playerId?.toLowerCase().startsWith(FICTIONAL_ID_PREFIX);

/** Form fields a fictional player can't use, at the only values the backend accepts */
export const FICTIONAL_FORM_FIELDS = {
    stats_period_type: 'REGULAR',
    start_date: null,
    end_date: null,
    split: null,
    league: 'MLB',
    team_override: null,
};
