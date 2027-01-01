import type { SeasonSimSummary } from '../../../../api/sim';
import { fallbackIdentity, fromSimTeamIdentity } from '../../../../domain/adapters/fromSim';
import { ManagerName } from '../../../shared/ManagerName';
import { TeamChip } from '../../../shared/TeamChip';
import type { SimManagers } from '../simStandings';

/** A sim's team by its schedule key: its chip, and who runs it in a league. */
export function SimTeamTag({ identities, teamKey, managers }: { identities: SeasonSimSummary['identities']; teamKey: string; managers?: SimManagers }) {
    const identity = identities[teamKey];
    return (
        <span className="inline-flex items-center gap-1.5 min-w-0">
            <TeamChip team={identity ? fromSimTeamIdentity(identity) : fallbackIdentity(teamKey)} size="sm" />
            <ManagerName manager={managers?.[teamKey]} />
        </span>
    );
}
