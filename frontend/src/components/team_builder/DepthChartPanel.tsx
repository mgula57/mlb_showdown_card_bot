import { useState } from 'react';
import type { Team, LineupSlot, PitcherAssignment, TeamRosterSlot, TeamUpdatePayload } from '../../api/userTeams';
import { ROTATION_ROLES } from '../../api/userTeams';
import type { CardDatabaseRecord } from '../../api/card_db/cardDatabase';
import { CardItemFromCardDatabaseRecord, CardItemSkeleton } from '../cards/CardItem';
import { FaPlus, FaPencil, FaChevronUp, FaChevronDown, FaArrowsUpDownLeftRight } from 'react-icons/fa6';
import { fieldingAtPosition, OF_POSITIONS, IF_POSITIONS } from '../shared/DefenseUtils';
import { useRosterCardDetail } from '../cards/useReleaseCardDetail';
import { rosterCardId, effectiveBenchBullpenMinimums, benchBullpenSlotCounts, twoWayPtsMultipliers, orderedBullpen, withBullpenOrder, withToggledCloser } from '../../domain/roster';
import { buildLineupKpis, buildBenchKpis, buildPitcherKpis } from './TeamKpiUtils';
import { rosterSlotCost, sidePoints, twoWayCardCost, type TwoWayDiscountSetting } from '../../domain/twoWay';
import { Modal } from '../shared/Modal';
import { SectionHeader } from '../shared/SectionHeader';
import { CardDetail } from '../cards/CardDetail';
import { SlotSavingOverlay } from './SlotSavingOverlay';
import { type RosterMoveControls, type RosterMoveSlotState, moveSlotClass } from '../../hooks/useRosterMove';

