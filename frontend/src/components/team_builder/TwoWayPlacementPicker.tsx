import { choiceClass } from '../shared/choiceStyles';
import { buttonClass } from '../shared/buttonStyles';
import { CAPS_LABEL_CLASS } from '../shared/fieldStyles';
import { InlineError } from '../shared/InlineError';
import TwoWayBadge from '../cards/card_elements/TwoWayBadge';
import { FaSpinner } from 'react-icons/fa6';
import { SKIP_SIDE, oneWaySide, type CompleteTwoWayPlacement, type TwoWayPlacement } from '../../domain/twoWay';

/** Bench: only for a hitter-only pick (the two-way card's hitting side always takes a lineup spot) */
const BENCH = 'BE';

const CHOICE_LABELS: Record<string, string> = { RP: 'Bullpen', [BENCH]: 'Bench', [SKIP_SIDE]: 'Skip' };

type TwoWayPlacementPickerProps = {
    /** Slots each side may take (see `twoWayPlacements`) */
    placements: { hitting: string[]; pitching: string[] };
    value: TwoWayPlacement;
    onChange: (placement: TwoWayPlacement) => void;
    /** Name of whoever holds a slot the pick would replace, if anyone */
    replacedPlayerName: (position: string) => string | null;
    currentPts: number;
    projectedPts: (placement: CompleteTwoWayPlacement) => number;
    ptsLimit: number | null;
    onConfirm: (placement: CompleteTwoWayPlacement) => void;
    /** A one-way pick is loading the player's regular card */
    isConfirming?: boolean;
    error?: string | null;
};

/**
 * The confirm step for drafting a two-way card: one card that fills two roster slots, so the drafter
 * picks a lineup position for its hitting side and a rotation spot (or the bullpen) for its pitching
 * side, then drafts both at once. Skipping a side drafts the player one way instead, as his regular
 * hitter or pitcher card (a hitter-only pick can also go to the bench). Choices are `choiceClass`
 * chips; a chip that would replace someone says who.
 */
export function TwoWayPlacementPicker({ placements, value, onChange, replacedPlayerName, currentPts, projectedPts, ptsLimit, onConfirm, isConfirming = false, error }: TwoWayPlacementPickerProps) {
    const hittingChoices = [...placements.hitting, BENCH, SKIP_SIDE];
    const pitchingChoices = [...placements.pitching, SKIP_SIDE];
    // A preselected slot (the one being filled) only counts if this side can take it
    const hitting = value.hitting && hittingChoices.includes(value.hitting) ? value.hitting : null;
    const pitching = value.pitching && pitchingChoices.includes(value.pitching) ? value.pitching
        // A lone pitching option is picked for the drafter, unless the hitter went to the bench (hitter only)
        : placements.pitching.length === 1 && hitting !== BENCH ? placements.pitching[0] : null;
    const placement = hitting && pitching && !(hitting === SKIP_SIDE && pitching === SKIP_SIDE) ? { hitting, pitching } : null;
    const draftedSide = placement ? oneWaySide(placement) : null;
    const projected = placement ? projectedPts(placement) : null;
    const overLimit = projected != null && ptsLimit != null && projected > ptsLimit;
    const replaced = [hitting, pitching]
        .map(position => (position && ![SKIP_SIDE, BENCH, 'RP'].includes(position) ? replacedPlayerName(position) : null))
        .filter((name): name is string => !!name);

    // The bench is hitter-only, so picking it skips the pitching side, and a pitching slot takes the hitter off it
    const selectHitting = (position: string) => onChange({ hitting: position, pitching: position === BENCH ? SKIP_SIDE : pitching });
    const selectPitching = (position: string) => onChange({ hitting: hitting === BENCH && position !== SKIP_SIDE ? null : hitting, pitching: position });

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
                        {CHOICE_LABELS[position] ?? position}
                    </button>
                ))}
            </div>
        </div>
    );

    return (
        <div className="px-4 py-3 flex flex-col gap-3">
            <div className="flex items-center gap-2 text-[12px] text-(--text-secondary)">
                <TwoWayBadge size="xs" />
                {draftedSide
                    ? `One way: drafts his regular ${draftedSide === 'hitting' ? 'hitter' : 'pitcher'} card.`
                    : 'One card, two roster spots. Skip a side to draft him one way.'}
            </div>
            {group('Hitting', hittingChoices, hitting, selectHitting)}
            {group('Pitching', pitchingChoices, pitching, selectPitching)}

            {error && <InlineError>{error}</InlineError>}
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
                    disabled={!placement || isConfirming}
                    onClick={() => placement && onConfirm(placement)}
                    className={buttonClass('primary', 'sm')}
                >
                    {isConfirming && <FaSpinner className="animate-spin" />}
                    {draftedSide === 'hitting' ? 'Draft hitter' : draftedSide === 'pitching' ? 'Draft pitcher' : 'Draft both'}
                </button>
            </div>
        </div>
    );
}
