/**
 * @fileoverview `userTeams.Team` is already the canonical roster on both sides of this app —
 * `fetchShowdownTeam` returns it for a real MLB/WBC roster, persisted user teams round-trip it,
 * and the sim's `SimTeam.from_builder_team` consumes the same shape for tournament mode. This
 * file does not invent a new roster type; it just gives that type a domain-facing name and a
 * `TeamIdentity` projection so a roster and an MLB team can render through the same `TeamChip`.
 */
import { BULLPEN_ROLES, ROTATION_ROLES, MAX_STARTERS, type PitcherAssignment, type RosterSlotRef, type Team, type TeamRosterSlot } from "../api/userTeams";
import type { CardDatabaseRecord } from "../api/card_db/cardDatabase";
import { CardSource } from "../types/cardSource";
import type { TeamIdentity } from "./team";

export type RosterView = Team;

export const toTeamIdentity = (team: RosterView): TeamIdentity => ({
    key: team.team_id,
    id: team.team_id,
    abbreviation: team.abbreviation,
    name: team.name,
    primaryColor: team.primary_color,
    secondaryColor: team.secondary_color,
});

const CLOSER_ROLE = 'CL';
const isCloserSlot = (slot: RosterSlotRef) => slot.roster_position.toUpperCase() === CLOSER_ROLE;
const isBullpenSlot = (slot: RosterSlotRef) => BULLPEN_ROLES.includes(slot.roster_position.toUpperCase());

/** The bullpen as the team page shows it: the closer on top, then the owner's order if they've set
 *  one, otherwise highest points first. Read from the roster rather than `Team.rotation`, which
 *  reports every reliever as a plain 'RP'. */
export function orderedBullpen(
    roster: RosterSlotRef[], isCustomOrder: boolean | undefined, pointsOf: (cardId: string) => number,
): PitcherAssignment[] {
    const bullpen = roster.filter(isBullpenSlot);
    const ordered = isCustomOrder
        ? bullpen
        : [...bullpen].sort((a, b) => pointsOf(b.card_id) - pointsOf(a.card_id));
    return [...ordered.filter(isCloserSlot), ...ordered.filter(slot => !isCloserSlot(slot))].map(slot => ({
        card_id: slot.card_id,
        card_source: slot.card_source,
        role: isCloserSlot(slot) ? CLOSER_ROLE : 'RP',
    }));
}

/** Rewrites the roster so its bullpen slots follow `cardIds`, leaving every other slot in place. */
export function withBullpenOrder(roster: TeamRosterSlot[], cardIds: string[]): TeamRosterSlot[] {
    const slotById = new Map(roster.map(slot => [slot.card_id, slot]));
    const reordered = cardIds.flatMap(cardId => slotById.get(cardId) ?? []);
    let next = 0;
    return roster.map(slot => (isBullpenSlot(slot) ? reordered[next++] ?? slot : slot));
}

/** Makes `cardId` the team's one closer, or removes the role if it's already theirs. */
export function withToggledCloser(roster: TeamRosterSlot[], cardId: string): TeamRosterSlot[] {
    return roster.map(slot => {
        if (!isBullpenSlot(slot)) return slot;
        const becomesCloser = slot.card_id === cardId && !isCloserSlot(slot);
        return { ...slot, roster_position: becomesCloser ? CLOSER_ROLE : 'RP' };
    });
}

const LINEUP_SLOTS = 9;

/** A league roster counts a two-way player's pitching card at this fraction while it also holds
 *  his hitting card. Mirrors `DraftRoster.TWO_WAY_PTS_MULTIPLIER` in
 *  mlb_showdown_bot/core/league/draft.py - keep the two in sync. */
export const TWO_WAY_PTS_MULTIPLIER = 0.5;

/** The two-way rule for a team: league teams apply it, every other team doesn't. */
export const teamTwoWayPtsMultiplier = (team: Pick<Team, 'source'>): number | undefined =>
    team.source === 'league' ? TWO_WAY_PTS_MULTIPLIER : undefined;

/** Per-card points multiplier from the two-way rule: `multiplier` for each pitching card whose
 *  player's hitting card is also among `cardIds`, 1 for every other card. */
export function twoWayPtsMultipliers(
    cardIds: string[],
    cardMap: Record<string, CardDatabaseRecord | null | undefined>,
    multiplier: number | undefined,
): (cardId: string) => number {
    if (!multiplier || multiplier === 1) return () => 1;
    const cards = cardIds.map(id => cardMap[id]).filter((card): card is CardDatabaseRecord => !!card);
    const isPitcher = (card: CardDatabaseRecord) => card.player_type?.toUpperCase() === 'PITCHER';
    const hitterIds = new Set(cards.filter(card => !isPitcher(card) && card.bref_id).map(card => card.bref_id));
    const discounted = new Set(cards.filter(card => isPitcher(card) && hitterIds.has(card.bref_id)).map(rosterCardId));
    return cardId => (discounted.has(cardId) ? multiplier : 1);
}

/**
 * roster_size may exceed the fixed minimums (9 lineup + num_starters + min_bench +
 * min_bullpen); autofill fills that slack as extra bench/bullpen spots, split in the same
 * ratio as their configured minimums. Mirrors `_split_extra_roster_slots` in
 * mlb_showdown_bot/core/card/team_builder/autofill.py — keep the two in sync.
 */
