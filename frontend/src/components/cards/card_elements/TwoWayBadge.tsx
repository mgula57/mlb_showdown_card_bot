import { Plate, type PlateSize } from '../../shared/Plate';
import { FaArrowRightArrowLeft } from 'react-icons/fa6';
import TwoWayIcon from './TwoWayIcon';

const TITLE = 'Two-way player: one card that hits and pitches';

/**
 * The two-way player (TWP) mark. Shown wherever a card carries both a hitting and a pitching side.
 * Default is a navy plate with the `TwoWayIcon` and "TWP"; `iconOnly` drops the plate and text for
 * tight rows, leaving just the icon in the primary text color.
 */
export function TwoWayBadge({ size = 'sm', iconOnly = false, className = '' }: { size?: PlateSize; iconOnly?: boolean; className?: string }) {
    if (iconOnly) {
        return (
            <span title={TITLE} className={`inline-flex shrink-0 items-center text-primary ${className}`}>
                <FaArrowRightArrowLeft className="w-3.5 h-3.5" aria-hidden />
                <span className="sr-only">Two-way</span>
            </span>
        );
    }
    return (
        <Plate variant="navy" size={size} className={`shrink-0 ${className}`} title={TITLE}>
            <TwoWayIcon className="inline-block w-[1.1em] h-[1.1em]" aria-hidden />
            <span>TWP</span>
        </Plate>
    );
}

export default TwoWayBadge;
