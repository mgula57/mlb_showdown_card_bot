/**
 * @fileoverview Client-side profanity check for user-submitted team names/abbreviations.
 * This is instant feedback only — the backend (mlb_showdown_bot/api/utils/profanity_filter.py)
 * is the real enforcement point and re-checks on every create/update, since this check is
 * trivially bypassed by calling the API directly.
 */
import * as leoProfanity from 'leo-profanity';

/**
 * The Negro Leagues (and the Negro National / American Leagues by name), allowed only as the
 * league's name so the word on its own is still caught. Mirrors `_ALLOWED_LEAGUE_PATTERN` in the
 * backend filter.
 */
const ALLOWED_PHRASES = /\bnegro\s+(?:national\s+|american\s+)?leagues?\b/gi;

export const containsProfanity = (text: string | null | undefined): boolean =>
    !!text && leoProfanity.check(text.replace(ALLOWED_PHRASES, ' '));