export function effectiveBenchBullpenMinimums(team: {
    roster_size: number;
    num_starters: number;
    min_bench: number;
    min_bullpen: number;
}): { bench: number; bullpen: number } {
    const baseMin = LINEUP_SLOTS + team.num_starters + team.min_bench + team.min_bullpen;
    const extra = Math.max(0, team.roster_size - baseMin);
    if (extra === 0) return { bench: team.min_bench, bullpen: team.min_bullpen };

    const total = team.min_bench + team.min_bullpen;
    const bullpenExtra = total > 0
        ? Math.min(extra, Math.round((extra * team.min_bullpen) / total))
        : Math.floor(extra / 2);
    const benchExtra = extra - bullpenExtra;

    return { bench: team.min_bench + benchExtra, bullpen: team.min_bullpen + bullpenExtra };
}

type BucketFill = { filled: number; target: number };

/**
 * How many bench / bullpen rows the draft UI should render (filled cards + trailing empty
 * "add" placeholders). Placeholders are shown up to each bucket's displayed target; once
 * every displayed slot is filled, one extra "add another" row appears — but only while the
 * roster still has room for it after reserving every other bucket's unmet need.
 *
 * "Need" for lineup/rotation is the full target (`lineup` = 9, `rotation` = `num_starters`).
 * For the sibling free-form bucket it's only the *hard* configured minimum (`benchMin` /
 * `bullpenMin`), not its `effectiveBenchBullpenMinimums` target — so roster slack beyond the
 * hard minimums is offered to bench AND bullpen, and the drafter decides where the last man
 * goes. Once one bucket claims that slot the other's "add" row retracts.
 */
export function benchBullpenSlotCounts(args: {
    rosterSize: number;
    /** Total roster.length (every drafted slot, all buckets). */
    rosterCount: number;
    lineup: BucketFill;
    rotation: BucketFill;
    /** `target` is the displayed (effective) minimum from `effectiveBenchBullpenMinimums`. */
    bench: BucketFill;
    bullpen: BucketFill;
    /** Hard configured `min_bench` / `min_bullpen` — what the sibling bucket must reserve. */
    benchMin: number;
    bullpenMin: number;
}): { bench: number; bullpen: number } {
    const deficit = (target: number, filled: number) => Math.max(0, target - filled);
    const fixedDeficit =
        deficit(args.lineup.target, args.lineup.filled) +
        deficit(args.rotation.target, args.rotation.filled);

    const rowsFor = (self: BucketFill, selfMin: number, otherReserved: number): number => {
        const floor = Math.max(selfMin, self.filled);
        const free = args.rosterSize - args.rosterCount - otherReserved;
        if (free <= 0) return floor;
        const target = Math.max(self.target, floor);
        const withAdd = self.filled >= self.target ? target + 1 : target;
        return Math.min(withAdd, floor + free);
    };

    return {
        bench: rowsFor(args.bench, args.benchMin,
            fixedDeficit + deficit(args.bullpenMin, args.bullpen.filled)),
        bullpen: rowsFor(args.bullpen, args.bullpenMin,
            fixedDeficit + deficit(args.benchMin, args.bench.filled)),
    };
}

/** Move `cardId` into the open `toPosition`, or swap it with `swapWithCardId` (taking its spot). */
export type RosterMove = { cardId: string; toPosition: string; swapWithCardId: string | null };

/** A card's showdown positions as roster/lineup slot keys */
export function expandCardPositions(positions: string[]): string[] {
    return positions.flatMap(pos => {
        if (pos === 'CA') return ['C'];  // showdown notation → roster/lineup slot key
        if (pos === 'LF/RF') return ['LF', 'RF'];
        if (pos === 'IF') return ['1B', '2B', '3B', 'SS'];
        if (pos === 'OF') return ['LF', 'CF', 'RF'];
        return [pos];
    });
}

/** The rotation roles a team with `numStarters` starters fills (SP1..SPn) */
export const activeRotationRoles = (numStarters: number): string[] => ROTATION_ROLES.slice(0, Math.min(numStarters, MAX_STARTERS));

/**
 * Every roster position `card` could be drafted into, in roster-slot notation (C, not CA):
 * the field spots its positions cover plus first base, DH and bench for hitters; the rotation
 * roles for a starter; the generic 'RP' for any other pitcher. Any hitter can play first base,
 * out of position (see `fieldingAtPosition`), as the tabletop rules allow.
 */
export function getEligiblePositions(card: CardDatabaseRecord, numStarters: number): string[] {
    if (card.is_pitcher) {
        if ('STARTER' in card.positions_and_defense) return activeRotationRoles(numStarters);
        // The bullpen is free-form — every reliever is a generic 'RP', no closer slot.
        return ['RP'];
    }
    return [...new Set([...expandCardPositions(Object.keys(card.positions_and_defense)), '1B', 'DH', 'BE'])];
}

/** The id a roster slot holds for a card: a release card's own id, or the showdown card's `card_id` (falling back to `id`
 *  for sources whose search rows don't carry one). A release card's `card_id` is the archive card behind it. */
export const rosterCardId = (card: Pick<CardDatabaseRecord, 'id' | 'card_id' | 'source'>): string =>
    card.source === CardSource.RELEASE ? card.id : card.card_id || card.id;
