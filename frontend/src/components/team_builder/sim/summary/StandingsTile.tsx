import type { SeasonSimSummary, SimTeamRecord } from '../../../../api/sim';
import { SectionCard, type SectionAction } from '../SectionCard';
import type { SimManagers } from '../simStandings';
import { SimStandingsTable } from '../SimStandingsTable';
import { GAMES_BACK_COLUMN, POINTS_COLUMN, WIN_LOSS_COLUMN, type StandingsColumn } from '../standingsColumns';
import { SimTeamTag } from './SimTeamTag';

type Props = {
    title?: string;
    summary: SeasonSimSummary;
    /** Best first. */
    records: SimTeamRecord[];
    teamKey?: string;
    managers?: SimManagers;
    /** The last column. Points by default. */
    extra?: StandingsColumn;
    /** Draws the playoff line under this many teams. */
    cutAfter?: number;
    action?: SectionAction;
};

/** One division, or a league's one table, with the viewer's row marked. */
export function StandingsTile({ title = 'Standings', records, extra = POINTS_COLUMN, action, ...table }: Props) {
    return (
        <SectionCard title={title} action={action}>
            {records.length > 0
                ? <SimStandingsTable {...table} records={records} columns={[WIN_LOSS_COLUMN, GAMES_BACK_COLUMN, extra]} />
                : <p className="text-[13px] text-(--text-tertiary) py-2">No division data available.</p>}
        </SectionCard>
    );
}

/** Each division's leader. */
export function DivisionLeadersTile({ title, summary, teamKey, managers, action }: { title: string; summary: SeasonSimSummary; teamKey?: string; managers?: SimManagers; action?: SectionAction }) {
    const divisions = Object.entries(summary.standings.divisions).filter(([, records]) => records.length > 0);
    return (
        <SectionCard title={title} action={action}>
            <table className="w-full text-[12px] whitespace-nowrap tabular-nums">
                <tbody>
                    {divisions.map(([division, [leader]]) => (
                        <tr key={division} className={`border-b border-(--divider)/50 last:border-b-0 ${leader.name === teamKey ? 'bg-(--showdown-blue)/10 font-bold' : ''}`}>
                            <th scope="row" className="text-left font-semibold py-2 px-2 text-(--text-secondary)">{division}</th>
                            <td className="w-full max-w-0 py-2 px-2"><SimTeamTag identities={summary.identities} teamKey={leader.name} managers={managers} /></td>
                            <td className="text-right py-2 px-2 text-(--text-primary)">{leader.wins}-{leader.losses}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </SectionCard>
    );
}
