import { Plate } from '../../shared/Plate';
import type { PostseasonOut } from './postseasonReplay';

const OUT_PLATES = {
    missed: { label: 'Missed the playoffs', variant: 'outline' },
    eliminated: { label: 'Eliminated', variant: 'red' },
} as const;

/** How a team's season ended short of a title. */
export function PostseasonOutPlate({ out }: { out: PostseasonOut }) {
    const { label, variant } = OUT_PLATES[out];
    return <Plate variant={variant} size="sm">{label}</Plate>;
}
