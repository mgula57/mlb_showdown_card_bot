import { FaRobot } from 'react-icons/fa6';

/** How the server names a team the CPU runs (`_LEAGUE_SLOT_SEASON_MANAGER`). */
const CPU_MANAGER = 'CPU';

type Props = {
    /** "@username", or "CPU", which shows as a robot. Nothing shows without one. */
    manager: string | null | undefined;
    /** On a team-color fill, where the gray would clash: the fill's own text color, faded. */
    onField?: boolean;
    className?: string;
};

/** Who runs a team, quietly, beside or under it. */
export function ManagerName({ manager, onField = false, className = '' }: Props) {
    if (!manager) return null;
    const tone = `text-[11px] font-normal ${onField ? 'opacity-75' : 'text-(--text-tertiary)'}`;
    if (manager === CPU_MANAGER) {
        return (
            <span role="img" aria-label="CPU" title="CPU" className={`inline-flex shrink-0 align-[-0.1em] ${tone} ${className}`}>
                <FaRobot aria-hidden className="text-[13px]" />
            </span>
        );
    }
    return <span title={manager} className={`min-w-0 truncate ${tone} ${className}`}>{manager}</span>;
}
