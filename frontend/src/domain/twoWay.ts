/**
 * @fileoverview Two-way (TWP) card rules shared by the builder and every card view.
 *
 * A two-way card is the player's hitting card with his full pitching card nested in `two_way`, and
 * `total_points` holding the sum. Mirrors `TwoWayCardImage.SUPPORTED_SETS` /
 * `UNSUPPORTED_PARALLELS_00_01` in core/card/two_way_image.py: keep both in sync.
 */

import type { ShowdownBotCard } from '../api/showdownBotCard';
import type { CardDatabaseRecord } from '../api/card_db/cardDatabase';
import { hasVariableSpeedSet } from '../functions/showdownSets';

/** Sets with a two-way card layout */
export const TWO_WAY_SETS: ReadonlySet<string> = new Set(['2000', '2001', 'CLASSIC', '2002', '2003', '2004', '2005', 'EXPANDED']);

/** Parallels the 2000/2001 split layout can't show */
const UNSUPPORTED_PARALLELS_00_01 = ['BREAKOUT', 'BOOSTER'];

/** Image sources a two-way card can use. One uploaded/linked photo can't fill both halves. */
export const TWO_WAY_IMAGE_SOURCES: ReadonlySet<string> = new Set(['AUTO']);

export const supportsTwoWay = (set: string): boolean => TWO_WAY_SETS.has(set);

/** Parallels a two-way card can't use in the given set */
export const twoWayExcludedParallels = (set: string): string[] =>
    hasVariableSpeedSet([set]) ? UNSUPPORTED_PARALLELS_00_01 : [];

/** Readable list of the supported sets, e.g. for a disabled control's tooltip */
export const TWO_WAY_SETS_LABEL = [...TWO_WAY_SETS].join(', ');

export type TwoWayCard = ShowdownBotCard & { two_way: ShowdownBotCard };

export const isTwoWayCard = (card: ShowdownBotCard | null | undefined): card is TwoWayCard =>
    !!card?.two_way;

export type TwoWaySide = 'hitting' | 'pitching';

/** The card for one side of a two-way card. Regular cards return themselves. */
export const twoWaySide = (card: ShowdownBotCard, side: TwoWaySide): ShowdownBotCard =>
    side === 'pitching' && card.two_way ? card.two_way : card;

/** One side of a two-way card as its own single-role card: no nested side or total, so it renders
 *  with the set's regular layout. The side's image still points at the two-way render. */
export const singleSideCard = (card: ShowdownBotCard, side: TwoWaySide): ShowdownBotCard =>
    ({ ...twoWaySide(card, side), two_way: null, total_points: null });

/** The side a two-way card's search row describes, or null for any other row */
export const twoWayRecordSide = (record: { is_two_way_card?: boolean; two_way_side?: string | null } | null | undefined): TwoWaySide | null =>
    record?.is_two_way_card ? (record.two_way_side === 'PITCHER' ? 'pitching' : 'hitting') : null;

/** Points shown for a card: the hitting + pitching total on two-way cards */
export const displayPoints = (card: ShowdownBotCard): number =>
    card.two_way ? (card.total_points ?? card.points + card.two_way.points) : card.points;

// ----------------------------------
// Builder versions
// ----------------------------------

/** Which card a two-way player's search pick builds */
export type PlayerVersion = 'TWO_WAY' | 'HITTER' | 'PITCHER';

export const PLAYER_VERSION_LABELS: Record<PlayerVersion, string> = {
    TWO_WAY: 'Two-Way',
    HITTER: 'Hitter',
    PITCHER: 'Pitcher',
};

/** The backend reads a hitter/pitcher choice from a "(HITTER)"/"(PITCHER)" suffix on the name */
const TYPE_SUFFIX_PATTERN = /\s*\((hitter|hitting|pitcher|pitching)\)/gi;

/** Form fields for a version. Two-way keeps the HITTER override (the hitting side is the main card)
 *  and a plain name, since the backend builds each side with its own suffix. */
