import type { SeasonSimSummary, SimTeamRecord } from '../../../api/sim';
import type { SimManagers } from './simStandings';
import type { StandingsColumn } from './standingsColumns';
import { SimTeamTag } from './summary/SimTeamTag';

type Props = {
    summary: SeasonSimSummary;
    /** Best first. */
    records: SimTeamRecord[];
    /** After the team, left to right. */
    columns: StandingsColumn[];
    /** Marks this team's row. */
    teamKey?: string;
    managers?: SimManagers;
    /** Draws the playoff line under this many teams. */
    cutAfter?: number;
    onSelectTeam?: (teamKey: string) => void;
};

/** A season's teams ranked in a plain table, with the viewer's row marked. */
export function SimStandingsTable({ summary, records, columns, teamKey, managers, cutAfter, onSelectTeam }: Props) {
    const hasCut = !!cutAfter && cutAfter < records.length;
    const cellClass = (column: StandingsColumn) => `text-right py-2 px-2 ${column.isWideOnly ? 'hidden @md:table-cell' : ''}`;
    return (
        <>
            <table className="w-full text-[12px] whitespace-nowrap tabular-nums">
                <thead>
                    <tr className="text-(--text-tertiary) border-b border-(--divider)">
                        <th scope="col" className="text-left font-semibold py-2 px-2">Team</th>
                        {columns.map(column => (
                            <th key={column.label} scope="col" title={column.title} className={`font-semibold ${cellClass(column)}`}>{column.label}</th>
                        ))}
                    </tr>
                </thead>
                <tbody>
                    {records.map((record, i) => {
                        const tag = <SimTeamTag identities={summary.identities} teamKey={record.name} managers={managers} />;
                        return (
                            <tr
                                key={record.name}
                                // The team's button is how a keyboard gets here. Its click lands on the row too
                                onClick={onSelectTeam && (() => onSelectTeam(record.name))}
                                className={`last:border-b-0 ${hasCut && i === cutAfter - 1 ? 'border-b-2 border-(--showdown-red)' : 'border-b border-(--divider)/50'} ${record.name === teamKey ? 'bg-(--showdown-blue)/10 font-bold' : ''} ${onSelectTeam ? `cursor-pointer ${record.name === teamKey ? 'hover:bg-(--showdown-blue)/20' : 'hover:bg-(--background-primary)/50'}` : ''}`}
                            >
                                <td className="w-full max-w-0 py-2 px-2">
                                    {onSelectTeam ? (
                                        <button type="button" title={`See how ${record.identity?.name ?? record.name} played`} className="flex max-w-full min-w-0 text-left cursor-pointer">
                                            {tag}
                                        </button>
                                    ) : tag}
                                </td>
                                {columns.map(column => (
                                    <td key={column.label} className={`${column.className ?? 'text-(--text-secondary)'} ${cellClass(column)}`}>{column.value(record)}</td>
                                ))}
                            </tr>
                        );
                    })}
                </tbody>
            </table>
            {hasCut && <p className="text-[11px] text-(--text-tertiary)">The red line is the playoff cutoff.</p>}
        </>
    );
}
