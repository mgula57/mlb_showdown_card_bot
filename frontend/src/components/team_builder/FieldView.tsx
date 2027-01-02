import { Fragment, useEffect, useRef, useState } from 'react';
import type { Lineup, LineupSlot, TeamRosterSlot, PitcherAssignment, RosterSlotRef } from '../../api/userTeams';
import { ROTATION_ROLES } from '../../api/userTeams';
import type { CardDatabaseRecord } from '../../api/card_db/cardDatabase';
import { CardItemCompactFromCardDatabaseRecord, type CardItemStatBadge } from '../cards/CardItemCompact';
import { FaPlus, FaPencil, FaArrowsUpDownLeftRight } from 'react-icons/fa6';
import { fieldingAtPosition, OF_POSITIONS, IF_POSITIONS } from '../shared/DefenseUtils';
import { useRosterCardDetail } from '../cards/useReleaseCardDetail';
import { rosterCardId, orderedBullpen, twoWayPtsMultipliers } from '../../domain/roster';
import { rosterSlotCost, type TwoWayDiscountSetting } from '../../domain/twoWay';
import { buildLineupKpis, buildBenchKpis, buildPitcherKpis } from './TeamKpiUtils';
import { SectionHeader } from '../shared/SectionHeader';
import { Modal } from '../shared/Modal';
import { CardDetail } from '../cards/CardDetail';
import { SlotSavingOverlay } from './SlotSavingOverlay';
import { CardNotFoundOverlay } from '../shared/CardNotFoundOverlay';
import { type RosterMoveControls, type RosterMoveSlotState, moveSlotClass } from '../../hooks/useRosterMove';
import { CAPS_LABEL_CLASS } from '../shared/fieldStyles';
import { smoothScrollBehavior } from '../../hooks/usePrefersReducedMotion';
import { FieldArt, FIELD_ART_HEADROOM_PADDING } from '../games/GameField';
import { FieldGround } from '../shared/FieldGround';

// [left, top] card centers as percentages of `GameField`'s field box (the 703x369 infield region
// of the 3D art). The art is in perspective, so the outfield sits in the headroom above the box
// (negative y) and the catcher/DH on the plate's dirt near the bottom. Cards are 25% of the box's
// width, so neighbors stay at least that far apart sideways or a card-height apart vertically.
const POSITION_COORDS: Record<string, [number, number]> = {
    CF:  [50, -16],
    LF:  [13, -3],
    RF:  [87, -3],
    SS:  [35, 20],
    '2B': [65, 20],
    '3B': [13, 45],
    '1B': [87, 45],
    C:   [50, 91],
    DH:  [84, 88],
    // Award-winner-only slots (Gold Glove Pitcher/Utility, Silver Slugger Utility)
    P:   [50, 55],
    UT:  [84, 88],
};
/** UT's spot when DH is shown too (e.g. Silver Slugger), mirroring DH across the plate. */
const UT_BESIDE_DH: [number, number] = [16, 88];

/** Room above the field box: the art's deep outfield, or enough for the CF card on a narrow field. */
const FIELD_PADDING_TOP = `max(${FIELD_ART_HEADROOM_PADDING}, calc(8.5% + 30px))`;
/** Room below the field box for the bottom of the catcher card, which sits on the plate's dirt. */
const FIELD_PADDING_BOTTOM = 'calc(1.5% + 12px)';

export const FIELD_POSITIONS = ['CF', 'LF', 'RF', 'SS', '2B', '3B', '1B', 'C', 'DH'] as const;

export type FieldViewRosterData<Slot extends RosterSlotRef = TeamRosterSlot> = {
    roster: Slot[];
    rotation: PitcherAssignment[];
    benchPtsMultiplier: number;
    /** Discount for a two-way player's pitching card (`teamTwoWayPtsMultiplier`); unset = none. */
    twoWayPtsMultiplier?: number;
    /** The team's two-way discount, so a two-way side's tile and section totals show what it costs */
    twoWayDiscount?: TwoWayDiscountSetting;
    bullpenOrderCustom?: boolean;
    minBench: number;
    minBullpen: number;
    maxRotation: number;
    /** How many bench / bullpen rows to render (filled + trailing empty "add" placeholders).
     *  Set only while drafting/editing; omitted for read-only views, which show filled only. */
    draftSlots?: { bench: number; bullpen: number };
};