export const versionFormFields = (name: string, version: PlayerVersion): { name: string; player_type_override: string; two_way: boolean } => {
    const baseName = name.replace(TYPE_SUFFIX_PATTERN, '').trim();
    return {
        name: version === 'TWO_WAY' ? baseName : `${baseName} (${version})`,
        player_type_override: version === 'PITCHER' ? 'PITCHER' : 'HITTER',
        two_way: version === 'TWO_WAY',
    };
};

/** The form's version. Null for a hand-typed name with no version picked yet (the backend picks the type). */
export const versionFromForm = (form: { player_type_override?: string | null; two_way?: boolean }): PlayerVersion | null => {
    if (form.two_way) return 'TWO_WAY';
    const override = form.player_type_override?.toUpperCase();
    return override === 'PITCHER' || override === 'HITTER' ? override : null;
};

// ----------------------------------
// Team rosters
// ----------------------------------

/**
 * Ids of a two-way card's sides. A team roster holds them in two slots: the hitting side in the
 * lineup, the pitching side in the rotation or bullpen. BOT ids look like
 * `{year}-{player}-(two_way)-{set}` (hitting, also the archived card's id) and
 * `{year}-{player}-(two_way)-(pitcher)-{set}` (pitching). Mirrors `TwoWayCardId` in
 * mlb_showdown_bot/core/card/two_way_card_id.py: keep both in sync.
 */
export const TWO_WAY_CARD_ID = (() => {
    const TWO_WAY_MARKER = '-(two_way)-';
    const PITCHING_MARKER = '-(two_way)-(pitcher)-';
    const side = (cardId: string | null | undefined): TwoWaySide | null =>
        !cardId || !cardId.includes(TWO_WAY_MARKER) ? null : cardId.includes(PITCHING_MARKER) ? 'pitching' : 'hitting';
    const archiveId = (cardId: string): string => cardId.replace(PITCHING_MARKER, TWO_WAY_MARKER);
    const sideId = (cardId: string, wanted: TwoWaySide): string =>
        wanted === 'pitching' ? archiveId(cardId).replace(TWO_WAY_MARKER, PITCHING_MARKER) : archiveId(cardId);
    const partnerId = (cardId: string): string | null => {
        const own = side(cardId);
        return own ? sideId(cardId, own === 'hitting' ? 'pitching' : 'hitting') : null;
    };
    /** `{year}-{player}`: shared by a player season's hitter, pitcher and two-way cards */
    const playerSeasonKey = (cardId: string): string | null => {
        const parts = cardId.split('-');
        return parts.length >= 3 && /^\d+$/.test(parts[0]) ? `${parts[0]}-${parts[1]}` : null;
    };
    /** Every BOT card id a player season can have in a set. A two-way player's own cards can carry a
     *  type override (`(hitter)`/`(pitcher)`), as Baseball Reference seasons do. */
    const playerSeasonIds = (key: string, set: string): { single: string[]; twoWay: string[] } => ({
        single: [`${key}-${set}`, `${key}-(hitter)-${set}`, `${key}-(pitcher)-${set}`],
        twoWay: [`${key}${TWO_WAY_MARKER}${set}`, `${key}${PITCHING_MARKER}${set}`],
    });
    return { side, archiveId, sideId, partnerId, playerSeasonKey, playerSeasonIds };
})();

/**
 * BOT card ids a team can't draft because of the two-way rules: a drafted two-way card blocks that
 * player season's own hitter/pitcher cards, and a drafted single-role card blocks his two-way card.
 * Mirrors the duplicate check in `Team.two_way_roster_errors`.
 */
export const twoWayBlockedCardIds = (draftedBotCardIds: string[]): string[] => draftedBotCardIds.flatMap(cardId => {
    const key = TWO_WAY_CARD_ID.playerSeasonKey(cardId);
    const set = cardId.split('-').pop();
    if (!key || !set) return [];
    const ids = TWO_WAY_CARD_ID.playerSeasonIds(key, set);
    return TWO_WAY_CARD_ID.side(cardId) ? ids.single : ids.twoWay;
});