const FIELD_POSITIONS = ['C', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF', 'DH'] as const;

/** The slice of a `Team` the depth chart reads - lets a league draft roster render here too. */
export type DepthChartTeam = Pick<Team, 'roster' | 'lineups' | 'rotation' | 'num_starters' | 'roster_size' | 'min_bench' | 'min_bullpen' | 'bench_pts_multiplier' | 'bullpen_order_custom'> & TwoWayDiscountSetting & {
    /** Discount for a two-way player's pitching card (`teamTwoWayPtsMultiplier`); unset = none. */
    two_way_pts_multiplier?: number;
};

type DepthChartPanelProps = {
    team: DepthChartTeam;
    cardMap: Record<string, CardDatabaseRecord | null>;
    onSlotClick: (position: string, slot: LineupSlot | null) => void;
    onRoleClick: (role: string, current: PitcherAssignment | null) => void;
    /** Bullpen is free-form: `current` is the arm being replaced, or null to add a new one. */
    onBullpenClick: (current: PitcherAssignment | null) => void;
    /** Bench is free-form: `current` is the row being replaced, or null to add a new one. */
    onBenchClick: (current: TeamRosterSlot | null) => void;
    /** Called when a rotation or bullpen edit changes the roster. Partial update merged into the team. */
    onReorder?: (updates: Pick<TeamUpdatePayload, 'roster' | 'rotation' | 'bullpen_order_custom'>) => void;
    readOnly?: boolean;
    /** Keeps the editable layout (empty rows, reorder) but turns off picking a slot to fill or
     *  replace — no "+", no pencil, no Draft in the card modal. Used while Guided Draft picks
     *  the slot for each round. */
    slotPickingDisabled?: boolean;
    /** Only empty slots can be clicked to fill - filled rows get no "Replace" action (a league
     *  draft, where picks are final). */
    emptySlotsOnly?: boolean;
    activePosition?: string | null;
    activeRole?: string | null;
    hoveredCardId?: string | null;
    onCardHover?: (cardId: string | null) => void;
    /** True while cardMap entries are still being fetched — shows a skeleton for filled-but-unresolved slots */
    isLoadingCards?: boolean;
    /** Field positions / rotation roles whose draft pick just landed but whose lineup/rotation
     *  the server hasn't re-derived yet — the row gets a spinner overlay until the save lands. */
    pendingPositions?: ReadonlySet<string>;
    /** Lets filled rows be moved to another spot (`useRosterMove`). Its Move button takes the
     *  row's action slot when there's no Replace. */
    move?: RosterMoveControls;
};

function PositionRow({
    label,
    card,
    isPending,
    isSaving,
    onClick,
    onDetailClick,
    readOnly,
    pickDisabled,
    replaceDisabled = false,
    isActive,
    isPeerHovered,
    onMouseEnter,
    onMouseLeave,
    ptsCost,
    onMoveUp,
    onMoveDown,
    moveState,
    onStartMove,
    onLabelClick,
    labelTitle,
    isLabelHighlighted,
}: {
    label: string;
    card: CardDatabaseRecord | null | undefined;
    isPending?: boolean;
    /** A just-picked slot whose lineup/rotation reflection is still saving — overlays a spinner. */
    isSaving?: boolean;
    onClick: () => void;
    onDetailClick?: () => void;
    readOnly: boolean;
    /** No filling/replacing this slot — `readOnly`, or slot picking turned off. */
    pickDisabled: boolean;
    /** Filled slots can't be replaced (no pencil); empty ones can still be filled. */
    replaceDisabled?: boolean;
    isActive?: boolean;
    isPeerHovered?: boolean;
    onMouseEnter?: () => void;
    onMouseLeave?: () => void;
    /** What the tile's headline points cost the team (see `CardItem`'s `cardPtsCost`) */
    ptsCost?: number;
    onMoveUp?: () => void;
    onMoveDown?: () => void;
    /** Set while a roster move is underway (`RosterMoveControls.slotState`). */
    moveState?: RosterMoveSlotState;
    /** Picks this row's player up to move - offered when the row has no Replace. */
    onStartMove?: () => void;
    /** Turns the row's label into a toggle, e.g. a reliever's RP/CL role. */
    onLabelClick?: () => void;
    labelTitle?: string;
    isLabelHighlighted?: boolean;
}) {
    const isMoveUnderway = !!moveState && (moveState.isMoving || moveState.isTarget || moveState.isDimmed);
    const isHighlighted = isActive || !!moveState?.isMoving;
    const canReplace = !pickDisabled && !replaceDisabled;
    if (!card && isPending && !isSaving) {
        return (
            <div className="flex items-center gap-3 min-h-9 shrink-0">
                <span className="text-[11px] font-bold w-6 shrink-0 text-right text-(--text-tertiary)">{label}</span>
                <CardItemSkeleton className="flex-1 min-w-0" />
            </div>
        );
    }

    return (
        <div
            className={`
                relative flex items-center gap-3 min-h-9 rounded-card shrink-0
                transition-all duration-200
                ${isHighlighted ? 'ring-2 ring-(--showdown-blue) animate-pulse px-1 -mx-1' : moveState ? moveSlotClass(moveState) : ''}`}
                onClick={e => e.stopPropagation()}
                onMouseEnter={onMouseEnter}
                onMouseLeave={onMouseLeave}
            >
            {onLabelClick && !readOnly && card ? (
                <button
                    type="button"
                    onClick={onLabelClick}
                    aria-pressed={!!isLabelHighlighted}
                    aria-label={labelTitle}
                    title={labelTitle}
                    className={`text-[11px] font-bold w-5 shrink-0 text-right cursor-pointer hover:underline ${isLabelHighlighted ? 'text-(--showdown-blue)' : 'text-(--text-tertiary)'}`}
                >
                    {label}
                </button>
            ) : (
                <span className={`text-[11px] font-bold w-5 shrink-0 text-right ${isHighlighted || moveState?.isTarget || isLabelHighlighted ? 'text-(--showdown-blue)' : 'text-(--text-tertiary)'}`}>{label}</span>
            )}
            {card ? (
                <div className={`flex-1 min-w-0 transition-transform ${isPeerHovered ? 'scale-[1.02]' : 'hover:scale-[1.02]'} active:scale-[0.98]`}>
                    <CardItemFromCardDatabaseRecord
                        card={card}
                        isSelected={isHighlighted}
                        onClick={isMoveUnderway ? moveState?.onClick ?? (() => {}) : onDetailClick}
                        cardPtsCost={ptsCost}
                        actionButton={canReplace ? {
                            icon: <FaPencil className="w-2.5 h-2.5" />,
                            onClick,
                            label: 'Replace card',
                        } : onStartMove && !isMoveUnderway ? {
                            icon: <FaArrowsUpDownLeftRight className="w-2.5 h-2.5" />,
                            onClick: onStartMove,
                            label: 'Move player',
                        } : undefined}
                    />
                </div>
            ) : (
                <button
                    type="button"
                    onClick={isMoveUnderway ? moveState?.onClick : onClick}
                    // Mid-move the row fades as a whole (not as a disabled button) when it isn't a target
                    disabled={isMoveUnderway ? false : pickDisabled}
                    className={`flex-1 flex items-center gap-1.5 px-3 h-18 rounded-control border border-dashed
                        text-[11px] disabled:pointer-events-none disabled:opacity-40 transition-colors
                        ${isActive || moveState?.isTarget
                            ? 'border-(--showdown-blue) text-(--showdown-blue)'
                            : 'border-(--divider) text-(--text-tertiary) hover:border-(--rule-strong) hover:text-(--text-secondary)'
                        }`}
                >
                    {!(isMoveUnderway ? !moveState?.onClick : pickDisabled) && <FaPlus className="text-[9px]" />}
                    <span>Empty</span>
                </button>
            )}
            {/* Reorder controls (rotation / bullpen only) */}
            {(onMoveUp || onMoveDown) && !readOnly && card && (
                <div className="flex flex-col shrink-0">
                    <button type="button" onClick={onMoveUp} disabled={!onMoveUp}
                        className="text-(--text-tertiary) hover:text-(--text-secondary) disabled:opacity-20 cursor-pointer">
                        <FaChevronUp className="text-[8px]" />
                    </button>
                    <button type="button" onClick={onMoveDown} disabled={!onMoveDown}
                        className="text-(--text-tertiary) hover:text-(--text-secondary) disabled:opacity-20 cursor-pointer">
                        <FaChevronDown className="text-[8px]" />
                    </button>
                </div>
            )}
            {isSaving && <SlotSavingOverlay variant="row" />}
        </div>
    );
}

export function DepthChartPanel({
    team,
    cardMap,
    onSlotClick,
    onRoleClick,
    onBullpenClick,
    onBenchClick,
    onReorder,
    readOnly = false,
    slotPickingDisabled = false,
    emptySlotsOnly = false,
    activePosition,
    activeRole,
    hoveredCardId,
    onCardHover,
    isLoadingCards,
    pendingPositions,
    move,
}: DepthChartPanelProps) {
    /** Move wiring for one row: its slot's state mid-move, and the button that starts one. */
    const moveProps = (position: string, occupantId: string | null) => move ? {
        moveState: move.slotState(position, occupantId),
        onStartMove: occupantId ? () => move.start(occupantId) : undefined,
    } : {};
    // `onDraft` runs the same handler as the row's inline action button (opens the slot-fill
    // flow) — surfaced as a "Draft" button inside the CardDetail modal while editing.
    const [detailCard, setDetailCard] = useState<{ card: CardDatabaseRecord; onDraft?: () => void } | null>(null);
    const detailProps = useRosterCardDetail(detailCard?.card);
    const pickDisabled = readOnly || slotPickingDisabled;
    const openDetail = (card: CardDatabaseRecord, draft: () => void) =>
        setDetailCard({ card, onDraft: pickDisabled || emptySlotsOnly ? undefined : draft });

    const lineup = team.lineups[0] ?? { name: 'Default', index: 0, slots: [] };
    const slotByPos = Object.fromEntries(lineup.slots.map(s => [s.field_position, s]));
    const roleByKey = Object.fromEntries(team.rotation.map(r => [r.role, r]));

    const ACTIVE_ROTATION_ROLES = ROTATION_ROLES.slice(0, team.num_starters ?? 5);

    // Bench and bullpen are free-form, with a fixed number of rows (filled cards + trailing empty
    // "add" placeholders). The bench sorts by card points; the bullpen does too until the owner
    // orders it. The placeholder count comes from `benchBullpenSlotCounts` while editing; a
    // read-only view just shows the filled rows.
    const pts = (cardId: string) => cardMap[cardId]?.points ?? 0;
    // League rule: a two-way player's pitching card at a discount while his hitting card is also rostered
    const twoWayMultiplier = twoWayPtsMultipliers(team.roster.map(slot => slot.card_id), cardMap, team.two_way_pts_multiplier);
    // What a slot costs the team (bench multiplier, two-way discount); section totals sum it
    const slotCost = (cardId: string, rosterPosition: string) =>
        Math.round(rosterSlotCost(team, { card_id: cardId, roster_position: rosterPosition }, pts(cardId)) * twoWayMultiplier(cardId));
    // A row's tile headlines a two-way card's total (both its slots), so it shows the whole card's cost
    const tileCost = (card: CardDatabaseRecord, rosterPosition: string) => card.is_two_way_card
        ? Math.round(twoWayCardCost(team, sidePoints(card) + (card.two_way?.points ?? 0)))
        : slotCost(rosterCardId(card), rosterPosition);
    const byPointsDesc = <T extends { card_id: string }>(a: T, b: T) => pts(b.card_id) - pts(a.card_id);
    const { bench: benchTarget, bullpen: bullpenTarget } = effectiveBenchBullpenMinimums(team);
    const benchSlots   = team.roster.filter(s => s.roster_position.toUpperCase() === 'BE').slice().sort(byPointsDesc);
    const bullpenSlots = orderedBullpen(team.roster, team.bullpen_order_custom, pts);
    // The closer stays pinned on top, so the reorderable rows start below it.
    const firstMovableBullpenRow = bullpenSlots[0]?.role === 'CL' ? 1 : 0;

    const filledStarters = ACTIVE_ROTATION_ROLES.filter(role => roleByKey[role]).length;
    const draftRows = readOnly ? null : benchBullpenSlotCounts({
        rosterSize: team.roster_size,
        rosterCount: team.roster.length,
        lineup: { filled: lineup.slots.length, target: 9 },
        rotation: { filled: filledStarters, target: team.num_starters ?? 5 },
        bench: { filled: benchSlots.length, target: benchTarget },
        bullpen: { filled: bullpenSlots.length, target: bullpenTarget },
        benchMin: team.min_bench,
        bullpenMin: team.min_bullpen,
    });
    const benchRowCount   = draftRows ? draftRows.bench   : benchSlots.length;
    const bullpenRowCount  = draftRows ? draftRows.bullpen : bullpenSlots.length;

    // -------------------------------------------------------------------------
    // Reorder helpers (rotation and bullpen — bench order is always by points)
    // -------------------------------------------------------------------------

    function swapRotation(roleA: string, roleB: string) {
        if (!onReorder) return;
        // Swap the roster_position values of the two SP slots.
        const roster = team.roster.map(s => {
            if (s.roster_position === roleA) return { ...s, roster_position: roleB };
            if (s.roster_position === roleB) return { ...s, roster_position: roleA };
            return s;
        });
        onReorder({ roster });
    }

    function swapBullpen(rowA: number, rowB: number) {
        if (!onReorder) return;
        const cardIds = bullpenSlots.map(slot => slot.card_id);
        [cardIds[rowA], cardIds[rowB]] = [cardIds[rowB], cardIds[rowA]];
        onReorder({ roster: withBullpenOrder(team.roster, cardIds), bullpen_order_custom: true });
    }

    // Defense totals for lineup KPIs
    const totalDefOF = OF_POSITIONS.reduce((sum, pos) => {
        const slot = slotByPos[pos];
        const card = slot ? cardMap[slot.card_id] : null;
        return sum + (fieldingAtPosition(card?.positions_and_defense, pos) ?? 0);
    }, 0);
    const totalDefIF = IF_POSITIONS.reduce((sum, pos) => {
        const slot = slotByPos[pos];
        const card = slot ? cardMap[slot.card_id] : null;
        return sum + (fieldingAtPosition(card?.positions_and_defense, pos) ?? 0);
    }, 0);

    // Filled card lists for KPI builders
    const filledLineupCards = lineup.slots
        .map(s => cardMap[s.card_id])
        .filter((c): c is CardDatabaseRecord => !!c);
    const filledBenchCards = benchSlots
        .map(s => cardMap[s.card_id])
        .filter((c): c is CardDatabaseRecord => !!c);
    const filledRotCards = ACTIVE_ROTATION_ROLES
        .map(role => roleByKey[role])
        .filter(Boolean)
        .map(r => cardMap[r!.card_id])
        .filter((c): c is CardDatabaseRecord => !!c);
    const filledBullCards = bullpenSlots
        .map(r => cardMap[r.card_id])
        .filter((c): c is CardDatabaseRecord => !!c);

    // Point totals
    const lineupPts   = lineup.slots.reduce((sum, s) => sum + (cardMap[s.card_id] ? slotCost(s.card_id, s.field_position) : 0), 0);
    const benchPts    = benchSlots.reduce((sum, s) => sum + slotCost(s.card_id, 'BE'), 0);
    const rotationPts = ACTIVE_ROTATION_ROLES.reduce((sum, role) => { const r = roleByKey[role]; return r ? sum + slotCost(r.card_id, role) : sum; }, 0);
    const bullpenPts  = bullpenSlots.reduce((sum, r) => sum + slotCost(r.card_id, 'RP'), 0);

    // KPI tiles
    const lineupKpis   = buildLineupKpis(filledLineupCards, lineupPts, totalDefIF, totalDefOF);
    const benchKpis    = buildBenchKpis(filledBenchCards, team.bench_pts_multiplier ?? 1);
    const rotationKpis = buildPitcherKpis(filledRotCards, rotationPts);
    const bullpenKpis  = buildPitcherKpis(filledBullCards, bullpenPts);

    return (
        <div className="@container flex flex-col h-full min-h-0 px-4 scrollbar-hide">
            <div className="flex flex-col @field-split:flex-row flex-1 min-h-0 gap-4">
                {/* Column 1: Position Players + Bench */}
                <div className="flex flex-col gap-1.5 scrollbar-hide @field-split:flex-1 @field-split:min-w-0 @field-split:min-h-0 @field-split:overflow-y-auto @field-split:pr-4 @field-split:border-r @field-split:border-(--divider)">
                    <div className="shrink-0"><SectionHeader label="Starting Lineup" filledCount={filledLineupCards.length} total={lineupPts} kpis={lineupKpis} /></div>
                    {FIELD_POSITIONS.map(pos => {
                        const slot = slotByPos[pos] ?? null;
                        const card = slot ? cardMap[slot.card_id] : null;
                        return (
                            <PositionRow
                                key={pos}
                                label={pos}
                                card={card}
                                ptsCost={card ? tileCost(card, pos) : undefined}
                                isPending={!card && !!slot && isLoadingCards}
                                isSaving={pendingPositions?.has(pos)}
                                onClick={() => onSlotClick(pos, slot)}
                                onDetailClick={card ? () => openDetail(card, () => onSlotClick(pos, slot)) : undefined}
                                readOnly={readOnly}
                                pickDisabled={pickDisabled}
                                replaceDisabled={emptySlotsOnly}
                                isActive={activePosition === pos}
                                {...moveProps(pos, slot?.card_id ?? null)}
                                isPeerHovered={!!card && rosterCardId(card) === hoveredCardId}
                                onMouseEnter={card ? () => onCardHover?.(rosterCardId(card)) : undefined}
                                onMouseLeave={() => onCardHover?.(null)}
                            />
                        );
                    })}

                    <div className="shrink-0"><SectionHeader label="Bench" filledCount={filledBenchCards.length} total={benchPts} kpis={benchKpis} /></div>
                    {Array.from({ length: benchRowCount }).map((_, i) => {
                        const slot = benchSlots[i] ?? null;
                        const card = slot ? cardMap[slot.card_id] : null;
                        return (
                            <PositionRow
                                key={`bench-${i}`}
                                label="BE"
                                card={card}
                                isPending={!card && !!slot && isLoadingCards}
                                onClick={() => onBenchClick(slot)}
                                onDetailClick={card ? () => openDetail(card, () => onBenchClick(slot)) : undefined}
                                readOnly={readOnly}
                                pickDisabled={pickDisabled}
                                replaceDisabled={emptySlotsOnly}
                                // Bench rows are interchangeable — highlight just the next open one.
                                isActive={activeRole === 'BE' && i === benchSlots.length}
                                {...moveProps('BE', slot?.card_id ?? null)}
                                isPeerHovered={!!card && rosterCardId(card) === hoveredCardId}
                                onMouseEnter={card ? () => onCardHover?.(rosterCardId(card)) : undefined}
                                onMouseLeave={() => onCardHover?.(null)}
                                ptsCost={card ? tileCost(card, 'BE') : undefined}
                            />
                        );
                    })}
                </div>

                {/* Column 2: Rotation + Bullpen */}
                <div className="flex flex-col gap-1.5 scrollbar-hide @field-split:flex-1 @field-split:min-w-0 @field-split:min-h-0 @field-split:overflow-y-auto">
                    <div className="shrink-0"><SectionHeader label="Rotation" filledCount={filledRotCards.length} total={rotationPts} kpis={rotationKpis} /></div>
                    {ACTIVE_ROTATION_ROLES.map((role, idx) => {
                        const assignment = roleByKey[role] ?? null;
                        const card = assignment ? cardMap[assignment.card_id] : null;
                        const prevRole = idx > 0 ? ACTIVE_ROTATION_ROLES[idx - 1] : null;
                        const nextRole = idx < ACTIVE_ROTATION_ROLES.length - 1 ? ACTIVE_ROTATION_ROLES[idx + 1] : null;
                        return (
                            <PositionRow
                                key={role}
                                label={role}
                                card={card}
                                ptsCost={card ? tileCost(card, role) : undefined}
                                isPending={!card && !!assignment && isLoadingCards}
                                isSaving={pendingPositions?.has(role)}
                                onClick={() => onRoleClick(role, assignment)}
                                onDetailClick={card ? () => openDetail(card, () => onRoleClick(role, assignment)) : undefined}
                                readOnly={readOnly}
                                pickDisabled={pickDisabled}
                                replaceDisabled={emptySlotsOnly}
                                isActive={activeRole === role}
                                {...moveProps(role, assignment?.card_id ?? null)}
                                isPeerHovered={!!card && rosterCardId(card) === hoveredCardId}
                                onMouseEnter={card ? () => onCardHover?.(rosterCardId(card)) : undefined}
                                onMouseLeave={() => onCardHover?.(null)}
                                onMoveUp={onReorder && prevRole ? () => swapRotation(role, prevRole) : undefined}
                                onMoveDown={onReorder && nextRole ? () => swapRotation(role, nextRole) : undefined}
                            />
                        );
                    })}

                    <div className="shrink-0"><SectionHeader label="Bullpen" filledCount={filledBullCards.length} total={bullpenPts} kpis={bullpenKpis} /></div>
                    {Array.from({ length: bullpenRowCount }).map((_, i) => {
                        const assignment = bullpenSlots[i] ?? null;
                        const card = assignment ? cardMap[assignment.card_id] : null;
                        const isCloser = assignment?.role === 'CL';
                        const canMove = !!onReorder && !!assignment && !isCloser;
                        return (
                            <PositionRow
                                key={`bullpen-${i}`}
                                label={isCloser ? 'CL' : 'RP'}
                                card={card}
                                ptsCost={card ? tileCost(card, 'RP') : undefined}
                                isPending={!card && !!assignment && isLoadingCards}
                                onClick={() => onBullpenClick(assignment)}
                                onDetailClick={card ? () => openDetail(card, () => onBullpenClick(assignment)) : undefined}
                                readOnly={readOnly}
                                pickDisabled={pickDisabled}
                                replaceDisabled={emptySlotsOnly}
                                isActive={activeRole === 'RP' && i === bullpenSlots.length}
                                {...moveProps('RP', assignment?.card_id ?? null)}
                                isPeerHovered={!!card && rosterCardId(card) === hoveredCardId}
                                onMouseEnter={card ? () => onCardHover?.(rosterCardId(card)) : undefined}
                                onMouseLeave={() => onCardHover?.(null)}
                                onMoveUp={canMove && i > firstMovableBullpenRow ? () => swapBullpen(i, i - 1) : undefined}
                                onMoveDown={canMove && i < bullpenSlots.length - 1 ? () => swapBullpen(i, i + 1) : undefined}
                                onLabelClick={onReorder && assignment ? () => onReorder({ roster: withToggledCloser(team.roster, assignment.card_id) }) : undefined}
                                labelTitle={isCloser ? 'Remove as closer' : 'Set as closer'}
                                isLabelHighlighted={isCloser}
                            />
                        );
                    })}

                    {/* Bottom Padding */}
                    <div className="h-24 shrink-0" />
                </div>

                
            </div>

            <div className={detailCard ? '' : 'hidden pointer-events-none'}>
                <Modal onClose={() => setDetailCard(null)} isVisible={!!detailCard}>
                    <CardDetail
                        {...detailProps}
                        context="roster"
                    />
                </Modal>
            </div>

        </div>
    );
}