/** Generic over the roster slot shape so a read-only snapshot (`RosterSlotRef`) renders too. */
type FieldViewProps<Slot extends RosterSlotRef = TeamRosterSlot> = {
    lineup: Lineup;
    cardMap: Record<string, CardDatabaseRecord | null>;
    onSlotClick: (position: string, currentSlot: LineupSlot | null) => void;
    /** Bench is free-form: `current` is the row being replaced, or null to add a new one. */
    onBenchClick?: (current: Slot | null) => void;
    /** Bullpen is free-form: `current` is the arm being replaced, or null to add a new one. */
    onBullpenClick?: (current: PitcherAssignment | null) => void;
    onRoleClick?: (role: string, current: PitcherAssignment | null) => void;
    readOnly?: boolean;
    /** Only empty slots can be clicked to fill - filled cards get no "Replace" action (a league
     *  draft, where picks are final). */
    emptySlotsOnly?: boolean;
    activePosition?: string | null;
    /** Rotation role ('SP2') being filled, or 'RP' / 'BE' to highlight the next open bullpen /
     *  bench row (those rows are interchangeable, so only the first open one lights up). */
    activeRole?: string | null;
    rosterData?: FieldViewRosterData<Slot>;
    hoveredCardId?: string | null;
    onCardHover?: (cardId: string | null) => void;
    /** True while cardMap entries are still being fetched — shows loading placeholders for filled-but-unresolved slots */
    isLoadingCards?: boolean;
    /** Field positions / rotation roles whose draft pick just landed but whose lineup/rotation
     *  the server hasn't re-derived yet — the slot gets a spinner overlay until the save lands. */
    pendingPositions?: ReadonlySet<string>;
    /** Which field slots to render, e.g. append 'P'/'UT' for a Gold Glove/Silver Slugger showcase. Defaults to the standard 9-man lineup. */
    positions?: readonly string[];
    /** Label shown in the header above the field (defaults to "Starting Lineup") */
    headerLabel?: string;
    /** Hides the OF/IF/CA defense badges and points totals — off by default for read-only showcases where they don't apply */
    showDefenseSummary?: boolean;
    /** Shows the total points banner above the field — off by default for read-only showcases where it doesn't apply */
    showTotalPoints?: boolean;
    /** Which detail stat to show on the cards (defaults to 'defense') */
    detailStat1Category?: 'defense' | 'hr' | 'outs';
    /** card_id -> a simulated season's statline (`SimStatLine.stats`) - when a slot's card_id has
     * an entry, the card-detail modal opened from that slot shows a SIM column (see
     * `CardDetail`'s `simStats` prop) alongside the card's projection and real-life stat. */
    simStatsMap?: Record<string, Record<string, number>>;
    /** Passed to `CardDetail`'s `tooltip` when the opened slot has a `simStatsMap` entry - see
     * `CardDetail`'s prop of the same name. */
    simStatsTooltip?: string;
    /** card_id -> a stat shown in place of each card's command badge (e.g. a sim season's OPS / ERA). */
    statBadgeMap?: Record<string, CardItemStatBadge>;
    /** card_id -> display name/id, surfaced on the "card not found" overlay for a filled-but-unresolved
     *  position slot (e.g. an award recipient whose card_bot card couldn't be located). */
    notFoundLabels?: Record<string, { name?: string; playerId?: number | string }>;
    /** Smooth-scrolls this slot into view whenever `key` changes — a field position ('SS'), a
     *  rotation role ('SP2'), or 'RP' / 'BE' for the first empty bullpen / bench row. Used by
     *  Guided Draft to follow each round; `key` (the round) re-triggers even when consecutive
     *  rounds target the same generic slot. */
    scrollTarget?: { position: string; key: string | number } | null;
    /** `stacked` puts rotation / bullpen / bench below the field; `side` puts them in a scrolling
     *  column beside it, sized to the field's height, and drops the lineup header (a dashboard tile). */
    layout?: 'stacked' | 'side';
    /** Lets filled cards be moved to another spot (`useRosterMove`). Its Move button takes the
     *  card's action slot when there's no Replace. */
    move?: RosterMoveControls;
};


