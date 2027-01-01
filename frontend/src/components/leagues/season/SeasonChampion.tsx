import { FaTrophy } from 'react-icons/fa6';
import type { LeagueSeason, LeagueTeam } from '../../../api/leagues';
import { Heading } from '../../shared/Heading';
import { TeamChip } from '../../shared/TeamChip';
import { ManagerName } from '../../shared/ManagerName';
import { CAPS_LABEL_CLASS } from '../../shared/fieldStyles';
import { leagueTeamIdentity } from '../leagueUi';
import { SeasonLabel } from './SeasonLabel';

/** Who won a season, for a panel with `CHAMPION_PANEL_CLASS`: the league's status for the latest one, and atop a past season. */
export function SeasonChampion({ season, champion }: { season: LeagueSeason; champion: LeagueTeam }) {
    const mvp = season.awards?.mvp?.[0]?.player.name;
    return (
        <div className="flex items-center gap-4 min-w-0">
            <FaTrophy className="text-[28px] text-(--gold) shrink-0" />
            <div className="flex-1 flex flex-col gap-1 min-w-0">
                <div className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}><SeasonLabel season={season} suffix="champion" /></div>
                <div className="flex items-center gap-2 min-w-0">
                    <TeamChip team={leagueTeamIdentity(champion)} className="shrink-0" />
                    <div className="flex-1 min-w-0"><Heading level="section" as="div" fit>{champion.name}</Heading></div>
                </div>
                <div className="flex items-center gap-1 min-w-0 text-[11px] text-(--text-secondary)">
                    <ManagerName manager={champion.manager} />
                    {mvp && <span className="shrink-0">· MVP {mvp}</span>}
                </div>
            </div>
        </div>
    );
}
