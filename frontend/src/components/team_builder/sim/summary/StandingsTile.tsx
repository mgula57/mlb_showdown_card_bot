import type { ReactNode } from 'react';
import type { SeasonSimSummary, SimTeamRecord } from '../../../../api/sim';
import { SectionCard, type SectionAction } from '../SectionCard';
import type { SimManagers } from '../simStandings';
import { SimTeamTag } from './SimTeamTag';

type Props = {
    title?: string;
    summary: SeasonSimSummary;
    /** Best first. */
    records: SimTeamRecord[];
    teamKey?: string;
    managers?: SimManagers;
    /** The last column. Points by default. */
    extra?: { label: string; value: (record: SimTeamRecord) => ReactNode };
    /** Draws the playoff line under this many teams. */
    cutAfter?: number;
    action?: SectionAction;
};

/** One division, or a league's one table, as a plain table with the viewer's row marked. */
export function StandingsTile({ title = 'Standings', summary, records, teamKey, managers, extra = { label: 'Pts', value: record => record.points }, cutAfter, action }: Props) {
    const hasCut = !!cutAfter && cutAfter < records.length;
    return (
        <SectionCard title={title} action={action}>
            {records.length > 0 ? (
                <table className="w-full text-[12px] whitespace-nowrap tabular-nums">
                    <thead>
                        <tr className="text-(--text-tertiary) border-b border-(--divider)">
                            <th scope="col" className="text-left font-semibold py-2 px-2">Team</th>
                            <th scope="col" className="text-right font-semibold py-2 px-2">W-L</th>
                            <th scope="col" className="text-right font-semibold py-2 px-2">GB</th>
                            <th scope="col" className="text-right font-semibold py-2 px-2">{extra.label}</th>
                        </tr>
                    </thead>
                    <tbody>
                        {records.map((record, i) => (
                            <tr
                                key={record.name}
                                className={`last:border-b-0 ${hasCut && i === cutAfter - 1 ? 'border-b-2 border-(--showdown-red)' : 'border-b border-(--divider)/50'} ${record.name === teamKey ? 'bg-(--showdown-blue)/10 font-bold' : ''}`}
                            >
                                <td className="w-full max-w-0 py-2 px-2"><SimTeamTag identities={summary.identities} teamKey={record.name} managers={managers} /></td>
                                <td className="text-right py-2 px-2 text-(--text-primary)">{record.wins}-{record.losses}</td>
                                <td className="text-right py-2 px-2 text-(--text-secondary)">{record.games_back || '-'}</td>
                                <td className="text-right py-2 px-2 text-(--text-secondary)">{extra.value(record)}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            ) : (
                <p className="text-[13px] text-(--text-tertiary) py-2">No division data available.</p>
            )}
            {hasCut && <p className="text-[11px] text-(--text-tertiary)">The red line is the playoff cutoff.</p>}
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