function sumGroupDefense(positions: readonly string[], slotByPosition: Record<string, LineupSlot>, cardMap: Record<string, CardDatabaseRecord | null>): number | null {
    let total = 0;
    for (const pos of positions) {
        const slot = slotByPosition[pos];
        const card = slot ? cardMap[slot.card_id] : null;
        const val = fieldingAtPosition(card?.positions_and_defense, pos) || 0;
        total += val;
    }
    return total;
}

export function FieldView<Slot extends RosterSlotRef = TeamRosterSlot>({
    lineup, cardMap, onSlotClick, onBenchClick, onBullpenClick, onRoleClick, readOnly = false, emptySlotsOnly = false, activePosition, activeRole,
    rosterData, hoveredCardId, onCardHover, isLoadingCards, pendingPositions,
    positions = FIELD_POSITIONS, headerLabel = 'Starting Lineup', showDefenseSummary = true, showTotalPoints = false, detailStat1Category = 'defense',
    simStatsMap, simStatsTooltip, statBadgeMap, notFoundLabels, scrollTarget, layout = 'stacked', move,
}: FieldViewProps<Slot>) {
    const isSide = layout === 'side';
    const rootRef = useRef<HTMLDivElement>(null);
    useEffect(() => {
        const root = rootRef.current;
        if (!root || !scrollTarget) return;
        const { position } = scrollTarget;
        // Bench/bullpen rows are keyed 'BE1'/'RP1'..., so a generic 'BE'/'RP' target lands on the
        // first empty row of that section (falling back to its first row).
        const target = position === 'BE' || position === 'RP'
            ? root.querySelector(`[data-slot^="${position}"][data-empty]`) ?? root.querySelector(`[data-slot^="${position}"]`)
            : root.querySelector(`[data-slot="${position}"]`);
        target?.scrollIntoView({ behavior: smoothScrollBehavior(), block: 'center' });
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [scrollTarget?.position, scrollTarget?.key]);

    // `onDraft` runs the same handler as the card's inline action button (opens the slot-fill
    // flow) — surfaced as a "Draft" button inside the CardDetail modal while editing.
    const [detailCard, setDetailCard] = useState<{ card: CardDatabaseRecord; onDraft?: () => void } | null>(null);
    const detailProps = useRosterCardDetail(detailCard?.card);
    const openDetail = (card: CardDatabaseRecord, draft?: () => void) =>
        setDetailCard({ card, onDraft: readOnly || !draft ? undefined : draft });

    const slotByPosition = Object.fromEntries(
        lineup.slots.map(s => [s.field_position, s])
    );

    // Outfield Defense
    const totalDefOF = sumGroupDefense(OF_POSITIONS, slotByPosition, cardMap);
    const totalCountOfFilledOF = OF_POSITIONS.filter(pos => slotByPosition[pos]).length;
    const avgDefOF = totalCountOfFilledOF > 0 ? (totalDefOF! / totalCountOfFilledOF) : null;
    const colorDefOF = avgDefOF !== null ? (avgDefOF > 1.75 ? 'text-(--green)' : avgDefOF > 1 ? 'text-(--warning)' : 'text-(--red)') : 'text-primary';

    // Infield Defense
    const totalDefIF = sumGroupDefense(IF_POSITIONS, slotByPosition, cardMap);
    const totalCountOfFilledIF = IF_POSITIONS.filter(pos => slotByPosition[pos]).length;
    const avgDefIF = totalCountOfFilledIF > 0 ? (totalDefIF! / totalCountOfFilledIF) : null;
    const colorDefIF = avgDefIF !== null ? (avgDefIF >= 2.5 ? 'text-(--green)' : avgDefIF >= 1.75 ? 'text-(--warning)' : 'text-(--red)') : 'text-primary';

    // Catcher Arm
    const cSlot = slotByPosition['C'];
    const cCard = cSlot ? cardMap[cSlot.card_id] : null;
    const armC = fieldingAtPosition(cCard?.positions_and_defense, 'C');
    const colorArmC = armC ? (armC > 7 ? 'text-(--green)' : armC > 3 ? 'text-(--warning)' : 'text-(--red)') : 'text-primary';

    const pts = (cardId: string) => cardMap[cardId]?.points ?? 0;
    // League rule: a two-way player's pitching card at a discount while his hitting card is also rostered
    const twoWayMultiplier = twoWayPtsMultipliers((rosterData?.roster ?? []).map(slot => slot.card_id), cardMap, rosterData?.twoWayPtsMultiplier);
    // What a slot costs the team (bench multiplier, two-way discount): tiles show it, section totals sum it
    const costRules = { bench_pts_multiplier: rosterData?.benchPtsMultiplier ?? 1, ...rosterData?.twoWayDiscount };
    const slotCost = (cardId: string, rosterPosition: string) =>
        Math.round(rosterSlotCost(costRules, { card_id: cardId, roster_position: rosterPosition }, pts(cardId)) * twoWayMultiplier(cardId));
    const moveStateFor = (position: string, occupantId: string | null): RosterMoveSlotState =>
        move?.slotState(position, occupantId) ?? { isMoving: false, isTarget: false, isDimmed: false };
    /** A filled card's corner button: Replace while slots can be refilled, else Move (when moves are on). */
    const cardAction = (cardId: string, onReplace?: () => void) => onReplace
        ? { icon: <FaPencil />, onClick: onReplace, label: 'Replace card', placement: 'left' as const }
        : move && !move.movingCardId
            ? { icon: <FaArrowsUpDownLeftRight />, onClick: () => move.start(cardId), label: 'Move player', placement: 'left' as const }
            : undefined;

    // Rotation stays slot-precise (SP1..SPn). Bench and bullpen are free-form: sorted by card
    // points descending, with a fixed number of rows (filled cards + trailing empty "add"
    // placeholders) — `rosterData.draftSlots` while editing, else just the filled count.
    const byPointsDesc = <T extends { card_id: string }>(a: T, b: T) => pts(b.card_id) - pts(a.card_id);
    const benchSlots    = (rosterData?.roster ?? []).filter(s => s.roster_position.toUpperCase() === 'BE').slice().sort(byPointsDesc);
    const rotByRole     = Object.fromEntries((rosterData?.rotation ?? []).filter(r => (ROTATION_ROLES as readonly string[]).includes(r.role)).map(r => [r.role, r]));
    const bullpenSlots  = orderedBullpen(rosterData?.roster ?? [], rosterData?.bullpenOrderCustom, pts);

    const isRoleActive = (role: string) => !!activeRole && (
        role === activeRole
        || (activeRole === 'RP' && role === `RP${bullpenSlots.length + 1}`)
        || (activeRole === 'BE' && role === `BE${benchSlots.length + 1}`)
    );

    const benchRowCount   = rosterData ? (rosterData.draftSlots?.bench   ?? benchSlots.length)   : 0;
    const bullpenRowCount = rosterData ? (rosterData.draftSlots?.bullpen ?? bullpenSlots.length) : 0;

    // With no DH filled, the Default lineup carries a synthetic 9th "batting" slot
    // (field_position: 'SP') for the starting pitcher himself. He's already counted under
    // Rotation, so exclude that slot here to avoid double-counting his points/slot-count.
    const positionPlayerSlots = lineup.slots.filter(s => s.field_position !== 'SP');
    const lineupPts = positionPlayerSlots.reduce((sum, slot) => sum + slotCost(slot.card_id, slot.field_position), 0);
    const benchPts    = benchSlots.reduce((sum, s) => sum + slotCost(s.card_id, 'BE'), 0);
    const rotationPts = (ROTATION_ROLES as readonly string[]).reduce((sum, role) => { const r = rotByRole[role]; return r ? sum + slotCost(r.card_id, role) : sum; }, 0);
    const bullpenPts  = bullpenSlots.reduce((sum, r) => sum + slotCost(r.card_id, 'RP'), 0);
    const totalPts    = lineupPts + benchPts + rotationPts + bullpenPts;

    // ---- KPI computations ----

    const filledLineupCards = positionPlayerSlots
        .map(s => cardMap[s.card_id])
        .filter((c): c is CardDatabaseRecord => !!c);
    const lineupKpis = buildLineupKpis(filledLineupCards, lineupPts, totalDefIF, totalDefOF);

    const filledBenchCards = benchSlots
        .map(s => cardMap[s.card_id])
        .filter((c): c is CardDatabaseRecord => !!c);
    const benchKpis = buildBenchKpis(filledBenchCards, rosterData?.benchPtsMultiplier ?? 1);

    const filledRotCards = (ROTATION_ROLES as readonly string[])
        .slice(0, rosterData?.maxRotation)
        .map(role => rotByRole[role])
        .filter(Boolean)
        .map(r => cardMap[r!.card_id])
        .filter((c): c is CardDatabaseRecord => !!c);
    const rotationKpis = buildPitcherKpis(filledRotCards, rotationPts);

    const filledBullCards = bullpenSlots
        .map(r => cardMap[r.card_id])
        .filter((c): c is CardDatabaseRecord => !!c);
    const bullpenKpis = buildPitcherKpis(filledBullCards, bullpenPts);

    // A single generic section shape drives all three groups. Rotation keys off its real role
    // slots; bench/bullpen key off a synthetic index (label is always the generic 'BE' / 'RP').
    const genericRoles = (n: number, prefix: string) => Array.from({ length: n }, (_, i) => `${prefix}${i + 1}`);

    const sections = rosterData ? [
        {
            label: 'Rotation', total: rotationPts, maxPlayers: rosterData.maxRotation, slotPosition: (role: string) => role,
            roles: [...ROTATION_ROLES].slice(0, rosterData?.maxRotation) as string[],
            placeholderLabel: undefined as string | undefined,
            kpis: rotationKpis,
            getCard:    (role: string) => { const r = rotByRole[role]; return r ? cardMap[r.card_id] : null; },
            hasAssignment: (role: string) => !!rotByRole[role],
            movePosition: (role: string) => role,
            occupantId: (role: string) => rotByRole[role]?.card_id ?? null,
            onItemClick: onRoleClick && !readOnly ? (role: string) => onRoleClick(role, rotByRole[role] ?? null) : undefined,
        },
        {
            label: 'Bullpen', total: bullpenPts, slotPosition: () => 'RP',
            roles: genericRoles(bullpenRowCount, 'RP'),
            placeholderLabel: 'RP',
            kpis: bullpenKpis,
            getCard:    (role: string) => { const r = bullpenSlots[Number(role.slice(2)) - 1]; return r ? cardMap[r.card_id] : null; },
            hasAssignment: (role: string) => !!bullpenSlots[Number(role.slice(2)) - 1],
            movePosition: () => 'RP',
            occupantId: (role: string) => bullpenSlots[Number(role.slice(2)) - 1]?.card_id ?? null,
            onItemClick: onBullpenClick && !readOnly ? (role: string) => onBullpenClick(bullpenSlots[Number(role.slice(2)) - 1] ?? null) : undefined,
        },
        {
            label: 'Bench',
            total: benchPts,
            slotPosition: () => 'BE',
            roles: genericRoles(benchRowCount, 'BE'),
            placeholderLabel: 'BE',
            kpis: benchKpis,
            getCard:    (role: string) => { const s = benchSlots[Number(role.slice(2)) - 1]; return s ? cardMap[s.card_id] : null; },
            hasAssignment: (role: string) => !!benchSlots[Number(role.slice(2)) - 1],
            movePosition: () => 'BE',
            occupantId: (role: string) => benchSlots[Number(role.slice(2)) - 1]?.card_id ?? null,
            onItemClick: onBenchClick && !readOnly ? (role: string) => onBenchClick(benchSlots[Number(role.slice(2)) - 1] ?? null) : undefined,
        },
    ] : [];

    const field = (
        <>
        {!isSide && (
            <SectionHeader
                variant="overlay"
                label={headerLabel}
                filledCount={positionPlayerSlots.length}
                maxPlayers={positions.length}
                total={showDefenseSummary ? lineupPts : 0}
                kpis={showDefenseSummary ? lineupKpis : undefined}
            />
        )}
        {/* The art overflows the field box sideways (its fan fades out), so clip it to the view */}
        <div className="relative w-full px-1 overflow-x-clip" style={{ paddingTop: FIELD_PADDING_TOP, paddingBottom: FIELD_PADDING_BOTTOM }}>
        <div className="relative aspect-703/369 w-full">
            <FieldArt />

            {showDefenseSummary && (
                <div
                    className="absolute -translate-x-1/2 grid grid-cols-[auto_auto] items-center gap-x-2 gap-y-1.5 px-2.5 py-1 border border-(--divider) rounded-card bg-primary pointer-events-none select-none"
                    style={{ top: '76%', left: '14%' }}
                >
                    {([
                        { label: 'TOTAL OF', value: totalDefOF, color: colorDefOF },
                        { label: 'TOTAL IF', value: totalDefIF, color: colorDefIF },
                        { label: 'CA ARM',   value: armC,       color: colorArmC },
                    ] as const).map(({ label, value, color }) => (
                        <Fragment key={label}>
                            <span className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>{label}</span>
                            <span className={`text-xs font-bold text-right ${color}`}>
                                {
                                    value === null ?
                                        '-'
                                     : (
                                        value > 0 ? `+${value}`
                                        : value
                                    )
                                }
                            </span>
                        </Fragment>
                    ))}
                </div>
            )}

            {positions.map(pos => {
                // UT normally reuses DH's spot, but shifts left when both are shown together (e.g. Silver Slugger) to avoid overlapping
                const [left, top] = pos === 'UT' && positions.includes('DH')
                    ? UT_BESIDE_DH
                    : (POSITION_COORDS[pos] ?? [50, 50]);
                const slot = slotByPosition[pos] ?? null;
                const card = slot ? cardMap[slot.card_id] : null;
                const isActive = activePosition === pos;
                const isPeerHovered = !isActive && !!card && rosterCardId(card) === hoveredCardId;
                const moveState = moveStateFor(pos, slot?.card_id ?? null);

                return (
                    <div
                        key={pos}
                        data-slot={pos}
                        className={`absolute transition-all duration-200 ${isActive ? 'z-10' : ''}`}
                        style={{
                            left: `${left}%`,
                            top: `${top}%`,
                            transform: 'translate(-50%, -50%)',
                            width: '25%',
                            minWidth: 70,
                        }}
                        onClick={e => e.stopPropagation()}
                        onMouseEnter={card ? () => onCardHover?.(rosterCardId(card)) : undefined}
                        onMouseLeave={() => onCardHover?.(null)}
                    >
                        <div className={`relative isolate transition-opacity ${isActive ? 'rounded-control ring-2 ring-(--card-edge) animate-pulse' : moveSlotClass(moveState, 'field')}`}>
                            {card && <FieldGround />}
                            {card ? (
                                <CardItemCompactFromCardDatabaseRecord
                                    card={card}
                                    className={`${isPeerHovered ? 'scale-[1.05]' : 'hover:scale-[1.05]'} active:scale-[0.975] transition-transform`}
                                    fieldPosition={pos}
                                    ptsCost={slotCost(rosterCardId(card), pos)}
                                    detailStat1Category={detailStat1Category}
                                    statBadge={statBadgeMap?.[rosterCardId(card)]}
                                    onClick={move?.movingCardId
                                        ? moveState.onClick ?? (() => {})
                                        : () => openDetail(card, emptySlotsOnly ? undefined : () => onSlotClick(pos, slot))}
                                    isSelected={isActive || moveState.isMoving}
                                    actionButton={cardAction(rosterCardId(card), !readOnly && !emptySlotsOnly ? () => onSlotClick(pos, slot) : undefined)}
                                />
                            ) : slot && isLoadingCards ? (
                                <PositionSlotLoadingPlaceholder position={pos} />
                            ) : (
                                <>
                                    <PositionSlotPlaceholder
                                        position={pos}
                                        isActive={isActive || moveState.isTarget}
                                        onClick={move?.movingCardId ? moveState.onClick : readOnly ? undefined : () => onSlotClick(pos, null)}
                                    />
                                    {slot && (
                                        <CardNotFoundOverlay
                                            variant="field"
                                            playerName={notFoundLabels?.[slot.card_id]?.name}
                                            playerId={notFoundLabels?.[slot.card_id]?.playerId}
                                        />
                                    )}
                                </>
                            )}
                            {pendingPositions?.has(pos) && <SlotSavingOverlay variant="field" />}
                        </div>
                    </div>
                );
            })}
        </div>
        </div>
        </>
    );

    const sectionList = sections.map(({ label, roles, total, kpis, getCard, hasAssignment, onItemClick, maxPlayers, slotPosition, placeholderLabel, movePosition, occupantId }) => {
        const filledCount = roles.filter(r => getCard(r)).length;
        const onReplace = emptySlotsOnly ? undefined : onItemClick;
        return (
            <div key={label} className="border-t border-(--divider)" onClick={onItemClick ? e => e.stopPropagation() : undefined}>
                <SectionHeader variant="overlay" label={label} filledCount={filledCount} maxPlayers={maxPlayers} total={total} kpis={isSide ? undefined : kpis} />
                <div className={`grid ${isSide ? 'grid-cols-1 px-2' : 'grid-cols-2 px-3'} gap-1.5 pb-3`}>
                    {roles.map(role => {
                        const card = getCard(role);
                        const isPeerHovered = !!card && rosterCardId(card) === hoveredCardId;
                        const isPending = !card && hasAssignment(role) && isLoadingCards;
                        const isNotFound = !card && hasAssignment(role) && !isLoadingCards;
                        // Bench/bullpen key off a synthetic 'BE1'/'RP1' index, so only real
                        // rotation roles ('SP1'…) ever match a pending pick here.
                        const isSaving = !!pendingPositions?.has(role);
                        const moveState = moveStateFor(movePosition(role), occupantId(role));
                        return (
                            <div
                                key={role}
                                className={`relative transition-opacity ${moveSlotClass(moveState)}`}
                                data-slot={role}
                                data-empty={card || hasAssignment(role) ? undefined : ''}
                            >
                                {card ? (
                                    <div
                                        onMouseEnter={() => onCardHover?.(rosterCardId(card))}
                                        onMouseLeave={() => onCardHover?.(null)}
                                    >
                                        <CardItemCompactFromCardDatabaseRecord
                                            card={card}
                                            className={`${isPeerHovered ? 'scale-[1.025]' : 'hover:scale-[1.025]'} active:scale-[0.975] transition-transform`}
                                            ptsCost={slotCost(rosterCardId(card), slotPosition(role))}
                                            statBadge={statBadgeMap?.[rosterCardId(card)]}
                                            isSelected={moveState.isMoving}
                                            onClick={move?.movingCardId
                                                ? moveState.onClick ?? (() => {})
                                                : () => openDetail(card, onReplace ? () => onReplace(role) : undefined)}
                                            actionButton={cardAction(rosterCardId(card), onReplace ? () => onReplace(role) : undefined)}
                                        />
                                    </div>
                                ) : isPending ? (
                                    <SlotLoadingPlaceholder />
                                ) : (
                                    <>
                                        <PositionSlotPlaceholder
                                            position={placeholderLabel ?? role}
                                            onClick={move?.movingCardId ? moveState.onClick : onItemClick ? () => onItemClick(role) : undefined}
                                            isActive={isPeerHovered || isRoleActive(role) || moveState.isTarget}
                                        />
                                        {isNotFound && <CardNotFoundOverlay variant="row" />}
                                    </>
                                )}
                                {isSaving && <SlotSavingOverlay variant="row" />}
                            </div>
                        );
                    })}
                </div>
            </div>
        );
    });

    return (
        <div ref={rootRef} className="flex flex-col @container">
            {showTotalPoints && (
                <div className="flex items-center justify-center gap-2 p-1">
                    <span className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>Total Points</span>
                    <span className="font-display-upright text-[17px] leading-none tabular-nums text-(--text-primary)">{totalPts}</span>
                </div>
            )}
            {isSide ? (
                <div className="flex">
                    <div className="flex-1 min-w-0">{field}</div>
                    {/* The column takes the field's height and scrolls inside it */}
                    <div className="relative w-[28%] shrink-0">
                        <div className="absolute inset-0 overflow-y-auto scrollbar-hide">{sectionList}</div>
                    </div>
                </div>
            ) : (
                <>
                    {field}
                    {sectionList}
                    {/* Room to scroll past a roster's last rows. A showcase of just the field has none */}
                    {rosterData && <div className="h-48" />}
                </>
            )}

            <div className={detailCard ? '' : 'hidden pointer-events-none'}>
                <Modal onClose={() => setDetailCard(null)} isVisible={!!detailCard} size='xl'>
                    <CardDetail
                        {...detailProps}
                        context="roster"
                        simStats={detailCard ? simStatsMap?.[rosterCardId(detailCard.card)] : undefined}
                        tooltip={detailCard && simStatsMap?.[rosterCardId(detailCard.card)] ? simStatsTooltip : undefined}
                    />
                </Modal>
            </div>
        </div>
    );
}


type PlaceholderProps = {
    position: string;
    onClick?: () => void;
    isActive?: boolean;
};

function PositionSlotPlaceholder({ position, onClick, isActive }: PlaceholderProps) {
    return (
        <button
            type="button"
            onClick={onClick}
            className={`
                w-full flex items-center justify-between gap-1
                rounded-control px-2 h-12 @[340px]:h-16
                border-2 border-dashed
                ${isActive
                    ? 'border-(--card-edge) bg-black/30'
                    : 'border-white/30 bg-black/20 hover:bg-black/30 hover:border-white/50'
                }
                ${onClick ? 'cursor-pointer' : 'cursor-default'}
                transition-colors
            `}
        >
            <span className={`text-[11px] font-bold ${isActive ? 'text-(--card-edge)' : 'text-white/70'}`}>{position}</span>
            {onClick && <FaPlus className={`text-[9px] shrink-0 ${isActive ? 'text-(--card-edge)' : 'text-white/50'}`} />}
        </button>
    );
}

const LoadingDots = ({ dotClassName }: { dotClassName: string }) => (
    <span className="flex items-center gap-1 shrink-0">
        <span className={`w-1 h-1 rounded-full animate-bounce ${dotClassName}`} style={{ animationDelay: '0ms' }} />
        <span className={`w-1 h-1 rounded-full animate-bounce ${dotClassName}`} style={{ animationDelay: '150ms' }} />
        <span className={`w-1 h-1 rounded-full animate-bounce ${dotClassName}`} style={{ animationDelay: '300ms' }} />
    </span>
);

function PositionSlotLoadingPlaceholder({ position }: { position: string }) {
    return (
        <div className="w-full flex items-center justify-between gap-1 rounded-card px-2 h-12 border-2 border-dashed border-white/30 bg-black/20">
            <span className="text-[11px] font-bold text-white/70">{position}</span>
            <LoadingDots dotClassName="bg-white/60" />
        </div>
    );
}

function SlotLoadingPlaceholder() {
    return (
        <div className="flex items-center justify-center h-9 rounded-card border border-dashed border-(--divider)">
            <LoadingDots dotClassName="bg-(--text-tertiary)" />
        </div>
    );
}
