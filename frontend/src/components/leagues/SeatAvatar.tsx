import { FaRobot } from 'react-icons/fa6';
import { UserAvatar } from '../shared/UserAvatar';

type SeatAvatarProps = {
    name: string;
    avatarUrl: string | null;
    isCpu: boolean;
    /** Diameter in px. */
    size: number;
};

/** Whoever holds a league seat: a manager's avatar, or a robot for a CPU team. */
export function SeatAvatar({ name, avatarUrl, isCpu, size }: SeatAvatarProps) {
    if (!isCpu) return <UserAvatar name={name} avatarUrl={avatarUrl} size={size} />;
    return (
        <span
            style={{ width: size, height: size, fontSize: Math.round(size * 0.4) }}
            className="shrink-0 rounded-full bg-(--background-tertiary) flex items-center justify-center text-(--text-secondary)"
        >
            <FaRobot />
        </span>
    );
}