/** A two-way search row's own side's points. Every other row: its points. */
export const sidePoints = (record: CardDatabaseRecord): number =>
    record.is_two_way_card
        ? record.side_points ?? record.points - (record.two_way?.points ?? 0)
        : record.points;

/** One side's points on a two-way search row (either side's row) */
export const twoWayRecordSidePoints = (record: CardDatabaseRecord, side: TwoWaySide): number =>
    twoWayRecordSide(record) === side ? sidePoints(record) : record.two_way?.points ?? 0;

/** Ids the player's own single-role card for one side of a two-way card id can have: the regular
 *  hitter or pitcher card of that player season and set, which a one-way pick drafts instead. */
export const singleRoleCardIds = (twoWayCardId: string, side: TwoWaySide): string[] => {
    const key = TWO_WAY_CARD_ID.playerSeasonKey(twoWayCardId);
    const set = twoWayCardId.split('-').pop();
    if (!key || !set) return [];
    const ids = TWO_WAY_CARD_ID.playerSeasonIds(key, set).single;
    return ids.filter(id => id.includes('-(pitcher)-') === (side === 'pitching'));
};

/** A card record as a roster slot holds it: a two-way side row is priced at its own side's points,
 *  so a team's per-slot sums add the two sides up to the card's total (before its discount). */
export const asRosterRecord = (record: CardDatabaseRecord): CardDatabaseRecord =>
    record.is_two_way_card ? { ...record, points: sidePoints(record), side_points: sidePoints(record) } : record;

export type TwoWayDiscountMode = 'MULTIPLIER' | 'FLAT';

/** The two-way discount types a team can pick, with the value that means "no discount".
 *  `bounds` mirror `Team.TWO_WAY_DISCOUNT_BOUNDS`. */
export const TWO_WAY_DISCOUNT_MODES: { mode: TwoWayDiscountMode; label: string; defaultValue: number; bounds: [number, number] }[] = [
    { mode: 'MULTIPLIER', label: 'Multiplier', defaultValue: 1, bounds: [0, 1] },
    { mode: 'FLAT', label: 'Flat PT', defaultValue: 0, bounds: [0, 500] },
];

export const clampTwoWayDiscount = (mode: TwoWayDiscountMode, value: number): number => {
    const [min, max] = TWO_WAY_DISCOUNT_MODES.find(m => m.mode === mode)!.bounds;
    return Math.min(max, Math.max(min, value));
};

/** A team's two-way discount setting. Challenge teams (`creation_source: 'challenge'`) never discount. */
export type TwoWayDiscountSetting = { two_way_discount_mode?: TwoWayDiscountMode; two_way_discount_value?: number; creation_source?: string | null };

/** The discount a team actually applies: challenge teams play by the challenge's rules, where
 *  two-way cards cost their full total. Mirrors `Team.applies_two_way_discount`. */
const appliedTwoWayDiscount = (team: TwoWayDiscountSetting): { mode: TwoWayDiscountMode; value: number } => {
    const mode = team.two_way_discount_mode ?? 'MULTIPLIER';
    if (team.creation_source === 'challenge') return { mode: 'MULTIPLIER', value: 1 };
    return { mode, value: team.two_way_discount_value ?? (mode === 'FLAT' ? 0 : 1) };
};

/** e.g. "0.9x", "-10 PT", or "None" when the setting doesn't discount */
export const twoWayDiscountLabel = (team: TwoWayDiscountSetting): string => {
    const { mode, value } = appliedTwoWayDiscount(team);
    if (mode === 'FLAT') return value > 0 ? `-${value} PT` : 'None';
    return value < 1 ? `${value}x` : 'None';
};

