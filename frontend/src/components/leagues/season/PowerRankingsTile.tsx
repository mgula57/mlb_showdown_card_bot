import { FaCaretDown, FaCaretUp, FaMinus } from 'react-icons/fa6';
import type { SeasonSimSummary } from '../../../api/sim';
import { SectionCard, type SectionAction } from '../../team_builder/sim/SectionCard';
import type { SimManagers } from '../../team_builder/sim/simStandings';
import { SimTeamTag } from '../../team_builder/sim/summary/SimTeamTag';
import { RECENT_GAMES } from '../../team_builder/sim/simClubSeason';
import { signed } from '../../team_builder/sim/summary/recordGap';
import { powerRankings } from './powerRankings';

const SHOWN = 8;

function Movement({ places }: { places: number }) {
    if (places === 0) return <FaMinus title="No change" className="text-[9px] text-(--text-tertiary)" />;
    const isUp = places > 0;
    return (
        <span title={`${isUp ? 'Up' : 'Down'} ${Math.abs(places)} in the last ${RECENT_GAMES} games`} className={`inline-flex items-center gap-0.5 font-semibold ${isUp ? 'text-(--green)' : 'text-(--red)'}`}>
            {isUp ? <FaCaretUp /> : <FaCaretDown />}{Math.abs(places)}
        </span>
    );
}

type Props = { summary: SeasonSimSummary; mine: string | null; managers: SimManagers; action?: SectionAction };

/** The league's strongest teams right now, and the viewer's wherever it ranks. */
export function PowerRankingsTile({ summary, mine, managers, action }: Props) {
    const rankings = powerRankings(summary);
    const myRanking = rankings.find(({ teamKey }) => teamKey === mine);
    const isMineBelow = !!myRanking && myRanking.rank > SHOWN;
    const shown = isMineBelow ? [...rankings.slice(0, SHOWN - 1), myRanking] : rankings.slice(0, SHOWN);
    return (
        <SectionCard
            title="Power Rankings"
            info={`How well each team is playing: 45% record, 45% runs scored against runs allowed, 10% its last ${RECENT_GAMES} games. Arrows show places moved over those ${RECENT_GAMES} games.`}
            action={action}
        >
            <table className="w-full text-[12px] whitespace-nowrap tabular-nums">
                <thead>
                    <tr className="text-(--text-tertiary) border-b border-(--divider)">
                        <th scope="col" className="text-right font-semibold py-2 pl-1 pr-2">#</th>
                        <th scope="col" className="font-semibold py-2 px-1"><span className="sr-only">Movement</span></th>
                        <th scope="col" className="text-left font-semibold py-2 px-2">Team</th>
                        <th scope="col" className="text-right font-semibold py-2 px-2">Last {RECENT_GAMES}</th>
                        <th scope="col" className="text-right font-semibold py-2 px-2">Run diff</th>
                    </tr>
                </thead>
                <tbody>
                    {shown.map(({ teamKey, rank, moved, runDiff, recent }) => {
                        const wins = recent.filter(game => game.is_win).length;
                        return (
                            <tr
                                key={teamKey}
                                className={`border-b border-(--divider)/50 last:border-b-0 ${teamKey === mine ? `bg-(--showdown-blue)/10 font-bold ${isMineBelow ? 'border-t-2 border-t-(--divider)' : ''}` : ''}`}
                            >
                                <td className="text-right py-2 pl-1 pr-2 font-bold text-(--text-primary)">{rank}</td>
                                <td className="py-2 px-1">{moved !== null && <Movement places={moved} />}</td>
                                <td className="w-full max-w-0 py-2 px-2"><SimTeamTag identities={summary.identities} teamKey={teamKey} managers={managers} /></td>
                                <td className="text-right py-2 px-2 text-(--text-secondary)">{wins}-{recent.length - wins}</td>
                                <td className="text-right py-2 px-2 text-(--text-primary)">{signed(runDiff)}</td>
                            </tr>
                        );
                    })}
                </tbody>
            </table>
        </SectionCard>
    );
}
