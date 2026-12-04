/**
 * @fileoverview Player overrides the Custom Card Builder sends with a build.
 *
 * - Type: build any player as a hitter, a pitcher, or a two-way card (Bartolo Colon's 2016 hitting
 *   card, a position player's mop-up innings). The backend errors when the season has no plate
 *   appearances / innings for that role.
 * - Team: one club's part of a single season (Max Scherzer's 2023 Rangers card). Only one season,
 *   and not splits, since a split has no per-team rows. Mirrors `StatsPeriod.supports_team_override`.
 *
 * Both go out as their own fields (`player_type_override`, `two_way`, `team_override`). The backend
 * also reads them from name suffixes ("Bartolo Colon (Hitter)", "Max Scherzer (TEX)"), so a suffix
 * typed into the name moves into the menu and the name stays plain.
 */

import { PLAYER_VERSION_LABELS, type PlayerVersion } from './twoWay';

// ----------------------------------
// Type
// ----------------------------------

/** Which card the builder makes. Auto lets the backend pick from the player's season. */
export type PlayerTypeChoice = 'AUTO' | PlayerVersion;

export const PLAYER_TYPE_CHOICES: PlayerTypeChoice[] = ['AUTO', 'HITTER', 'PITCHER', 'TWO_WAY'];

export const PLAYER_TYPE_LABELS: Record<PlayerTypeChoice, string> = { AUTO: 'Auto', ...PLAYER_VERSION_LABELS };

type TypeFields = { player_type_override?: string | null; two_way?: boolean };

/** Form fields for a type. Two-way builds each side with its own type, so it carries no override. */
export const typeChoiceFormFields = (choice: PlayerTypeChoice): { player_type_override: string | undefined; two_way: boolean } => ({
    player_type_override: choice === 'HITTER' || choice === 'PITCHER' ? choice : undefined,
    two_way: choice === 'TWO_WAY',
});

/** The form's type */
export const typeChoiceFromForm = (form: TypeFields): PlayerTypeChoice => {
    if (form.two_way) return 'TWO_WAY';
    const override = form.player_type_override?.toUpperCase();
    return override === 'PITCHER' || override === 'HITTER' ? override : 'AUTO';
};

// ----------------------------------
// Team
// ----------------------------------

type TeamPeriodFields = { year: string; league: string; stats_period_type: string };

/** Whether a team override applies to the form's stats period */
export const supportsTeamOverride = (form: TeamPeriodFields): boolean =>
    /^\d{4}$/.test(form.year.trim()) && form.league === 'MLB' && form.stats_period_type !== 'SPLIT';

// ----------------------------------
// Name suffixes
// ----------------------------------

const TYPE_SUFFIX_PATTERN = /\s*\((hitter|hitting|pitcher|pitching)\)/i;
/** A club code like "(TEX)". Two or three letters, so it can't be a type suffix. */
const TEAM_SUFFIX_PATTERN = /\s*\(([a-z]{2,3})\)/i;

/**
 * Splits override suffixes off a typed name: "Max Scherzer (TEX)" is the name "Max Scherzer" with
 * the TEX team override. Overrides the name doesn't carry come back undefined.
 */
export const nameOverrides = (name: string): { name: string; player_type_override?: string; team_override?: string } => {
    let plainName = name;
    let player_type_override: string | undefined;
    let team_override: string | undefined;

    const typeMatch = plainName.match(TYPE_SUFFIX_PATTERN);
    if (typeMatch) {
        player_type_override = typeMatch[1].toUpperCase().startsWith('PITCH') ? 'PITCHER' : 'HITTER';
        plainName = plainName.replace(TYPE_SUFFIX_PATTERN, '');
    }
    const teamMatch = plainName.match(TEAM_SUFFIX_PATTERN);
    if (teamMatch) {
        team_override = teamMatch[1].toUpperCase();
        plainName = plainName.replace(TEAM_SUFFIX_PATTERN, '');
    }
    // Only trim when something came off, so a name being typed keeps its trailing space
    return { name: typeMatch || teamMatch ? plainName.trim() : name, player_type_override, team_override };
};

/** A trailing parenthetical, finished or still being typed: " (TEX)", " (TE", " (" */
const TRAILING_PARENTHETICAL_PATTERN = /\s*\([^)]*\)?\s*$/;

/**
 * Whether two typed names are the same player, ignoring a suffix still being typed. Typing " (TEX)" after
 * "Bartolo Colon" (already moved to Pitcher) passes through "Bartolo Colon (", "Bartolo Colon (TE"... and
 * none of those should clear the overrides the name already gave up.
 */
export const isSamePlayerName = (a: string, b: string): boolean => {
    const base = (name: string) => name.replace(TRAILING_PARENTHETICAL_PATTERN, '').trim().toLowerCase();
    return base(a).length > 0 && base(a) === base(b);
};

// ----------------------------------
// One-time notice
// ----------------------------------

const NAME_SUFFIX_NOTICE_KEY = 'customCardBuilder.nameSuffixNoticeSeen';

/** Whether the builder has already explained that a typed suffix moves into Overrides */
export const hasSeenNameSuffixNotice = (): boolean => {
    try { return localStorage.getItem(NAME_SUFFIX_NOTICE_KEY) === '1'; } catch { return true; }
};

export const markNameSuffixNoticeSeen = (): void => {
    try { localStorage.setItem(NAME_SUFFIX_NOTICE_KEY, '1'); } catch { /* private mode: shows again next visit */ }
};

/** The suffixes a name gave up, as typed-looking text: '"(Pitcher)" and "(TEX)"'. Null when none. */
export const movedSuffixesText = ({ player_type_override, team_override }: ReturnType<typeof nameOverrides>): string | null => {
    const typeLabel = player_type_override === 'PITCHER' || player_type_override === 'HITTER' ? PLAYER_TYPE_LABELS[player_type_override] : null;
    const moved = [typeLabel, team_override].filter(Boolean).map(suffix => `"(${suffix})"`);
    return moved.length ? moved.join(' and ') : null;
};
