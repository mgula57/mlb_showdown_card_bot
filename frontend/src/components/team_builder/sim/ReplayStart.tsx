import { FaPlay } from 'react-icons/fa6';
import { buttonClass } from '../../shared/buttonStyles';

/** Holds a replay that opened by itself until the viewer plays it, so they don't miss it while looking elsewhere. */
export function ReplayStart({ label, onPlay }: { label: string; onPlay: () => void }) {
    return (
        // About as tall as the dice or series that replace it, so the modal doesn't jump
        <div className="flex flex-col items-center justify-center gap-3 min-h-32 text-center">
            <button type="button" onClick={onPlay} className={buttonClass('feature', 'lg')}>
                <FaPlay className="text-[16px]" /> Play
            </button>
            <span className="text-[13px] text-(--text-secondary)">{label}</span>
        </div>
    );
}