/**
 * Points a team's two-way discount takes off its roster: a MULTIPLIER scales each two-way card's
 * hitting + pitching total, a FLAT discount takes its value off each two-way card. `pointsOf` reads
 * a slot's (side) points. Mirrors `Team.slot_cost` / `PostgresDB._ROSTER_SLOT_COST_SQL`.
 */
export const twoWayDiscountPoints = (
    team: TwoWayDiscountSetting & { roster: { card_id: string }[] },
    pointsOf: (cardId: string) => number,
): number => {
    const { mode, value } = appliedTwoWayDiscount(team);
    return team.roster.reduce((discount, slot) => {
        const side = TWO_WAY_CARD_ID.side(slot.card_id);
        if (!side) return discount;
        if (mode === 'FLAT') return discount + (side === 'hitting' ? value : 0);
        return discount + pointsOf(slot.card_id) * (1 - value);
    }, 0);
};

/**
 * What one roster slot costs a team: a bench slot at the bench multiplier, a two-way side at its own
 * points after the team's discount (a multiplier on both sides, or the flat amount off the hitting
 * side), anything else at its points. Mirrors `Team.slot_cost` / `PostgresDB._ROSTER_SLOT_COST_SQL`.
 */
export const rosterSlotCost = (
    team: TwoWayDiscountSetting & { bench_pts_multiplier: number },
    slot: { card_id: string; roster_position: string },
    points: number,
): number => {
    if (slot.roster_position === 'BE') return points * team.bench_pts_multiplier;
    const side = TWO_WAY_CARD_ID.side(slot.card_id);
    if (!side) return points;
    const { mode, value } = appliedTwoWayDiscount(team);
    if (mode === 'FLAT') return side === 'hitting' ? points - value : points;
    return points * value;
};

/** What a whole two-way card costs on a team: its total after the team's two-way discount */
export const twoWayCardCost = (
    team: TwoWayDiscountSetting,
    totalPoints: number,
): number => {
    const { mode, value } = appliedTwoWayDiscount(team);
    return mode === 'FLAT' ? totalPoints - value : totalPoints * value;
};

/** Positions on a team for each side of a two-way search row: the hitting side's lineup spots
 *  (rated positions plus DH, never the bench) and the pitching side's roles (the rotation for a
 *  starter, the bullpen otherwise). `expandPositions` turns card positions into roster slot keys. */
export const twoWayPlacements = (
    record: CardDatabaseRecord,
    rotationRoles: string[],
    expandPositions: (positions: string[]) => string[],
): { hitting: string[]; pitching: string[] } => {
    const ownPositions = Object.keys(record.positions_and_defense ?? {});
    const otherPositions = record.two_way?.positions_list ?? [];
    const isPitchingRow = record.two_way_side === 'PITCHER';
    const hittingPositions = isPitchingRow ? otherPositions : ownPositions;
    const pitchingPositions = isPitchingRow ? ownPositions : otherPositions;
    return {
        hitting: [...new Set([...expandPositions(hittingPositions), 'DH'])],
        pitching: pitchingPositions.includes('STARTER') ? rotationRoles : ['RP'],
    };
};

// ----------------------------------
// Two-way picks (Team Builder)
// ----------------------------------

/** A side's choice that leaves it off the team: the pick drafts the player's regular card for the other side */
export const SKIP_SIDE = 'SKIP';
/** A two-way pick's slots: the hitting side's lineup position and the pitching side's role ('RP' =
 *  bullpen). Either can be `SKIP_SIDE`; null means not chosen yet. */
export type TwoWayPlacement = { hitting: string | null; pitching: string | null };
/** A placement ready to draft: both sides chosen, at most one skipped */
export type CompleteTwoWayPlacement = { hitting: string; pitching: string };

/** The side a one-way placement drafts, or null when it drafts both */
export const oneWaySide = (placement: CompleteTwoWayPlacement): TwoWaySide | null =>
    placement.pitching === SKIP_SIDE ? 'hitting' : placement.hitting === SKIP_SIDE ? 'pitching' : null;
