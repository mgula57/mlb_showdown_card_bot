import type { ReactNode } from 'react';
import { FaTrophy } from 'react-icons/fa6';
import type { SeriesMVP } from '../../../api/sim';
import type { TeamIdentity } from '../../../domain/team';
import { CAPS_LABEL_CLASS } from '../../shared/fieldStyles';
import { Heading } from '../../shared/Heading';
import { ManagerName } from '../../shared/ManagerName';

type Props = {
    team: TeamIdentity;
    manager?: string;
    mvp?: SeriesMVP;
    /** At the right end, or under the rest where there's no room. */
    action?: ReactNode;
    className?: string;
};

/** Who won it all. */
export function ChampionPanel({ team, manager, mvp, action, className = '' }: Props) {
    return (
        <div className={`flex flex-wrap items-center gap-x-4 gap-y-3 rounded-card border border-(--gold)/40 bg-(--gold)/10 px-4 py-3 ${className}`}>
            <FaTrophy className="text-[32px] text-(--gold) shrink-0" />
            <div className="flex-1 min-w-48 flex flex-col gap-1">
                <span className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>World Series champion</span>
                <Heading level="section" as="div" fit>{team.name}</Heading>
                <ManagerName manager={manager} />
                {mvp && <span className="text-[12px] text-(--text-secondary)">Series MVP {mvp.player.name} · {mvp.value_label}</span>}
            </div>
            {action}
        </div>
    );
}
