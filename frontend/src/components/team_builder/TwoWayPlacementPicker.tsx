import { choiceClass } from '../shared/choiceStyles';
import { buttonClass } from '../shared/buttonStyles';
import { CAPS_LABEL_CLASS } from '../shared/fieldStyles';
import TwoWayBadge from '../cards/card_elements/TwoWayBadge';

/** A two-way pick's two slots: the hitting side's lineup position and the pitching side's role ('RP' = bullpen) */
export type TwoWayPlacement = { hitting: string | null; pitching: string | null };

type TwoWayPlacementPickerProps = {
    /** Slots each side may take (see `twoWayPlacements`) */
    placements: { hitting: string[]; pitching: string[] };
    value: TwoWayPlacement;
    onChange: (placement: TwoWayPlacement) => void;
    /** Name of whoever holds a slot the pick would replace, if anyone */
    replacedPlayerName: (position: string) => string | null;
    currentPts: number;
    projectedPts: (placement: { hitting: string; pitching: string }) => number;
    ptsLimit: number | null;
    onConfirm: (placement: { hitting: string; pitching: string }) => void;
};

/**
 * The confirm step for drafting a two-way card: one card that fills two roster slots, so the drafter
 * picks a lineup position for its hitting side and a rotation spot (or the bullpen) for its pitching
 * side, then drafts both at once. Choices are `choiceClass` chips; a chip that would replace someone
 * says who.
 */
export function TwoWayPlacementPicker({ placements, value, onChange, replacedPlayerName, currentPts, projectedPts, ptsLimit, onConfirm }: TwoWayPlacementPickerProps) {
    // A preselected slot (the one being filled) only counts if this side can take it
    const hitting = value.hitting && placements.hitting.includes(value.hitting) ? value.hitting : null;
    const pitching = placements.pitching.length === 1 ? placements.pitching[0]
        : value.pitching && placements.pitching.includes(value.pitching) ? value.pitching : null;
    const placement = hitting && pitching ? { hitting, pitching } : null;
    const projected = placement ? projectedPts(placement) : null;
    const overLimit = projected != null && ptsLimit != null && projected > ptsLimit;
    const replaced = [hitting, pitching !== 'RP' ? pitching : null]
        .map(position => (position ? replacedPlayerName(position) : null))
        .filter((name): name is string => !!name);

    const group = (label: string, positions: string[], selected: string | null, select: (position: string) => void) => (
        <div className="flex flex-col gap-1.5">
            <div className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>{label}</div>
            <div className="flex flex-wrap gap-1.5" role="group" aria-label={label}>
                {positions.map(position => (
                    <button
                        key={position}
                        type="button"
                        aria-pressed={selected === position}
                        onClick={() => select(position)}
                        className={choiceClass(selected === position, 'sm')}
                    >
                        {position === 'RP' ? 'Bullpen' : position}
                    </button>
                ))}
            </div>
        </div>
    );

    return (
        <div className="px-4 py-3 flex flex-col gap-3">
            <div className="flex items-center gap-2 text-[12px] text-(--text-secondary)">
                <TwoWayBadge size="xs" />
                One card, two roster spots: place its hitting and pitching sides.
            </div>
            {group('Hitting', placements.hitting, hitting, position => onChange({ hitting: position, pitching }))}
            {group('Pitching', placements.pitching, pitching, position => onChange({ hitting, pitching: position }))}

            <div className="flex items-center justify-between gap-3 pt-1">
                <div className="flex flex-col gap-0.5 text-[11px] text-(--text-tertiary) min-w-0">
                    {replaced.length > 0 && <span className="truncate">Replaces {replaced.join(', ')}</span>}
                    {projected != null && (
                        <span className={`tabular-nums font-semibold ${overLimit ? 'text-(--red)' : ''}`}>
                            {currentPts} → {projected} PT.
                        </span>
                    )}
                </div>
                <button
                    type="button"
                    disabled={!placement}
                    onClick={() => placement && onConfirm(placement)}
                    className={buttonClass('primary', 'sm')}
                >
                    Draft both
                </button>
            </div>
        </div>
    );
}
