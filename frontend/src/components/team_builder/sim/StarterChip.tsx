import type { SimGameStarter, SimTeamIdentity } from '../../../api/sim';
import CardIdentityCell from '../../cards/card_elements/CardIdentityCell';

/** One starting pitcher as a clickable card chip — command badge + name + points, opening the
 * real Showdown card modal, the same display/click behavior the League Leaders tables use. */
export function StarterChip({ starter, identity, onOpen, isFetching }: {
    starter: SimGameStarter | null | undefined;
    identity: SimTeamIdentity | null;
    onOpen: (starter: SimGameStarter) => void;
    isFetching: boolean;
}) {
    if (!starter) return <span className="text-(--text-tertiary)">—</span>;
    const clickable = !!starter.card_source;
    return (
        <button
            type="button"
            disabled={!clickable}
            onClick={clickable ? () => onOpen(starter) : undefined}
            className={`text-left rounded-control ${clickable ? 'cursor-pointer hover:bg-(--background-primary)/50' : ''} ${isFetching ? 'opacity-50' : ''}`}
        >
            <CardIdentityCell
                name={starter.name}
                hasCard={clickable}
                isPitcher
                primaryColor={identity?.primary_color}
                secondaryColor={identity?.secondary_color}
                command={starter.command}
                team={identity?.abbreviation}
                points={starter.points}
            />
        </button>
    );
}
