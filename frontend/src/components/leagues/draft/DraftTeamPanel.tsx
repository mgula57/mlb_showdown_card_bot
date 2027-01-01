import { useState } from 'react';
import { FaClipboardList, FaRing } from 'react-icons/fa6';
import CustomSelect from '../../shared/CustomSelect';
import { Tabs } from '../../shared/Tabs';
import { Plate } from '../../shared/Plate';
import { DepthChartPanel } from '../../team_builder/DepthChartPanel';
import { FieldView } from '../../team_builder/FieldView';
import { type PendingSlot, pendingSlotHighlight } from '../../team_builder/draftSlot';
import { RosterMoveBanner } from '../../team_builder/RosterMoveBanner';
import { type RosterMove, useRosterMove } from '../../../hooks/useRosterMove';
import type { CardDatabaseRecord } from '../../../api/card_db/cardDatabase';
import type { DraftState, LeagueSettings } from '../../../api/leagues';
import { fieldRosterData, keepsRosterFillable, teamRoster, type DraftView } from './draftView';

type Props = {
    draft: DraftState;
    view: DraftView;
    settings: LeagueSettings;
    /** Drafted cards by release card id (`useCardMap`). */
    cards: Record<string, CardDatabaseRecord | null>;
    isLoadingCards: boolean;
    /** The slot being filled on my active team, highlighted there. */
    pendingSlot: PendingSlot | null;
    /** Clicking an empty slot on my active team starts filling it. Omit to keep the roster display only. */
    onFillSlot?: (slot: PendingSlot) => void;
    /** Moves a player on a roster of mine to another spot, or swaps two. Omit to keep positions as drafted. */
    onMove?: (move: RosterMove) => Promise<void>;
    /** Side gutter for the team picker / summary rows - the field view itself runs edge to edge. */
    headerClassName?: string;
};

type RosterView = 'field' | 'depth';

/** A team's roster as drafted so far, as the team builder's field view or depth chart, with what
 *  it still needs. Follows the viewer's active team until one is picked; any team can be picked to scout. */
export function DraftTeamPanel({ draft, view, settings, cards, isLoadingCards, pendingSlot, onFillSlot, onMove, headerClassName = '' }: Props) {
    const [pickedSlotId, setPickedSlotId] = useState<string | null>(null);
    const slotId = pickedSlotId ?? view.activeSlotId;
    const [rosterView, setRosterView] = useState<RosterView>('field');
    const team = draft.teams.find(t => t.slot_id === slotId) ?? draft.teams[0];
    const roster = team ? teamRoster(draft.picks, team, settings) : null;
    const isMine = !!team && view.isMine(team.slot_id);
    const positions = roster?.depthChart.roster.map(slot => slot.roster_position) ?? [];
    const move = useRosterMove({
        roster: roster?.depthChart.roster ?? [],
        cardMap: cards,
        numStarters: settings.num_starters,
        canOpen: after => keepsRosterFillable(positions, after, settings),
        onMove: async rosterMove => { await onMove?.(rosterMove); },
    });
    if (!team || !roster) return null;
    const { depthChart } = roster;
    const lineup = depthChart.lineups[0];
    // Players on my own roster can be moved between spots; other teams are just for scouting
    const moveControls = isMine && onMove ? move : undefined;

    // My active team's empty slots can be clicked to search for a fit, like the team builder.
    // Picks are final, so a filled slot is never offered for replacing - only moved.
    const fill = team.slot_id === view.activeSlotId ? onFillSlot : undefined;
    const canFill = !!fill;
    const highlight = canFill ? pendingSlotHighlight(pendingSlot) : { activePosition: null, activeRole: null };
    const slotHandlers = {
        onSlotClick: (position: string, current: unknown) => { if (fill && !current) fill({ kind: 'field', position, current: null }); },
        onRoleClick: (role: string, current: unknown) => { if (fill && !current) fill({ kind: 'rotation', role, current: null }); },
        onBullpenClick: (current: unknown) => { if (fill && !current) fill({ kind: 'bullpen', current: null }); },
        onBenchClick: (current: unknown) => { if (fill && !current) fill({ kind: 'bench', current: null }); },
    };

    const fieldRoster = fieldRosterData(depthChart);

    return (
        <div className="flex flex-col gap-3">
            <div className={`flex items-center justify-between gap-2 ${headerClassName}`}>
                <CustomSelect
                    value={team.slot_id}
                    onChange={id => { move.cancel(); setPickedSlotId(id); }}
                    options={draft.teams.map(t => ({ value: t.slot_id, label: view.isMine(t.slot_id) ? `${t.name} (you)` : t.name }))}
                    size="sm"
                />
                {roster.required > 0 ? (
                    <Plate variant="outline" size="sm" className="shrink-0">{roster.required} more needed</Plate>
                ) : (
                    <Plate variant="success" size="sm" className="shrink-0">Required spots filled</Plate>
                )}
            </div>
            <div className={`flex items-center justify-between gap-2 ${headerClassName}`}>
                <span className="text-[11px] text-(--text-tertiary)">
                    {roster.picksMade}/{settings.roster_size} picks · {roster.points} pts{settings.pts_cap ? ` of ${settings.pts_cap}` : ''}
                </span>
                <Tabs<RosterView>
                    tabs={[
                        { id: 'field', label: 'Field', icon: <FaRing /> },
                        { id: 'depth', label: 'Depth Chart', icon: <FaClipboardList /> },
                    ]}
                    value={rosterView}
                    onChange={setRosterView}
                    size="sm"
                />
            </div>

            {moveControls && <RosterMoveBanner move={moveControls} cardMap={cards} className={headerClassName} />}

            {/* Empty rows stay visible so the open spots read at a glance; they're clickable only on my active team. */}
            {rosterView === 'field' ? (
                <FieldView
                    key={team.slot_id}
                    lineup={lineup}
                    cardMap={cards}
                    rosterData={fieldRoster}
                    isLoadingCards={isLoadingCards}
                    readOnly={!canFill}
                    emptySlotsOnly
                    move={moveControls}
                    {...highlight}
                    {...slotHandlers}
                />
            ) : (
                <DepthChartPanel
                    key={team.slot_id}
                    team={depthChart}
                    cardMap={cards}
                    isLoadingCards={isLoadingCards}
                    slotPickingDisabled={!canFill}
                    emptySlotsOnly
                    move={moveControls}
                    {...highlight}
                    {...slotHandlers}
                />
            )}
        </div>
    );
}
